"""End-to-end idempotent Old-OJ migration orchestrator (Dry-Run + Live Target Sync).

Usage:
  python -m scripts.migrate_oj.run_migration --dry-run --work-dir <staging_dir>
  python -m scripts.migrate_oj.run_migration --execute --work-dir <staging_dir>

All credentials MUST be supplied via runtime environment variables (zero hardcoded secrets).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

import paramiko
import requests

from scripts.migrate_oj.auto_tagger import generate_coverage_report
from scripts.migrate_oj.extract_readonly import extract_all_readonly

ROOT = Path(__file__).resolve().parents[2]
S_TIER_PATH = ROOT / "packages" / "shared-specs" / "v2" / "curated_s_tier.json"
REPORT_OUT_PATH = ROOT / "packages" / "shared-specs" / "v2" / "migration_coverage_report.json"

# Remote worker script executed in memory on target server to stream selected files
# directly from qycode / truing-code into /data/testdata/_blobs/<sha[:2]>/<sha> using POSIX HARDLINKS
# (os.link — NEVER symlinks!) and enforce live free-disk safety floor >= 18.5 GB.
TARGET_SYNC_WORKER = r"""
import hashlib, io, json, os, shutil, subprocess, sys, tarfile, tempfile

cfg = json.loads(sys.stdin.read())
mode = cfg["mode"]  # "testdata" | "pptx"
src_host = cfg["src_host"]
src_user = cfg["src_user"]
src_pass = cfg["src_pass"]
use_sudo = cfg.get("use_sudo", False)
min_free_gb = float(cfg.get("min_free_gb", 18.5))
testdata_root = cfg.get("testdata_root", "/data/testdata")
plan = cfg["plan"]

def free_gb(path="/"):
    return shutil.disk_usage(path).free / (1024 ** 3)

if free_gb("/") < min_free_gb:
    print(json.dumps({"ok": False, "error": f"Free disk {free_gb('/'):.2f} GB < floor {min_free_gb} GB"}))
    sys.exit(2)

# Resolve actual host mount path for Docker named volumes first when running on host
def resolve_vol_dir(default_path, vol_suffix):
    r = subprocess.run(["docker", "volume", "ls", "-q"], text=True, capture_output=True)
    for vol in r.stdout.splitlines():
        vol = vol.strip()
        if vol.endswith(vol_suffix):
            insp = subprocess.run(["docker", "volume", "inspect", "-f", "{{.Mountpoint}}", vol], text=True, capture_output=True)
            mp = insp.stdout.strip()
            if mp and os.path.isdir(mp):
                return mp
    os.makedirs(default_path, exist_ok=True)
    return default_path

os.umask(0o022)

if mode == "testdata":
    base_dir = resolve_vol_dir(testdata_root, "testdata_data")
else:
    base_dir = resolve_vol_dir("/data/uploads", "upload_data")

# Build remote_path -> list of target placements (skipping already-present placements for instant resume!)
targets_by_remote = {}
skipped_existing = 0
if mode == "testdata":
    for prob in plan:
        slug = prob["slug"]
        pdir = os.path.join(base_dir, slug)
        os.makedirs(pdir, exist_ok=True)
        cfg_yaml = prob.get("config_yaml") or ""
        if cfg_yaml:
            with open(os.path.join(pdir, "config.yaml"), "w", encoding="utf-8") as cf:
                cf.write(cfg_yaml)
        for f in prob.get("files") or []:
            dst = os.path.join(pdir, f["name"])
            if os.path.isfile(dst) and os.path.getsize(dst) == int(f.get("size") or -1):
                skipped_existing += 1
                continue
            rp = f["remote_path"]
            targets_by_remote.setdefault(rp, []).append((slug, f["name"]))
else:
    for item in plan:
        rp = item["remote_path"]
        rel = item["target_path"].replace("/data/uploads/", "").lstrip("/")
        dst = os.path.join(base_dir, rel)
        if os.path.isfile(dst) and os.path.getsize(dst) > 0:
            skipped_existing += 1
            continue
        targets_by_remote.setdefault(rp, []).append(rel)

all_rpaths = sorted(targets_by_remote.keys())
blobs_root = os.path.join(base_dir, "_blobs")
if mode == "testdata":
    os.makedirs(blobs_root, exist_ok=True)

if not all_rpaths:
    print(json.dumps({"ok": True, "base_dir": base_dir, "files_written": 0, "skipped_existing": skipped_existing, "dedup_hits": 0, "unique_mb": 0.0, "free_gb_after": round(free_gb("/"), 2)}))
    sys.exit(0)

# Use sshpass or paramiko (check python3 paramiko availability on target, else install/fallback)
try:
    import paramiko
except ImportError:
    print(json.dumps({"ok": False, "error": "paramiko missing on target"}))
    sys.exit(3)

cli = paramiko.SSHClient()
cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
cli.connect(src_host, username=src_user, password=src_pass, timeout=20, look_for_keys=False, allow_agent=False)
if cli.get_transport():
    cli.get_transport().set_keepalive(20)

files_written = 0
dedup_hits = 0
unique_bytes = 0
chunk_size = 1500
aborted = False

try:
    for idx in range(0, len(all_rpaths), chunk_size):
        if free_gb("/") < min_free_gb:
            aborted = True
            break
        print(f"PROGRESS {idx}/{len(all_rpaths)} written={files_written} free_gb={free_gb('/'):.2f}", file=sys.stderr, flush=True)
        batch = all_rpaths[idx : idx + chunk_size]
        py_src = (
            "import os, sys, tarfile\n"
            "paths = [line.strip() for line in sys.stdin if line.strip()]\n"
            "with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as tf:\n"
            "    for p in paths:\n"
            "        if p.startswith('/data/file/hydro/') and '..' not in p and os.path.isfile(p):\n"
            "            tf.add(p, arcname=p.lstrip('/'))\n"
        )
        import base64 as _b64
        b64s = _b64.b64encode(py_src.encode()).decode()
        rcmd = (f"sudo -S -p '' " if use_sudo else "") + f"python3 -c 'import base64; exec(base64.b64decode(\"{b64s}\").decode())' | gzip -1"
        stdin, stdout, stderr = cli.exec_command(rcmd, timeout=600)
        if use_sudo:
            stdin.write(src_pass + "\n")
        stdin.write("\n".join(batch) + "\n")
        stdin.flush()
        stdin.channel.shutdown_write()

        # Stream gzipped tar entries directly without buffering entire archive in RAM!
        with tarfile.open(fileobj=stdout, mode="r|gz") as tf:
            for member in tf:
                if not member.isfile():
                    continue
                rpath = "/" + member.name.lstrip("/")
                placements = targets_by_remote.get(rpath)
                if not placements:
                    continue
                fobj = tf.extractfile(member)
                if fobj is None:
                    continue
                data = fobj.read()
                if mode == "testdata":
                    digest = hashlib.sha256(data).hexdigest()
                    bdir = os.path.join(blobs_root, digest[:2])
                    os.makedirs(bdir, exist_ok=True)
                    bpath = os.path.join(bdir, digest)
                    if os.path.exists(bpath):
                        dedup_hits += 1
                    else:
                        with open(bpath, "wb") as bf:
                            bf.write(data)
                        unique_bytes += len(data)
                    for slug, fname in placements:
                        dst = os.path.join(base_dir, slug, fname)
                        if os.path.exists(dst) or os.path.islink(dst):
                            os.unlink(dst)
                        # STRICTLY POSIX HARDLINK (NEVER SYMLINK) for hydro-judge boundary check
                        os.link(bpath, dst)
                        files_written += 1
                else:
                    for rel in placements:
                        dst = os.path.join(base_dir, rel)
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        with open(dst, "wb") as df:
                            df.write(data)
                        unique_bytes += len(data)
                        files_written += 1
finally:
    cli.close()

print(json.dumps({
    "ok": not aborted,
    "base_dir": base_dir,
    "files_written": files_written,
    "skipped_existing": skipped_existing,
    "dedup_hits": dedup_hits,
    "unique_mb": round(unique_bytes / (1024 * 1024), 2),
    "free_gb_after": round(free_gb("/"), 2),
    "aborted_disk_floor": aborted,
}))
"""


def _ensure_paramiko_on_target(cli: paramiko.SSHClient) -> None:
    _, out, _ = cli.exec_command("python3 -c 'import paramiko; print(\"OK\")' 2>/dev/null || echo MISSING", timeout=15)
    if "OK" not in out.read().decode():
        _, out2, err2 = cli.exec_command(
            "pip3 install -q --break-system-packages -i https://mirrors.aliyun.com/pypi/simple/ paramiko || "
            "pip3 install -q -i https://mirrors.aliyun.com/pypi/simple/ paramiko",
            timeout=120,
        )
        out2.read()


def sync_files_server_to_server(manifest: dict[str, Any], min_free_gb: float = 18.5) -> dict[str, Any]:
    target_host = os.environ["TARGET_HOST"]
    target_user = os.environ.get("TARGET_USER", "root")
    target_pass = os.environ["TARGET_PASS"]

    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(target_host, username=target_user, password=target_pass, timeout=20, look_for_keys=False, allow_agent=False)
    if cli.get_transport():
        cli.get_transport().set_keepalive(20)
    results: dict[str, Any] = {}
    try:
        _ensure_paramiko_on_target(cli)
        b64_worker = base64.b64encode(TARGET_SYNC_WORKER.encode("utf-8")).decode("ascii")

        for srv, host_env, user_env, pass_env, use_sudo in [
            ("qycode", "QYCODE_HOST", "QYCODE_USER", "QYCODE_PASS", False),
            ("truing", "TRUING_HOST", "TRUING_USER", "TRUING_PASS", True),
        ]:
            sub_plan = [item for item in manifest["testdata_plan"] if item["server"] == srv]
            if not sub_plan:
                continue
            print(f"[SYNC] Streaming {srv} testdata ({len(sub_plan)} problems) directly to {target_host} with SHA-256 hardlinks...")
            payload = {
                "mode": "testdata",
                "src_host": os.environ[host_env],
                "src_user": os.environ.get(user_env, "ubuntu"),
                "src_pass": os.environ[pass_env],
                "use_sudo": use_sudo,
                "min_free_gb": min_free_gb,
                "plan": sub_plan,
            }
            stdin, stdout, stderr = cli.exec_command(
                f"python3 -c 'import base64; exec(base64.b64decode(\"{b64_worker}\").decode())'",
                timeout=2400,
            )
            stdin.write(json.dumps(payload))
            stdin.flush()
            stdin.channel.shutdown_write()
            out_txt = stdout.read().decode("utf-8", errors="replace").strip()
            err_txt = stderr.read().decode("utf-8", errors="replace").strip()
            if err_txt:
                print(f"  [{srv} stderr]: {err_txt[:500]}")
            res = json.loads(out_txt.splitlines()[-1])
            print(f"  [{srv} result]: {res}")
            results[srv] = res
            if not res.get("ok"):
                raise RuntimeError(f"Sync failed/aborted for {srv}: {res}")

        # Sync Phase 0/1 self-authored lecture.pptx files
        if manifest.get("pptx_plan"):
            print(f"[SYNC] Streaming {len(manifest['pptx_plan'])} Phase 0/1 lecture.pptx files to {target_host}...")
            payload = {
                "mode": "pptx",
                "src_host": os.environ["QYCODE_HOST"],
                "src_user": os.environ.get("QYCODE_USER", "ubuntu"),
                "src_pass": os.environ["QYCODE_PASS"],
                "use_sudo": False,
                "min_free_gb": min_free_gb,
                "plan": manifest["pptx_plan"],
            }
            stdin, stdout, stderr = cli.exec_command(
                f"python3 -c 'import base64; exec(base64.b64decode(\"{b64_worker}\").decode())'",
                timeout=300,
            )
            stdin.write(json.dumps(payload))
            stdin.flush()
            stdin.channel.shutdown_write()
            out_txt = stdout.read().decode("utf-8", errors="replace").strip()
            res = json.loads(out_txt.splitlines()[-1])
            print(f"  [pptx result]: {res}")
            results["pptx"] = res
    finally:
        cli.close()
    return results


def _strip_nul(val: Any) -> Any:
    """Recursively strip NUL bytes (`\\x00`) rejected by PostgreSQL UTF-8 TEXT/JSONB."""
    if isinstance(val, str):
        return val.replace("\x00", "")
    if isinstance(val, list):
        return [_strip_nul(x) for x in val]
    if isinstance(val, dict):
        return {k: _strip_nul(v) for k, v in val.items()}
    return val


def push_metadata_to_api(manifest: dict[str, Any], batch_size: int = 60) -> dict[str, Any]:
    api_base = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000/api/v1").rstrip("/")
    admin_user = os.environ.get("ADMIN_USER", "admin")
    admin_pass = os.environ["ADMIN_PASS"]

    sess = requests.Session()
    r = sess.post(f"{api_base}/auth/login", json={"username": admin_user, "password": admin_pass}, timeout=20)
    r.raise_for_status()
    token = r.json()["access_token"]
    sess.headers["Authorization"] = f"Bearer {token}"

    totals = {"problems_upserted": 0, "solutions_upserted": 0, "lessons_updated": 0, "exams_upserted": 0}
    problems = manifest["problems"]

    # Strip internal underscore helper keys & NUL bytes before sending to API
    def clean_prob(p: dict[str, Any]) -> dict[str, Any]:
        return _strip_nul({k: v for k, v in p.items() if not k.startswith("_")})

    for i in range(0, len(problems), batch_size):
        batch = [clean_prob(p) for p in problems[i : i + batch_size]]
        for attempt in range(3):
            try:
                resp = sess.post(
                    f"{api_base}/admin/migrate/bulk-import",
                    json={"problems": batch, "lesson_overlays": [], "exams": []},
                    timeout=180,
                )
                resp.raise_for_status()
                break
            except Exception as exc:
                if attempt == 2:
                    raise
                print(f"  [API] Retry batch {i} after {exc}", flush=True)
        d = resp.json()
        for k in totals:
            totals[k] += int(d.get(k, 0))
        if (i // batch_size) % 10 == 0 or i + batch_size >= len(problems):
            print(f"  [API] Upserted {min(i + batch_size, len(problems))}/{len(problems)} problems...", flush=True)

    # Push Phase 0/1 lesson overlays & mock exams in final call
    resp2 = sess.post(
        f"{api_base}/admin/migrate/bulk-import",
        json=_strip_nul({
            "problems": [],
            "lesson_overlays": manifest.get("lesson_overlays") or [],
            "exams": manifest.get("exams") or [],
        }),
        timeout=180,
    )
    resp2.raise_for_status()
    d2 = resp2.json()
    for k in totals:
        totals[k] += int(d2.get(k, 0))
    print(f"  [API] Bulk import complete: {totals}", flush=True)
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description="100% Read-Only Old-OJ Migration Pipeline for 智竞学堂 V2")
    parser.add_argument("--dry-run", action="store_true", help="Extract read-only, enrich via CF API, project disk & 68-node coverage without modifying target")
    parser.add_argument("--execute", action="store_true", help="Stream deduplicated hardlinked testdata and bulk-import into target V2 server")
    parser.add_argument("--reuse-manifest", action="store_true", help="Reuse existing migration_manifest.json in work-dir")
    parser.add_argument("--skip-file-sync", action="store_true", help="Skip SSH file sync when testdata/pptx are already synced")
    parser.add_argument("--work-dir", type=Path, required=True, help="Local scratch staging directory (outside Git!)")
    parser.add_argument("--min-free-gb", type=float, default=18.5, help="Hard free-disk floor in GB on target server")
    args = parser.parse_args()

    if not args.dry_run and not args.execute:
        parser.error("Specify either --dry-run or --execute")

    manifest_path = args.work_dir / "migration_manifest.json"
    if args.reuse_manifest and manifest_path.exists():
        print(f"Loading cached manifest from {manifest_path}...")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = extract_all_readonly(args.work_dir)

    s_tier_probs = []
    if S_TIER_PATH.exists():
        s_tier_probs = json.loads(S_TIER_PATH.read_text(encoding="utf-8")).get("problems") or []

    report = generate_coverage_report(manifest["problems"], s_tier_probs)
    report["migration_stats"] = manifest["stats"]
    REPORT_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_OUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"68-Node Coverage Report written to {REPORT_OUT_PATH}:")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))

    if args.execute:
        sync_res = {} if args.skip_file_sync else sync_files_server_to_server(manifest, min_free_gb=args.min_free_gb)
        api_res = push_metadata_to_api(manifest)
        report["live_sync"] = sync_res
        report["live_api_import"] = api_res
        REPORT_OUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("LIVE MIGRATION COMPLETE!")


if __name__ == "__main__":
    main()
