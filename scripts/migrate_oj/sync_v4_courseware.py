"""Idempotent V4 Human-Teacher 68-Node Courseware Sync & 68 Styled .pptx Rebuilder.

Usage:
  python -m scripts.migrate_oj.sync_v4_courseware --dry-run
  python -m scripts.migrate_oj.sync_v4_courseware --execute

All credentials MUST be supplied via runtime environment variables (zero hardcoded secrets):
  API_BASE_URL, ADMIN_USER, ADMIN_PASS
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
V4_COURSEWARE_PATH = ROOT / "packages" / "shared-specs" / "v4" / "courseware_68_human.json"
V4_P0_EXAMPLES_PATH = ROOT / "packages" / "shared-specs" / "v4" / "curated_v4_p0_examples.json"

GLOBAL_BANNED = [
    "暴力瓶颈", "痛点引入", "综上所述", "总而言之", "不难发现",
    "由此可见", "众所周知", "极大地提升", "极大地降低", "范式",
    "赋能", "闭环", "acwing",
]
PHASE0_EXTRA_BANNED = [
    "时间复杂度", "空间复杂度", "复杂度", "渐近", "架构", "维度", "方法论",
]


def _strip_nul(val: Any) -> Any:
    if isinstance(val, str):
        return val.replace("\x00", "")
    if isinstance(val, list):
        return [_strip_nul(x) for x in val]
    if isinstance(val, dict):
        return {k: _strip_nul(v) for k, v in val.items()}
    return val


def validate_v4_bundle(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"V4 human courseware not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    lessons = raw.get("lessons") or []
    if len(lessons) != 68:
        raise ValueError(f"Expected 68 lessons in {path}, got {len(lessons)}")

    errs: list[str] = []
    for ls in lessons:
        code = ls["node_code"]
        ph = int(ls.get("phase", 0))
        blob = json.dumps(ls, ensure_ascii=False).lower()
        for bw in GLOBAL_BANNED:
            if bw in blob:
                errs.append(f"[{code}] banned word {bw!r}")
        if ph == 0:
            if len(ls.get("knowledge_md") or "") > 1500:
                errs.append(f"[{code}] Phase 0 knowledge_md too long ({len(ls.get('knowledge_md') or '')})")
            for bw in PHASE0_EXTRA_BANNED:
                if bw in blob:
                    errs.append(f"[{code}] Phase 0 banned jargon {bw!r}")
    if errs:
        raise ValueError("V4 anti-AI-slop lint failed:\n" + "\n".join(errs[:20]))
    return lessons


def sync_live_v4(lessons: list[dict[str, Any]]) -> dict[str, Any]:
    api_base = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000/api/v1").rstrip("/")
    admin_user = os.environ.get("ADMIN_USER", "admin")
    admin_pass = os.environ["ADMIN_PASS"]

    sess = requests.Session()
    sess.trust_env = False  # Direct connection without local proxy interference
    r = sess.post(f"{api_base}/auth/login", json={"username": admin_user, "password": admin_pass}, timeout=30)
    r.raise_for_status()
    sess.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    overlays = [
        {
            "node_code": ls["node_code"],
            "title": ls["title"],
            "story_md": ls["story_md"],
            "knowledge_md": ls["knowledge_md"],
            "slides_md": ls["slides_md"],
            "quick_checks": ls.get("quick_checks") or [],
            "interactive_blocks": ls.get("interactive_blocks") or [],
        }
        for ls in lessons
    ]

    # 0. Fix #173: Demote stub example P01T13 (tr-gesp-28) & sync 2 verified beginner S-tier examples onto p0_01_computer_env
    if V4_P0_EXAMPLES_PATH.exists():
        p0_doc = json.loads(V4_P0_EXAMPLES_PATH.read_text(encoding="utf-8"))
        p0_probs = p0_doc.get("problems") or []
        if os.environ.get("TARGET_HOST") and os.environ.get("TARGET_PASS"):
            from scripts.migrate_oj.reorganize_v3 import sync_curated_testdata_to_target
            sync_curated_testdata_to_target(p0_probs, min_free_gb=18.5)
        bulk_probs = []
        for p in p0_probs:
            item = {k: v for k, v in p.items() if k != "testcases"}
            item["testdata_path"] = f"/data/testdata/{p['slug']}"
            bulk_probs.append(item)
        # Demote tr-gesp-28 (unfinished 116-char stub) and qy-cf2148b-3800 from role='example' -> 'practice' on p0_01_computer_env
        for demote_slug in ("tr-gesp-28", "qy-cf2148b-3800"):
            bulk_probs.append({
                "slug": demote_slug,
                "primary_node_code": "p0_01_computer_env",
                "usage_pools": ["practice_pool"],
                "node_codes": [{"code": "p0_01_computer_env", "is_primary": True, "role": "practice", "weight": 1.0}],
                "solutions": [],
            })
        print(f"[V4 SYNC] Upserting {len(p0_probs)} verified S-tier p0_01 examples & demoting stub tr-gesp-28...", flush=True)
        rp0 = sess.post(
            f"{api_base}/admin/migrate/bulk-import",
            json=_strip_nul({"problems": bulk_probs, "lesson_overlays": [], "exams": []}),
            timeout=120,
        )
        rp0.raise_for_status()
        print(f"  p0_01 example sync: {rp0.json()}", flush=True)

    # 1. Push all 68 human-teacher lessons via bulk-import in 4 clean chunks of 17
    lessons_updated = 0
    print(f"[V4 SYNC] Updating {len(overlays)} live lessons via POST {api_base}/admin/migrate/bulk-import...", flush=True)
    for i in range(0, len(overlays), 17):
        chunk = overlays[i : i + 17]
        resp = sess.post(
            f"{api_base}/admin/migrate/bulk-import",
            json=_strip_nul({"problems": [], "lesson_overlays": chunk, "exams": []}),
            timeout=180,
        )
        resp.raise_for_status()
        d = resp.json()
        lessons_updated += int(d.get("lessons_updated", 0))
        print(f"  chunk {i // 17 + 1}/4: updated={d.get('lessons_updated')} total={lessons_updated}/68", flush=True)

    # 2. Rebuild ALL 68 styled 16:9 .pptx files from the rewritten human-teacher slides_md
    all_codes = [ls["node_code"] for ls in lessons]
    pptx_built = 0
    print(f"[V4 SYNC] Rebuilding ALL 68 styled 16:9 .pptx decks (only_missing=false)...", flush=True)
    for i in range(0, len(all_codes), 17):
        chunk_codes = all_codes[i : i + 17]
        rp = sess.post(
            f"{api_base}/admin/lessons/batch-build-pptx",
            json={"only_missing": False, "node_codes": chunk_codes},
            timeout=180,
        )
        rp.raise_for_status()
        dp = rp.json()
        pptx_built += int(dp.get("built_count", 0))
        print(f"  pptx chunk {i // 17 + 1}/4: built={dp.get('built_count')} total={pptx_built}/68", flush=True)

    # 3. Independent live spot-verification across all phases + .pptx Office OpenXML download check
    tcurr = sess.get(f"{api_base}/teacher/curriculum-68", timeout=30)
    tcurr.raise_for_status()
    tnodes = [nd for ph in (tcurr.json().get("phases") or []) for nd in (ph.get("nodes") or [])]
    pptx_ready = sum(1 for nd in tnodes if nd.get("has_pptx") and nd.get("pptx_prebuilt"))

    # Check live Phase 0 brevity & zero banned words on live lesson GET + sample .pptx ZIPs
    sample_indices = [0, 5, 12, 28, 45, 67]
    sample_checks = []
    live_errs = []
    for idx in sample_indices:
        nd = tnodes[idx]
        ld = sess.get(f"{api_base}/lessons/{nd['lesson_id']}", timeout=30).json()
        kmd = ld.get("knowledge_md") or ""
        low = (kmd + " " + (ld.get("slides_md") or "") + " " + (ld.get("story_md") or "")).lower()
        for bw in GLOBAL_BANNED:
            if bw in low:
                live_errs.append(f"live {nd['code']} contains {bw!r}")
        if int(nd["phase"]) == 0 and len(kmd) > 1500:
            live_errs.append(f"live Phase 0 {nd['code']} too long ({len(kmd)})")

        pr = sess.get(f"{api_base}/lessons/{nd['lesson_id']}/pptx", timeout=30)
        pr.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(pr.content), "r") as zf:
            xml_slides = sum(1 for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
        if xml_slides < 8 or len(pr.content) < 20000:
            live_errs.append(f"live pptx invalid for {nd['code']}: {len(pr.content)}B {xml_slides} slides")
        sample_checks.append({
            "code": nd["code"],
            "phase": nd["phase"],
            "knowledge_len": len(kmd),
            "slides_count": nd.get("slides_count"),
            "pptx_bytes": len(pr.content),
            "pptx_xml_slides": xml_slides,
        })

    if live_errs:
        raise RuntimeError("Live V4 verification failed:\n" + "\n".join(live_errs))

    res = {
        "ok": True,
        "lessons_updated": lessons_updated,
        "pptx_built": pptx_built,
        "live_nodes": len(tnodes),
        "live_pptx_prebuilt": pptx_ready,
        "sample_checks": sample_checks,
    }
    print("[V4 LIVE VERIFY PASS]:", json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return res


def main() -> None:
    parser = argparse.ArgumentParser(description="智竞学堂 V4 Human-Teacher 68-Node Courseware Sync & PPTX Rebuilder")
    parser.add_argument("--dry-run", action="store_true", help="Lint packages/shared-specs/v4/courseware_68_human.json locally")
    parser.add_argument("--execute", action="store_true", help="Push all 68 human lessons to live API and rebuild all 68 styled .pptx decks")
    parser.add_argument("--bundle", type=Path, default=V4_COURSEWARE_PATH, help="Path to courseware_68_human.json")
    args = parser.parse_args()

    if not args.dry_run and not args.execute:
        parser.error("Specify either --dry-run or --execute")

    lessons = validate_v4_bundle(args.bundle)
    p0_lens = [len(ls["knowledge_md"]) for ls in lessons if int(ls["phase"]) == 0]
    print(f"[DRY-RUN PASS] 68/68 human lessons valid | 0 banned AI-slop hits | Phase 0 len={min(p0_lens)}..{max(p0_lens)} chars")

    if args.execute:
        sync_live_v4(lessons)


if __name__ == "__main__":
    main()
