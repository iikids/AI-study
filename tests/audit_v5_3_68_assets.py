"""V5.3 Full 68-Lesson Master Assets Audit:
- vibe_scripts_68_v5.json: 68/68 lessons, 46/46 P2-P5 problem_brief editorial arc, 68/68 think_prompt + think_pause_ms + speech_end_ms, exact timeline, 0 clichés, tts_pronunciation_guard 0 issues
- audio_68/*.mp3: 68/68 MP3 duration sync (<80ms) + real FFmpeg silence verification during think_pause_ms window
- slides_68_v5.json (68/68 think_question) + pptx_68/*.pptx (68/68 valid 8-slide PPTX) + courseware_68_human.json (68/68 x 2 <details> Feynman prompts)
- audit_prerequisite_alignment.py --strict-v5 (0 leaks)
- Server Pillow render spot-check across Phase 0, 2, 3, 5 merged lessons
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

import imageio_ffmpeg
from mutagen.mp3 import MP3

ROOT = pathlib.Path(r"d:\project\智能学习系统")
V5_DIR = ROOT / "packages" / "shared-specs" / "v5"
V4_DIR = ROOT / "packages" / "shared-specs" / "v4"
VIBE_PATH = V5_DIR / "vibe_scripts_68_v5.json"
SLIDES_PATH = V5_DIR / "slides_68_v5.json"
CW_PATH = V4_DIR / "courseware_68_human.json"
AUDIO_DIR = V5_DIR / "audio_68"
PPTX_DIR = V5_DIR / "pptx_68"
OUT_DIR = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

BANNED_SLOP = ["降维打击", "绝杀", "吊打", "秒杀全场", "天花板", "神仙算法"]
FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def measure_window_db(mp3: pathlib.Path, start_s: float, dur_s: float) -> float:
    p = subprocess.run(
        [FFMPEG, "-hide_banner", "-ss", f"{start_s:.3f}", "-t", f"{dur_s:.3f}", "-i", str(mp3), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", p.stderr)
    return float(m.group(1)) if m else -99.0


def main() -> int:
    print("\n[1] Auditing vibe_scripts_68_v5.json (68/68 lessons, 46 editorial P2-P5, 68 think pauses)")
    vibe_doc = json.loads(VIBE_PATH.read_text(encoding="utf-8"))
    lessons = vibe_doc.get("lessons") or {}
    check(len(lessons) == 68, f"vibe_scripts_68_v5.json has 68 lessons (got {len(lessons)})")
    check("5.3" in str(vibe_doc.get("version") or ""), f"version reflects V5.3 (got {vibe_doc.get('version')!r})")

    # Official pronunciation guard
    g_cp = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "tts_pronunciation_guard.py"), str(VIBE_PATH)],
        capture_output=True,
        text=True,
    )
    check(g_cp.returncode == 0, f"tts_pronunciation_guard.py exit=0 ({(g_cp.stdout + g_cp.stderr).strip()[:120]})")

    # Official prerequisite audit
    p_cp = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "audit_prerequisite_alignment.py"), "--strict-v5"],
        capture_output=True,
        text=True,
    )
    check(p_cp.returncode == 0, f"audit_prerequisite_alignment.py --strict-v5 exit=0 ({(p_cp.stdout + p_cp.stderr).strip()[-140:]})")

    p25_count = 0
    bad_p25_brief = []
    bad_svg = []
    bad_stdout = []
    bad_code_hl = []
    bad_think = []
    bad_timeline = []
    bad_audio_sync = []
    bad_voice = []
    slop_hits = []
    max_sync_diff = 0.0
    total_beats = 0
    think_beats_map: dict[str, dict] = {}

    for code, les in sorted(lessons.items()):
        ph = int(les.get("phase") or 0)
        scenes = les.get("scenes") or []
        if les.get("voice") != "zh-CN-YunyangNeural" or les.get("audio_url") != f"/uploads/audio/vibe/{code}.mp3":
            bad_voice.append((code, les.get("voice"), les.get("audio_url")))

        blob = json.dumps(les, ensure_ascii=False).lower()
        for w in BANNED_SLOP:
            if w in blob:
                slop_hits.append((code, w))

        # Timeline & think pause check
        cursor = 0
        les_think_beats = []
        for sc in scenes:
            if int(sc.get("start_ms", -1)) != cursor:
                bad_timeline.append((code, sc.get("id"), "scene_start", sc.get("start_ms"), cursor))
            sc_start = cursor
            for bt in sc.get("beats") or []:
                total_beats += 1
                bs, be, bd = int(bt.get("start_ms", -1)), int(bt.get("end_ms", -1)), int(bt.get("duration_ms", -1))
                if bs != cursor or bd <= 0 or be != bs + bd:
                    bad_timeline.append((code, bt.get("id"), "beat", bs, be, bd, cursor))
                cursor = be
                tp = str(bt.get("think_prompt") or "").strip()
                tp_ms = int(bt.get("think_pause_ms") or 0)
                if tp or tp_ms > 0:
                    se = int(bt.get("speech_end_ms") or 0)
                    if not tp or tp_ms < 1500 or not (bs < se < be) or abs((be - se) - tp_ms) > 60:
                        bad_think.append((code, bt.get("id"), tp[:20], tp_ms, bs, se, be))
                    else:
                        les_think_beats.append(bt)
            if int(sc.get("duration_ms", -1)) != cursor - sc_start:
                bad_timeline.append((code, sc.get("id"), "scene_dur", sc.get("duration_ms"), cursor - sc_start))

        total_ms = int(les.get("total_duration_ms") or 0)
        if total_ms != cursor or cursor < 45000:
            bad_timeline.append((code, "total", total_ms, cursor))
        if not les_think_beats:
            bad_think.append((code, "NO_THINK_BEAT"))
        else:
            think_beats_map[code] = les_think_beats[0]

        # P2-P5 editorial structure checks
        if ph >= 2:
            p25_count += 1
            if len(scenes) != 6 or scenes[0].get("type") != "problem_brief" or scenes[0].get("step_index") != 0:
                bad_p25_brief.append((code, len(scenes), scenes[0].get("type") if scenes else None))
            else:
                s1v = scenes[0].get("visual") or {}
                if not all(s1v.get(k) for k in ("statement", "constraints", "sample_in", "sample_out", "sample_explain")):
                    bad_p25_brief.append((code, "missing_s1_fields"))
                svg = str(s1v.get("diagram_svg") or "")
                if svg:
                    try:
                        root = ET.fromstring(svg)
                        if not root.tag.endswith("svg"):
                            bad_svg.append((code, "root_not_svg"))
                    except Exception as ex:
                        bad_svg.append((code, str(ex)[:60]))
                # Compare S1 sample_out with S4 stdout_lines
                s4 = next((s for s in scenes if s.get("type") == "code_walkthrough"), None)
                if s4:
                    s4v = s4.get("visual") or {}
                    s4_lines = s4v.get("lines") or []
                    s1_out = " ".join(str(s1v.get("sample_out")).strip().split())
                    s4_out = " ".join("\n".join(str(x) for x in (s4v.get("stdout_lines") or [])).strip().split())
                    if s1_out != s4_out:
                        bad_stdout.append((code, s1_out, s4_out))
                    for bt in s4.get("beats") or []:
                        foc = bt.get("focus") or {}
                        rl = int(foc.get("reveal_lines") or len(s4_lines))
                        hls = foc.get("highlight_lines") or []
                        if rl < 1 or rl > len(s4_lines) or any(int(h) < 1 or int(h) > rl for h in hls):
                            bad_code_hl.append((code, bt.get("id"), rl, hls, len(s4_lines)))

        # Audio file existence & <80ms sync
        mp3 = AUDIO_DIR / f"{code}.mp3"
        if not mp3.exists() or mp3.stat().st_size < 100_000:
            bad_audio_sync.append((code, "missing_or_small"))
        else:
            dur_ms = MP3(str(mp3)).info.length * 1000.0
            diff = abs(dur_ms - total_ms)
            if diff > max_sync_diff:
                max_sync_diff = diff
            if diff > 80.0:
                bad_audio_sync.append((code, round(dur_ms), total_ms, round(diff, 1)))

    check(p25_count == 46, f"Phase 2-5 algorithm lessons count == 46 (got {p25_count})")
    check(len(bad_p25_brief) == 0, f"46/46 P2-P5 lessons open with complete 6-scene problem_brief (bad={bad_p25_brief[:5]})")
    check(len(bad_svg) == 0, f"All embedded diagram_svg XMLs valid (bad={bad_svg[:5]})")
    check(len(bad_stdout) == 0, f"46/46 P2-P5 S4 stdout_lines match S1 sample_out (bad={bad_stdout[:5]})")
    check(len(bad_code_hl) == 0, f"All code_walkthrough reveal_lines/highlight_lines in bounds (bad={bad_code_hl[:5]})")
    check(len(bad_think) == 0, f"68/68 lessons have valid think_prompt + think_pause_ms>=1500 + speech_end_ms (bad={bad_think[:5]})")
    check(len(bad_timeline) == 0, f"68/68 lessons ({total_beats} beats) have exact contiguous timelines (bad={bad_timeline[:5]})")
    check(len(bad_voice) == 0, f"68/68 lessons use zh-CN-YunyangNeural + /uploads/audio/vibe/<code>.mp3 (bad={bad_voice[:5]})")
    check(len(slop_hits) == 0, f"0 AI marketing clichés across all 68 lessons (hits={slop_hits[:5]})")
    check(len(bad_audio_sync) == 0, f"68/68 MP3 files synced within 80ms (max_diff={max_sync_diff:.1f}ms, bad={bad_audio_sync[:5]})")

    print("\n[2] Real MP3 Silence Verification During think_pause_ms Window (4 Cross-Phase Lessons)")
    for sample_code in ["p0_05_branching", "p2_12_linear_dp", "p3_07_shortest_path", "p5_03_network_flow"]:
        bt = think_beats_map.get(sample_code)
        check(bt is not None, f"{sample_code} has think beat")
        if bt:
            se_s = bt["speech_end_ms"] / 1000.0
            end_s = bt["end_ms"] / 1000.0
            win_start = se_s + 0.25
            win_dur = max(0.5, (end_s - se_s) - 0.50)
            sil_db = measure_window_db(AUDIO_DIR / f"{sample_code}.mp3", win_start, win_dur)
            speech_db = measure_window_db(AUDIO_DIR / f"{sample_code}.mp3", bt["start_ms"] / 1000.0 + 0.2, min(2.0, max(0.6, se_s - bt["start_ms"] / 1000.0 - 0.4)))
            check(sil_db < -50.0 and speech_db > -40.0, f"{sample_code} real 1.8s silence verified in MP3 (speech={speech_db:.1f} dB -> pause={sil_db:.1f} dB @ {se_s:.2f}s..{end_s:.2f}s)")

    print("\n[3] Auditing slides_68_v5.json (68 think_questions), pptx_68 (68 files), courseware_68_human.json (136 Feynman <details>)")
    slides_doc = json.loads(SLIDES_PATH.read_text(encoding="utf-8"))
    s_lessons = slides_doc.get("lessons") or {}
    check(len(s_lessons) == 68, f"slides_68_v5.json has 68 lessons (got {len(s_lessons)})")
    bad_ppt_tq = []
    bad_pptx = []
    for code, les in sorted(s_lessons.items()):
        slides = les.get("slides") or []
        if len(slides) != 8:
            bad_ppt_tq.append((code, f"slides={len(slides)}"))
            continue
        s8 = slides[-1]
        tq = (s8.get("summary") or {}).get("think_question")
        if not isinstance(tq, dict) or not tq.get("question") or len(tq.get("options") or []) < 4 or not tq.get("answer") or not tq.get("explanation"):
            bad_ppt_tq.append((code, "missing_or_incomplete_think_question"))
        pf = PPTX_DIR / f"{code}.pptx"
        if not pf.exists() or pf.stat().st_size < 150_000:
            bad_pptx.append((code, "missing_or_small"))
        else:
            try:
                with zipfile.ZipFile(pf, "r") as zf:
                    slide_xmls = [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
                    if len(slide_xmls) != 8:
                        bad_pptx.append((code, f"pptx_slides={len(slide_xmls)}"))
            except Exception as ex:
                bad_pptx.append((code, str(ex)[:50]))
    check(len(bad_ppt_tq) == 0, f"68/68 slides have complete slide-8 summary.think_question (bad={bad_ppt_tq[:5]})")
    check(len(bad_pptx) == 0, f"68/68 pptx_68/*.pptx are valid 8-slide Office Open XML files (bad={bad_pptx[:5]})")

    cw_doc = json.loads(CW_PATH.read_text(encoding="utf-8"))
    cw_lessons = cw_doc.get("lessons") if isinstance(cw_doc, dict) else cw_doc
    cw_iter = cw_lessons.items() if isinstance(cw_lessons, dict) else [(x.get("node_code"), x) for x in cw_lessons]
    cw_count = 0
    bad_cw = []
    total_details = 0
    for code, item in cw_iter:
        cw_count += 1
        md = str(item.get("knowledge_md") or "")
        cnt = len(re.findall(r"<details\b[^>]*>\s*<summary\b[^>]*>", md, flags=re.I))
        total_details += cnt
        if "## 合上讲义想一想" not in md or cnt < 2:
            bad_cw.append((code, cnt))
    check(cw_count == 68, f"courseware_68_human.json has 68 lessons (got {cw_count})")
    check(len(bad_cw) == 0 and total_details >= 136, f"68/68 handouts have `## 合上讲义想一想` + 2 <details> Feynman prompts (total={total_details}, bad={bad_cw[:5]})")

    print("\n[4] Server Pillow 1080p Render Spot-Check on Merged V5.3 Master Script")
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from app.services.v5_mp4_exporter import render_vibe_beat_frame

    spot_specs = [
        ("p0_05_branching", "think", "v5_3_master_p0_05_think.png"),
        ("p2_13_knapsack_dp", "s3", "v5_3_master_p2_13_dp.png"),
        ("p5_03_network_flow", "s1", "v5_3_master_p5_03_brief_svg.png"),
        ("p5_03_network_flow", "think", "v5_3_master_p5_03_think.png"),
    ]
    for code, mode, fname in spot_specs:
        les = lessons[code]
        if mode == "s1":
            sc = les["scenes"][0]
            bt = sc["beats"][1]
        elif mode == "s3":
            sc = les["scenes"][2]
            bt = sc["beats"][-1]
        else:
            sc, bt = next((s, b) for s in les["scenes"] for b in s["beats"] if b.get("think_prompt"))
        out_p = OUT_DIR / fname
        render_vibe_beat_frame(les, sc, bt, out_p)
        check(out_p.exists() and out_p.stat().st_size > 20000, f"Rendered {fname} ({out_p.stat().st_size if out_p.exists() else 0} B)")

    print(f"\n=== V5.3 68-LESSON MASTER ASSETS AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  [X] {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
