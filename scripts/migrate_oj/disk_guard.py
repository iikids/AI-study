"""Smart Disk Guard: testcase pruning, Hydro config.yaml normalization, and SHA-256 hardlink store.

CRITICAL INVARIANT:
- Always uses POSIX HARDLINKS (`os.link`) from `/data/testdata/_blobs/<h[:2]>/<h>` into
  `/data/testdata/<slug>/<filename>`. NEVER creates symlinks, because `services/hydro-judge`
  validates every testcase path via `.resolve().relative_to(td_path)`.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

TESTCASE_RE = re.compile(r"^(.*)\.(in|out|ans)$", re.IGNORECASE)
SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")
SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


@dataclass
class SelectedTestFile:
    name: str
    remote_path: str
    size: int


def decode_hydro_etag_path(etag: str | None) -> str | None:
    """Decode Hydro's base64-encoded storage path in `etag` (e.g. `/data/file/hydro/...`)."""
    if not etag or not isinstance(etag, str):
        return None
    try:
        raw = base64.b64decode(etag).decode("utf-8", errors="strict").strip()
        if raw.startswith("/data/file/hydro/") and ".." not in raw:
            return raw
    except Exception:
        return None
    return None


def safe_slug(raw: str) -> str:
    cleaned = SAFE_SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    return cleaned[:96] or "problem"


def safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = SAFE_NAME_RE.sub("_", base)
    return cleaned or "file.dat"


def _natural_key(s: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", s)]


def select_representative_testdata(
    raw_data_entries: list[dict[str, Any]],
    *,
    max_file_bytes: int = 1_048_576,
    max_cases: int = 15,
    max_problem_bytes: int = 4_194_304,
) -> tuple[list[SelectedTestFile], str | None, bool]:
    """Select clean representative testcases under strict disk caps.

    Returns:
      - selected_files: list of `SelectedTestFile` (.in/.out/.ans + checker if small)
      - config_remote_path: remote path of original `config.yaml` if present
      - was_pruned: True if any testcase was dropped due to size or case count cap
    """
    by_stem: dict[str, dict[str, SelectedTestFile]] = {}
    config_remote: str | None = None
    aux_files: list[SelectedTestFile] = []

    for entry in raw_data_entries or []:
        name = str(entry.get("name") or entry.get("_id") or "").strip()
        if not name:
            continue
        rpath = decode_hydro_etag_path(entry.get("etag"))
        if not rpath:
            continue
        size = int(entry.get("size") or 0)
        lname = name.lower()

        if lname in ("config.yaml", "config.yml"):
            config_remote = rpath
            continue

        m = TESTCASE_RE.match(name)
        if m:
            stem = m.group(1)
            ext = m.group(2).lower()
            kind = "in" if ext == "in" else "out"
            # Keep deterministic normalized extension (.in / .out) to avoid duplicate .ans+.out
            bucket = by_stem.setdefault(stem, {})
            if kind not in bucket or ext == "out":
                bucket[kind] = SelectedTestFile(name=name, remote_path=rpath, size=size)
        elif re.search(r"(checker|spj|testlib)", lname) and size <= 512_000:
            aux_files.append(SelectedTestFile(name=safe_filename(name), remote_path=rpath, size=size))

    paired: list[tuple[str, SelectedTestFile, SelectedTestFile, int]] = []
    for stem, pair in by_stem.items():
        if "in" in pair and "out" in pair:
            total_sz = pair["in"].size + pair["out"].size
            paired.append((stem, pair["in"], pair["out"], total_sz))

    if not paired:
        return aux_files, config_remote, False

    was_pruned = False
    # Filter oversized individual files first
    under_cap = [
        p for p in paired if p[1].size <= max_file_bytes and p[2].size <= max_file_bytes
    ]
    if len(under_cap) < len(paired):
        was_pruned = True
    if not under_cap:
        # Always preserve the single smallest valid pair if every case exceeds cap (up to 8 MB hard cap)
        smallest = min(paired, key=lambda p: p[3])
        if max(smallest[1].size, smallest[2].size) <= 8 * 1024 * 1024:
            under_cap = [smallest]

    # Sort by total size then natural stem order so even sampling spans small/medium/large cases
    under_cap.sort(key=lambda p: (p[3], _natural_key(p[0])))
    if len(under_cap) > max_cases:
        was_pruned = True
        picked = []
        for i in range(max_cases):
            idx = int(i * (len(under_cap) - 1) / max(1, max_cases - 1))
            picked.append(under_cap[idx])
        # Deduplicate while preserving order
        seen_stems: set[str] = set()
        deduped = []
        for item in picked:
            if item[0] not in seen_stems:
                seen_stems.add(item[0])
                deduped.append(item)
        under_cap = deduped

    # Enforce per-problem total byte cap (always keeping >= 1 pair)
    final_pairs: list[tuple[str, SelectedTestFile, SelectedTestFile, int]] = []
    running = 0
    for item in under_cap:
        if final_pairs and running + item[3] > max_problem_bytes:
            was_pruned = True
            continue
        final_pairs.append(item)
        running += item[3]

    # Sort final pairs in natural order for deterministic Hydro auto-discovery
    final_pairs.sort(key=lambda p: _natural_key(p[0]))

    selected: list[SelectedTestFile] = []
    for idx, (_, fin, fout, _) in enumerate(final_pairs, start=1):
        # Clean canonical names 1.in / 1.out .. K.in / K.out when pruned or irregular
        if was_pruned:
            selected.append(SelectedTestFile(name=f"{idx}.in", remote_path=fin.remote_path, size=fin.size))
            selected.append(SelectedTestFile(name=f"{idx}.out", remote_path=fout.remote_path, size=fout.size))
        else:
            selected.append(SelectedTestFile(name=safe_filename(fin.name), remote_path=fin.remote_path, size=fin.size))
            selected.append(SelectedTestFile(name=safe_filename(fout.name), remote_path=fout.remote_path, size=fout.size))

    selected.extend(aux_files)
    return selected, config_remote, was_pruned


def build_clean_config_yaml(
    raw_config_yaml: str | None,
    *,
    is_objective: bool,
    was_pruned: bool,
    retained_files: list[str],
    default_time_ms: int = 1000,
    default_memory_mb: int = 256,
) -> tuple[str, int, int]:
    """Produce a clean Hydro `config.yaml` compatible with `services/hydro-judge`."""
    parsed: dict[str, Any] = {}
    if raw_config_yaml and raw_config_yaml.strip():
        try:
            loaded = yaml.safe_load(raw_config_yaml)
            if isinstance(loaded, dict):
                parsed = loaded
        except Exception:
            parsed = {}

    if is_objective:
        return raw_config_yaml or "type: objective\n", default_time_ms, default_memory_mb

    time_ms = _parse_time_ms(parsed.get("time"), default_time_ms)
    mem_mb = _parse_memory_mb(parsed.get("memory"), default_memory_mb)
    # Cap memory limit within hydro-judge sandbox bounds (<= 512m)
    mem_mb = min(512, max(64, mem_mb))
    time_ms = min(5000, max(500, time_ms))

    clean: dict[str, Any] = {
        "type": "default",
        "time": f"{time_ms}ms",
        "memory": f"{mem_mb}m",
    }

    # Preserve checker settings only if checker file was retained
    checker_type = parsed.get("checker_type")
    checker_file = parsed.get("checker")
    if checker_type and checker_type != "default":
        if not checker_file or str(checker_file) in retained_files:
            clean["checker_type"] = str(checker_type)
            if checker_file:
                clean["checker"] = str(checker_file)

    # Only preserve subtasks if we did NOT prune cases
    if not was_pruned and parsed.get("subtasks"):
        clean["subtasks"] = parsed["subtasks"]

    return yaml.safe_dump(clean, allow_unicode=True, sort_keys=False), time_ms, mem_mb


def _parse_time_ms(val: Any, default: int = 1000) -> int:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return max(100, int(val))
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(ms|s)?\s*$", str(val).lower())
    if not m:
        return default
    num = float(m.group(1))
    return max(100, int(num * 1000 if m.group(2) == "s" else num))


def _parse_memory_mb(val: Any, default: int = 256) -> int:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return max(32, int(val))
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(mb|m|kb|k|gb|g)?\s*$", str(val).lower())
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2) or "m"
    if unit in ("g", "gb"):
        return max(32, int(num * 1024))
    if unit in ("k", "kb"):
        return max(32, int(num / 1024))
    return max(32, int(num))


def write_hardlinked_blob(
    testdata_root: Path,
    slug: str,
    filename: str,
    content: bytes,
) -> tuple[Path, bool]:
    """Store bytes in `_blobs/<sha[:2]>/<sha>` and hardlink into `<testdata_root>/<slug>/<filename>`.

    Returns `(target_file_path, was_dedup_hit)`.
    NEVER uses symlinks (ensures `hydro-judge` `.resolve().relative_to(td_path)` passes!).
    """
    digest = hashlib.sha256(content).hexdigest()
    blob_dir = testdata_root / "_blobs" / digest[:2]
    blob_dir.mkdir(parents=True, exist_ok=True)
    blob_path = blob_dir / digest

    dedup_hit = blob_path.exists()
    if not dedup_hit:
        tmp_path = blob_dir / f".{digest}.{os.getpid()}.tmp"
        tmp_path.write_bytes(content)
        try:
            os.replace(tmp_path, blob_path)
        except OSError:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    prob_dir = testdata_root / safe_slug(slug)
    prob_dir.mkdir(parents=True, exist_ok=True)
    dst = prob_dir / safe_filename(filename)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    try:
        os.link(blob_path, dst)
    except OSError:
        # Cross-device fallback (copies file instead of ever creating a symlink)
        shutil.copy2(blob_path, dst)
    return dst, dedup_hit


def check_free_disk_gb(path: str = "/") -> float:
    usage = shutil.disk_usage(path)
    return usage.free / (1024 ** 3)
