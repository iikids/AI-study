"""V5.3 Independent Audit of chapter_summaries_6.json & template_cheatsheet_68.json:
- Exact 6 phases (0..5) summing to 68 nodes, valid node_codes, 0 AI slop
- All 68/68 C++17 templates compile cleanly with g++ -std=c++17 -O2 -Wall -Wextra -Werror
- Phase 0-1 templates have ZERO out-of-scope prerequisite leaks (p0_01/p0_02 zero cin/loops)
"""
from __future__ import annotations

import concurrent.futures
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(r"d:\project\智能学习系统")
V5_DIR = ROOT / "packages" / "shared-specs" / "v5"
CS_PATH = V5_DIR / "chapter_summaries_6.json"
TC_PATH = V5_DIR / "template_cheatsheet_68.json"
V5_SLIDES = V5_DIR / "slides_68_v5.json"

BANNED_SLOP = ["降维打击", "绝杀", "吊打", "秒杀全场", "天花板", "神仙算法"]
FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def compile_one(item: dict) -> tuple[str, bool, str]:
    code = item["node_code"]
    src = str(item.get("code") or "")
    if not src.strip():
        return code, False, "empty code"
    with tempfile.TemporaryDirectory() as td:
        cpp = pathlib.Path(td) / f"{code}.cpp"
        exe = pathlib.Path(td) / f"{code}.exe"
        cpp.write_text(src, encoding="utf-8")
        cp = subprocess.run(
            ["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", str(cpp), "-o", str(exe)],
            capture_output=True,
            text=True,
        )
        return code, (cp.returncode == 0 and not cp.stderr.strip()), cp.stderr[:240]


def main() -> int:
    slides_doc = json.loads(V5_SLIDES.read_text(encoding="utf-8"))
    valid_nodes = set((slides_doc.get("lessons") or slides_doc).keys())
    if len(valid_nodes) != 68:
        # Fallback: extract from top-level keys or list
        if isinstance(slides_doc, dict) and "nodes" in slides_doc:
            valid_nodes = {n["node_code"] for n in slides_doc["nodes"]}

    print("\n[1] Auditing chapter_summaries_6.json")
    check(CS_PATH.exists(), f"{CS_PATH.name} exists ({CS_PATH.stat().st_size if CS_PATH.exists() else 0} B)")
    cs_doc = json.loads(CS_PATH.read_text(encoding="utf-8"))
    chapters = cs_doc.get("chapters") if isinstance(cs_doc, dict) else cs_doc
    check(isinstance(chapters, list) and len(chapters) == 6, f"Exactly 6 chapters (got {len(chapters) if isinstance(chapters, list) else type(chapters)})")
    phases = [int(c.get("phase", -1)) for c in chapters]
    check(phases == [0, 1, 2, 3, 4, 5], f"Phases == [0,1,2,3,4,5] (got {phases})")
    total_nc = sum(int(c.get("node_count") or 0) for c in chapters)
    check(total_nc == 68, f"Sum of chapter node_counts == 68 (got {total_nc})")
    cs_blob = json.dumps(cs_doc, ensure_ascii=False).lower()
    check(not any(w in cs_blob for w in BANNED_SLOP), "chapter_summaries_6.json has 0 AI marketing clichés")

    bad_refs = []
    for c in chapters:
        ph = c["phase"]
        dt = c.get("decision_table") or []
        tp = c.get("top_pitfalls") or []
        sp = c.get("study_playbook") or []
        check(4 <= len(dt) <= 8, f"Phase {ph} decision_table has 4..8 rows (got {len(dt)})")
        check(4 <= len(tp) <= 6, f"Phase {ph} top_pitfalls has 4..6 items (got {len(tp)})")
        check(len(sp) == 3, f"Phase {ph} study_playbook has 3 tips (got {len(sp)})")
        check(bool(c.get("exam_anchor")) and bool(c.get("core_takeaway")), f"Phase {ph} has exam_anchor & core_takeaway")
        for row in dt:
            nc = str(row.get("node_code") or "")
            if nc and valid_nodes and nc not in valid_nodes:
                bad_refs.append((ph, nc))
    check(len(bad_refs) == 0, f"All decision_table node_codes exist in 68-node curriculum (bad={bad_refs})")

    print("\n[2] Auditing template_cheatsheet_68.json (68/68 C++17 g++ -Wall -Wextra -Werror)")
    check(TC_PATH.exists(), f"{TC_PATH.name} exists ({TC_PATH.stat().st_size if TC_PATH.exists() else 0} B)")
    tc_doc = json.loads(TC_PATH.read_text(encoding="utf-8"))
    items = tc_doc.get("templates") or tc_doc.get("items") or (tc_doc if isinstance(tc_doc, list) else [])
    check(len(items) == 68, f"Exactly 68 templates (got {len(items)})")
    tc_codes = [it.get("node_code") for it in items]
    check(len(set(tc_codes)) == 68, f"All 68 template node_codes unique (got {len(set(tc_codes))})")
    if valid_nodes:
        missing = sorted(valid_nodes - set(tc_codes))
        extra = sorted(set(tc_codes) - valid_nodes)
        check(not missing and not extra, f"Exact 68/68 curriculum node coverage (missing={missing}, extra={extra})")

    tc_blob = json.dumps(tc_doc, ensure_ascii=False).lower()
    check(not any(w in tc_blob for w in BANNED_SLOP), "template_cheatsheet_68.json has 0 AI marketing clichés")

    # Check fields + zero placeholders + p0_01/p0_02 strict zero cin/loops
    placeholder_hits = []
    missing_fields = []
    p0_leaks = []
    for it in items:
        nc = str(it.get("node_code") or "")
        for k in ("title", "category", "keywords", "when_to_use", "time_complexity", "space_complexity", "pitfall_one_liner", "code"):
            if not it.get(k):
                missing_fields.append((nc, k))
        src = str(it.get("code") or "")
        if "TODO" in src or "// 省略" in src or "..." in src.replace("...", "" if "va_list" not in src else "..."):
            # check literal ellipsis placeholder in comments/body (ignore variadic)
            if "TODO" in src or "// 省略" in src or "// ..." in src:
                placeholder_hits.append(nc)
        if nc in ("p0_01_computer_env", "p0_02_io_basic"):
            for bad_tok in ("cin", "for (", "while (", "vector<"):
                if bad_tok in src:
                    p0_leaks.append((nc, bad_tok))
    check(len(missing_fields) == 0, f"All 68 templates have complete metadata fields (missing={missing_fields[:5]})")
    check(len(placeholder_hits) == 0, f"0 placeholder/TODO templates (hits={placeholder_hits})")
    check(len(p0_leaks) == 0, f"p0_01/p0_02 templates strictly 0 cin/loops/vector leaks (leaks={p0_leaks})")

    # Compile all 68 templates in parallel!
    compile_fails = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for code, ok, err in ex.map(compile_one, items):
            if not ok:
                compile_fails.append((code, err))
    check(len(compile_fails) == 0, f"ALL 68/68 templates compile cleanly with g++ -std=c++17 -O2 -Wall -Wextra -Werror (fails={len(compile_fails)}: {compile_fails[:3]})")

    print(f"\n=== V5.3 REFS AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  [X] {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
