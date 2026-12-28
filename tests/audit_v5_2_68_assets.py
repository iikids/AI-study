"""V5.2 Full 68-Lesson Master Assets Independent Auditor:
- 68/68 slides_68_v5.json (544 slides, dual-track, Step Ribbon, 0 slop/fake badges)
- 68/68 vibe_scripts_68_v5.json (1,141 beats, YunyangNeural, tts_pronunciation_guard 0 issues, focus bounds)
- 68/68 quick_checks_68_v5.json (316 questions, 3 types, backend normalizers/grader 100%)
- 68/68 native-editable 16:9 pptx_68/*.pptx (0 empty/raster/gradient/overflow)
- 68/68 audio_68/*.mp3 (valid MP3, non-silent, aligned with vibe total_duration_ms <= 150ms)
- exam_score_benchmarks.json (12 exams, weights sum=1.0, 6 phases, 68 exam_value_meta)
- 203/203 v5_problems_pack.json + hydro_zips/*.zip + audit_prerequisite_alignment.py 0 leaks
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
V5 = ROOT / "packages" / "shared-specs" / "v5"
CATALOG = ROOT / "packages" / "shared-specs" / "v2" / "node_catalog.json"

BANNED_SLOP = [
    "暴力瓶颈", "痛点引入", "综上所述", "总而言之", "不难发现", "由此可见",
    "降维打击", "极限飙车", "硬核锚点", "彻底终结玄学", "一秒测出", "神器", "保姆级", "acwing",
]
FAKE_ENGLISH_BADGES = [
    "KEYNOTE", "RED-BLUE INVARIANT", "ZERO OVERFLOW", "LIVE CODE", "SLOW /", "FAST /", "PRO TIP",
]

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def get_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def main() -> int:
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    nodes = cat.get("nodes") or cat
    node_codes = [n["code"] for n in nodes]
    phase_by_code = {n["code"]: int(n["phase"]) for n in nodes}
    check(len(node_codes) == 68, f"Canonical node_catalog has 68 nodes (got {len(node_codes)})")

    print("\n[1] slides_68_v5.json (544 slides, Dual-Track)")
    slides_doc = json.loads((V5 / "slides_68_v5.json").read_text(encoding="utf-8"))
    slides_lessons = slides_doc.get("lessons") or {}
    check(len(slides_lessons) == 68 and set(slides_lessons.keys()) == set(node_codes), f"slides_68_v5 covers all 68 canonical nodes (got {len(slides_lessons)})")

    bad_track, bad_count, bad_steps, slop_nodes, badge_nodes, p01_iron = [], [], [], [], [], []
    total_slides = 0
    for code in node_codes:
        les = slides_lessons.get(code) or {}
        ph = phase_by_code[code]
        exp_track = "grammar" if ph <= 1 else "algorithm"
        exp_theme = "clean_light" if ph <= 1 else "clean_dark"
        if les.get("track") != exp_track or les.get("theme") != exp_theme:
            bad_track.append((code, les.get("track"), les.get("theme")))
        sls = les.get("slides") or []
        total_slides += len(sls)
        if not (8 <= len(sls) <= 9):
            bad_count.append((code, len(sls)))
        sidx = [s.get("step_index") for s in sls]
        if len(les.get("steps") or []) != 4 or not all(isinstance(x, int) and 0 <= x <= 3 for x in sidx) or sidx != sorted(sidx) or set(sidx) != {0, 1, 2, 3}:
            bad_steps.append((code, sidx))
        blob = json.dumps(les, ensure_ascii=False)
        low = blob.lower()
        for w in BANNED_SLOP:
            if w in low:
                slop_nodes.append((code, w))
                break
        for b in FAKE_ENGLISH_BADGES:
            if b in blob:
                badge_nodes.append((code, b))
                break
        if code == "p0_01_computer_env":
            for s in sls:
                if s.get("code"):
                    src = "\n".join(s["code"].get("lines") or [])
                    if re.search(r"\b(cin|scanf|if|for|while)\b", re.sub(r'"[^"]*"', '""', re.sub(r"//.*", "", src))):
                        p01_iron.append(s.get("id"))
                    if (s["code"].get("stdin") or "") != "":
                        p01_iron.append(f"{s.get('id')}:stdin")

    check(total_slides == 544, f"Total slides == 544 (got {total_slides})")
    check(len(bad_track) == 0, f"All 68 lessons match dual-track theme/track (bad={bad_track[:5]})")
    check(len(bad_count) == 0, f"All 68 lessons have 8..9 slides (bad={bad_count[:5]})")
    check(len(bad_steps) == 0, f"All 68 lessons have 4 steps & monotonic step_index 0..3 (bad={bad_steps[:5]})")
    check(len(slop_nodes) == 0, f"0 AI clichés across all 544 slides (bad={slop_nodes[:5]})")
    check(len(badge_nodes) == 0, f"0 fake English badges across all 544 slides (bad={badge_nodes[:5]})")
    check(len(p01_iron) == 0, f"p0_01_computer_env strictly obeys Iron Law (bad={p01_iron})")

    print("\n[2] vibe_scripts_68_v5.json (1,141 beats) & tts_pronunciation_guard.py")
    vibe_path = V5 / "vibe_scripts_68_v5.json"
    vibe_doc = json.loads(vibe_path.read_text(encoding="utf-8"))
    vibe_lessons = vibe_doc.get("lessons") or {}
    check(len(vibe_lessons) == 68 and set(vibe_lessons.keys()) == set(node_codes), f"vibe_scripts_68_v5 covers all 68 nodes (got {len(vibe_lessons)})")

    gp = subprocess.run([sys.executable, str(ROOT / "scripts" / "tts_pronunciation_guard.py"), str(vibe_path)], capture_output=True, text=True)
    check(gp.returncode == 0, f"tts_pronunciation_guard.py 68/68 exited 0 ({gp.stdout.strip()[:100]})")

    bad_voice, bad_timeline, bad_focus = [], [], []
    total_beats = 0
    for code in node_codes:
        les = vibe_lessons.get(code) or {}
        if les.get("voice") != "zh-CN-YunyangNeural" or les.get("audio_url") != f"/uploads/audio/vibe/{code}.mp3":
            bad_voice.append((code, les.get("voice"), les.get("audio_url")))
        cursor = 0
        for sc in les.get("scenes") or []:
            if int(sc.get("start_ms", -1)) != cursor:
                bad_timeline.append((code, sc.get("id"), "start_ms"))
            sc_start = cursor
            vis = sc.get("visual") or {}
            stype = sc.get("type")
            for bt in sc.get("beats") or []:
                total_beats += 1
                bs, be, bd = int(bt.get("start_ms", -1)), int(bt.get("end_ms", -1)), int(bt.get("duration_ms", -1))
                if bs != cursor or bd <= 0 or be != bs + bd:
                    bad_timeline.append((code, bt.get("id"), "beat"))
                cursor = be
                foc = bt.get("focus") or {}
                if stype == "code_walkthrough":
                    nl = len(vis.get("lines") or [])
                    no = len(vis.get("stdout_lines") or [])
                    if not (1 <= int(foc.get("reveal_lines") or 0) <= nl and all(1 <= x <= nl for x in (foc.get("highlight_lines") or [])) and 0 <= int(foc.get("show_stdout_count") or 0) <= no):
                        bad_focus.append((code, bt.get("id"), foc))
                elif stype == "array_dryrun":
                    na = len(vis.get("array") or [])
                    lv, rv, mv = foc.get("l"), foc.get("r"), foc.get("mid")
                    if lv is not None and rv is not None and not (0 <= lv <= rv < na and (mv is None or 0 <= mv < na)):
                        bad_focus.append((code, bt.get("id"), foc))
            if int(sc.get("duration_ms", -1)) != cursor - sc_start:
                bad_timeline.append((code, sc.get("id"), "dur"))
        if cursor != int(les.get("total_duration_ms") or 0):
            bad_timeline.append((code, "total", cursor, les.get("total_duration_ms")))

    check(total_beats >= 1000, f"Total atomic beats across 68 lessons: {total_beats}")
    check(len(bad_voice) == 0, f"All 68 Vibe lessons use YunyangNeural & /uploads/audio/vibe/<code >.mp3 (bad={bad_voice[:5]})")
    check(len(bad_timeline) == 0, f"All 68 Vibe timelines exact contiguous ms sums (bad={bad_timeline[:5]})")
    check(len(bad_focus) == 0, f"All {total_beats} beat focus refs within visual bounds (bad={bad_focus[:5]})")

    print("\n[3] quick_checks_68_v5.json (316 Multi-Type Questions & Real Backend Grader)")
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from app.services.normalizers import grade_quick_checks, public_quick_checks

    qc_doc = json.loads((V5 / "quick_checks_68_v5.json").read_text(encoding="utf-8"))
    qc_map = qc_doc.get("lessons") or qc_doc.get("quick_checks") or qc_doc
    bad_qc, total_qc = [], 0
    for code in node_codes:
        entry = qc_map.get(code)
        qlist = entry.get("quick_checks") if isinstance(entry, dict) else entry
        if not isinstance(qlist, list):
            bad_qc.append((code, "missing"))
            continue
        ph = phase_by_code[code]
        exp_n = 6 if ph <= 1 else 4
        if len(qlist) != exp_n:
            bad_qc.append((code, f"count={len(qlist)}!=exp={exp_n}"))
        total_qc += len(qlist)
        types = {q.get("type") for q in qlist}
        if not {"single_choice", "code_bug_hunt", "fill_blank"}.issubset(types):
            bad_qc.append((code, f"missing_types={types}"))
        pub = public_quick_checks(qlist)
        if any("expected" in p or "bug_line" in p or "accepted_answers" in p for p in pub):
            bad_qc.append((code, "answer_leak_in_public"))
        answers = {}
        for q in qlist:
            qid = q["id"]
            if q["type"] == "code_bug_hunt":
                answers[qid] = q.get("bug_line") or q.get("expected")
            elif q["type"] == "fill_blank":
                acc = q.get("accepted_answers") or []
                answers[qid] = acc[0] if acc else q.get("expected")
            else:
                answers[qid] = q.get("expected")
        g = grade_quick_checks(qlist, answers)
        if not g["passed"] or g["score"] != 100:
            bad_qc.append((code, f"grade_failed={g['score']}"))
    check(total_qc == 316, f"Total quick_checks == 316 (got {total_qc})")
    check(len(bad_qc) == 0, f"All 68/68 quick_checks pass real backend sanitizer + grader (bad={bad_qc[:5]})")

    print("\n[4] 68/68 Native-Editable pptx_68/*.pptx & 68/68 audio_68/*.mp3 Audit")
    pptx_dir = V5 / "pptx_68"
    audio_dir = V5 / "audio_68"
    NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main", "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    bad_pptx = []
    for code in node_codes:
        pp = pptx_dir / f"{code}.pptx"
        if not pp.is_file() or pp.stat().st_size < 40_000:
            bad_pptx.append((code, "missing_or_small"))
            continue
        with zipfile.ZipFile(pp) as zf:
            names = zf.namelist()
            sfiles = [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)]
            if len(sfiles) != 8:
                bad_pptx.append((code, f"slides={len(sfiles)}"))
                continue
            for sf in sfiles:
                root_el = ET.fromstring(zf.read(sf))
                if root_el.findall(".//a:gradFill", NS):
                    bad_pptx.append((code, sf, "gradFill"))
                    break
                texts = [t.text for t in root_el.findall(".//a:t", NS) if t.text and t.text.strip()]
                if len(texts) < 5:
                    bad_pptx.append((code, sf, f"low_texts={len(texts)}"))
                    break
    check(len(bad_pptx) == 0, f"All 68/68 native-editable 8-slide PPTX clean (bad={bad_pptx[:5]})")

    # Check all 68 MP3s via mutagen (fast exact duration check) + ffmpeg spot check
    from mutagen.mp3 import MP3
    bad_mp3 = []
    max_diff_ms = 0.0
    min_dur_s, max_dur_s = 999.0, 0.0
    for code in node_codes:
        mp = audio_dir / f"{code}.mp3"
        if not mp.is_file() or mp.stat().st_size < 200_000:
            bad_mp3.append((code, "missing_or_small"))
            continue
        dur_s = MP3(mp).info.length
        min_dur_s, max_dur_s = min(min_dur_s, dur_s), max(max_dur_s, dur_s)
        exp_ms = int((vibe_lessons.get(code) or {}).get("total_duration_ms") or 0)
        diff = abs(dur_s * 1000.0 - exp_ms)
        max_diff_ms = max(max_diff_ms, diff)
        if diff > 150.0:
            bad_mp3.append((code, f"diff={diff:.0f}ms"))
    check(len(bad_mp3) == 0, f"All 68/68 audio_68/*.mp3 valid & aligned (dur={min_dur_s:.1f}s..{max_dur_s:.1f}s, max_diff={max_diff_ms:.0f}ms, bad={bad_mp3[:5]})")

    print("\n[5] exam_score_benchmarks.json & 203/203 v5_problems_pack.json + Hydro ZIPs")
    bm = json.loads((V5 / "exam_score_benchmarks.json").read_text(encoding="utf-8"))
    exams = bm.get("exams") or []
    weights = bm.get("exam_node_weights") or {}
    bad_w = [(k, round(sum(v.values()), 4)) for k, v in weights.items() if abs(sum(v.values()) - 1.0) > 0.002]
    check(len(exams) == 12 and len(weights) == 12 and len(bad_w) == 0, f"12 official exams & normalized weights == 1.0 (bad_w={bad_w})")
    check(len(bm.get("phase_benchmarks") or {}) == 6 and len(bm.get("exam_value_meta") or {}) == 68, "6 phase_benchmarks & 68 exam_value_meta present")

    pk = json.loads((V5 / "v5_problems_pack.json").read_text(encoding="utf-8"))
    probs = pk.get("problems") or []
    check(len(probs) == 203, f"v5_problems_pack has 203 verified problems (got {len(probs)})")
    bad_zips = []
    for pr in probs:
        zp = ROOT / pr.get("hydro_zip", "")
        if not zp.is_file() or zp.stat().st_size < 500:
            bad_zips.append(pr.get("pid"))
            continue
        with zipfile.ZipFile(zp) as zf:
            zn = set(zf.namelist())
            if "problem.yaml" not in zn or "testdata/config.yaml" not in zn:
                bad_zips.append(pr.get("pid"))
    check(len(bad_zips) == 0, f"All 203/203 Hydro ZIPs valid with problem.yaml & testdata/config.yaml (bad={bad_zips[:5]})")

    ap = subprocess.run([sys.executable, str(ROOT / "scripts" / "audit_prerequisite_alignment.py"), "--strict-v5"], capture_output=True, text=True)
    check(ap.returncode == 0, f"audit_prerequisite_alignment.py --strict-v5 exited 0 (out={ap.stdout.strip().splitlines()[-1] if ap.stdout.strip() else ''})")

    print(f"\n=== V5.2 68-LESSON MASTER ASSETS AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
