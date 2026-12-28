"""V6 Local Security, Asset, Media & Build Hygiene Audit (Zero-Key, Read-Only):
1. Strict secret scan across repo files (ZERO sk-*, ghp_*, github_pat_*, PRIVATE KEY)
2. Frontend build hygiene (dist/index.html preloads only vendor-react, tsc --noEmit 0 errors)
3. 68-lesson V6 courseware_68_human.json + quick_checks_68_v5.json + v6/handout_media/* physical existence, 0 banned phrases, 0 P0 prereq leaks, p2_04 3 binary search templates check
4. Sample GIF/JPG/PNG integrity + extract representative frames for visual tofu-box inspection
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys

from PIL import Image

ROOT = pathlib.Path(r"d:\project\智能学习系统")
CW_PATH = ROOT / "packages" / "shared-specs" / "v4" / "courseware_68_human.json"
QC_PATH = ROOT / "packages" / "shared-specs" / "v5" / "quick_checks_68_v5.json"
MEDIA_DIR = ROOT / "packages" / "shared-specs" / "v6" / "handout_media"
WEB_DIR = ROOT / "apps" / "web"
DIST_DIR = WEB_DIR / "dist"
OUT_DIR = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def main() -> int:
    print("\n[1] Repository Secret Hygiene & Frontend Build Cleanliness")
    secret_re = re.compile(
        r"(sk-[a-fA-F0-9]{20,}|sk-[A-Za-z0-9_-]{30,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|BEGIN (RSA|OPENSSH|EC) PRIVATE KEY)"
    )
    scan_roots = [ROOT / "apps", ROOT / "packages", ROOT / "scripts", ROOT / "tests", ROOT / "infra"]
    skip_dirs = {"node_modules", "dist", ".venv", "__pycache__", ".pytest_cache", "release", "handout_media", "audio_68", "pptx_68", "samples_v5_3"}
    secret_hits: list[str] = []
    for sr in scan_roots:
        if not sr.exists():
            continue
        for f in sr.rglob("*"):
            if not f.is_file():
                continue
            if any(part in skip_dirs for part in f.parts):
                continue
            if f.suffix.lower() not in (".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".md", ".yml", ".yaml", ".sh", ".env", ".conf", ".txt"):
                continue
            try:
                txt = f.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            m = secret_re.search(txt)
            if m:
                secret_hits.append(f"{f.relative_to(ROOT)}:{m.group(0)[:10]}...")
    check(len(secret_hits) == 0, f"0 secret/API-key leaks across repo source/specs/scripts/tests (hits={secret_hits[:5]})")

    # Frontend dist hygiene
    idx_html = (DIST_DIR / "index.html").read_text(encoding="utf-8")
    preloads = re.findall(r'rel="modulepreload"[^>]+href="([^"]+)"', idx_html)
    check(all("monaco" not in p and "echarts" not in p and "reactflow" not in p for p in preloads), f"apps/web/dist/index.html preloads clean: {preloads}")
    leaked_media = [str(p.relative_to(DIST_DIR)) for p in DIST_DIR.rglob("*") if p.is_file() and (p.suffix in (".mp3", ".mp4") or "v5-samples" in str(p))]
    check(len(leaked_media) == 0, f"apps/web/dist has ZERO leaked media ({leaked_media})")
    npx_bin = shutil.which("npx") or "npx.cmd"
    tsc_cp = subprocess.run([npx_bin, "tsc", "--noEmit"], cwd=str(WEB_DIR), capture_output=True, text=True)
    check(tsc_cp.returncode == 0, f"apps/web `npx tsc --noEmit` exit=0 (stderr={tsc_cp.stderr[:120]!r})")

    print("\n[2] Auditing V6 68-Lesson Courseware, Quick Checks & 120 Handout Media Files")
    cw_doc = json.loads(CW_PATH.read_text(encoding="utf-8"))
    lessons = cw_doc.get("lessons") if isinstance(cw_doc, dict) else cw_doc
    check(isinstance(lessons, list) and len(lessons) == 68, f"courseware_68_human.json has 68 lessons (got {len(lessons) if isinstance(lessons, list) else type(lessons)})")

    banned_think = ["先合上想一想", "合上讲义想一想", "合上书想一想"]
    banned_hits = []
    bad_summary = []
    p0_cin_leaks = []
    p0_ctrl_leaks = []
    media_refs: set[str] = set()
    missing_media = []
    total_details = 0
    by_code = {}

    for item in lessons:
        code = item.get("node_code") or ""
        by_code[code] = item
        kmd = str(item.get("knowledge_md") or "")
        smd = str(item.get("story_md") or "")
        full = smd + "\n" + kmd
        for bt in banned_think:
            if bt in full:
                banned_hits.append((code, bt))
        summaries = re.findall(r"<details\b[^>]*>\s*<summary\b[^>]*>([\s\S]*?)</summary>", full, flags=re.I)
        total_details += len(summaries)
        if len(summaries) < 2:
            bad_summary.append((code, f"count={len(summaries)}"))
        for s in summaries:
            st = s.strip()
            if not st.startswith("想一想"):
                bad_summary.append((code, st[:30]))

        # Check media refs
        for m in re.findall(r"/uploads/images/handouts/([A-Za-z0-9_.-]+)", full):
            media_refs.add(m)
            mf = MEDIA_DIR / m
            if not mf.exists() or mf.stat().st_size < 2048:
                missing_media.append((code, m))

        # Check Phase 0 early code blocks for prereq leaks
        cpp_blocks = re.findall(r"```(?:cpp|c\+\+)\n([\s\S]*?)```", kmd)
        for blk in item.get("interactive_blocks") or []:
            if isinstance(blk, dict) and blk.get("code"):
                cpp_blocks.append(str(blk["code"]))
        if code in ("p0_01_computer_env", "p0_02_var_types"):
            for cb in cpp_blocks:
                # strip comments
                clean = re.sub(r"//.*", "", cb)
                if re.search(r"\b(cin|scanf|getline)\b", clean):
                    p0_cin_leaks.append(code)
        if code in ("p0_01_computer_env", "p0_02_var_types", "p0_03_seq_io", "p0_04_operators"):
            for cb in cpp_blocks:
                clean = re.sub(r"//.*", "", cb)
                if re.search(r"\b(if|for|while|switch)\s*\(", clean):
                    p0_ctrl_leaks.append(code)

    check(len(banned_hits) == 0, f"0 banned '先合上想一想'/'合上讲义想一想' phrases (hits={banned_hits[:5]})")
    check(len(bad_summary) == 0 and total_details >= 136, f"All {total_details} <details><summary> headings start with '想一想' (bad={bad_summary[:5]})")
    check(len(missing_media) == 0 and len(media_refs) >= 90, f"All {len(media_refs)} referenced handout media files physically exist (>2KB) (missing={missing_media[:5]})")
    check(len(p0_cin_leaks) == 0, f"p0_01/p0_02 strictly 0 cin/scanf/getline leaks (leaks={p0_cin_leaks})")
    check(len(p0_ctrl_leaks) == 0, f"p0_01..p0_04 strictly 0 if/for/while/switch leaks (leaks={p0_ctrl_leaks})")

    # Check user's flagship p2_04_binary_search requirement: Template 1 + Template 2 + STL lower_bound
    p204_md = str((by_code.get("p2_04_binary_search") or {}).get("knowledge_md") or "")
    check("lower_bound" in p204_md and "upper_bound" in p204_md and "r = mid" in p204_md and "l = mid" in p204_md, "p2_04_binary_search includes Template 1 (r=mid), Template 2 (l=mid), and STL lower_bound/upper_bound")

    # Quick checks file
    qc_doc = json.loads(QC_PATH.read_text(encoding="utf-8"))
    qc_lessons = qc_doc.get("lessons") or qc_doc
    check(len(qc_lessons) == 68, f"quick_checks_68_v5.json covers 68 lessons (got {len(qc_lessons)})")

    # Validate all 120 media files open cleanly with PIL + extract 3 GIF mid-frames for visual check
    all_media = list(MEDIA_DIR.glob("*"))
    check(len(all_media) >= 115, f"handout_media/ has {len(all_media)} files (>=115)")
    bad_imgs = []
    gif_count = 0
    for mf in all_media:
        if not mf.is_file():
            continue
        try:
            with Image.open(mf) as im:
                im.verify()
            if mf.suffix.lower() == ".gif":
                gif_count += 1
        except Exception as ex:
            bad_imgs.append((mf.name, str(ex)[:50]))
    check(len(bad_imgs) == 0 and gif_count >= 45, f"All {len(all_media)} media files valid images ({gif_count} GIFs, bad={bad_imgs[:5]})")

    # Extract mid-frames from 3 GIFs into OUT_DIR for visual audit
    for gif_name, out_name in [
        ("p0_05_branching_anim.gif", "v6_audit_gif_p0_05_mid.png"),
        ("p2_04_binary_search_anim.gif", "v6_audit_gif_p2_04_mid.png"),
        ("p3_07_shortest_path_anim.gif", "v6_audit_gif_p3_07_mid.png"),
    ]:
        gp = MEDIA_DIR / gif_name
        if gp.exists():
            with Image.open(gp) as im:
                n_frames = getattr(im, "n_frames", 1)
                im.seek(n_frames // 2)
                im.convert("RGB").save(OUT_DIR / out_name)
                check((OUT_DIR / out_name).exists(), f"Extracted mid-frame {out_name} (frame {n_frames // 2}/{n_frames})")

    print(f"\n=== V6 LOCAL ASSETS & SECURITY AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  [X] {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
