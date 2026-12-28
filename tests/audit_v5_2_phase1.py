"""V5.2 Phase 1 Independent Auditor:
- SKILL.md V3 (Dual-Track Grammar 4-Step + Algorithm Template-Problem Editorial 4-Step)
- slides_samples_2.json (`v5.2-structured`): track/steps/step_index, Iron Law, problem_card, g++17 compile+run
- Native-editable 16:9 `_v5_2.pptx` XML, Step Ribbon, geometry overflow & HiDPI diagram extraction
- 3-way voice_audition/ MP3s + vibe_samples_2.json (`v5.2-structured-beats`) + YunyangNeural MP3 alignment
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "packages" / "shared-specs" / "v5" / "samples"
AUDITION = SAMPLES / "voice_audition"
PUBLIC_AUDIO = ROOT / "apps" / "web" / "public" / "v5-samples" / "audio"
SKILL_MD = ROOT / ".agents" / "skills" / "oi-slide-designer" / "SKILL.md"
BRAIN = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")

V52_LAYOUTS = {
    "cover",
    "concept_focus",
    "code_focus",
    "step_dryrun",
    "pitfall_single",
    "summary_takeaway",
}
BANNED_SLOP = [
    "暴力瓶颈", "痛点引入", "综上所述", "总而言之", "不难发现", "由此可见",
    "众所周知", "极大地提升", "极大地降低", "范式", "赋能", "闭环",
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


def check_p0_iron_law_code(src: str, ctx: str) -> None:
    no_cmt = re.sub(r"//.*", "", src)
    no_str = re.sub(r'"[^"]*"', '""', no_cmt)
    rules = [
        (r"\bcin\b", "cin"),
        (r"\bscanf\b", "scanf"),
        (r"\bgetline\b", "getline"),
        (r"\bif\s*\(", "if("),
        (r"\bfor\s*\(", "for("),
        (r"\bwhile\s*\(", "while("),
        (r"\b(long\s+long|double|float|char|bool|string)\s+[A-Za-z_]", "non-int var decl"),
        (r"\bint\s+(?!main\s*\()[A-Za-z_]", "int var decl"),
    ]
    for pat, label in rules:
        m = re.search(pat, no_str)
        if m:
            check(False, f"p0_01 IRON LAW violation in {ctx}: found `{label}` (`{m.group(0)}`)")


def probe_mp3(ffmpeg: str, path: pathlib.Path) -> tuple[bool, float, float, float]:
    vd = subprocess.run([ffmpeg, "-i", str(path), "-af", "volumedetect", "-f", "null", "NUL"], capture_output=True, text=True)
    err = vd.stderr
    ok = "Audio: mp3" in err
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    dur_s = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3)) if m_dur else 0.0
    m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
    m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
    return ok, dur_s, float(m_mean.group(1)) if m_mean else -99.0, float(m_max.group(1)) if m_max else -99.0


def audit_skill_v3() -> None:
    print("\n[1] SKILL.md V3 Dual-Track Audit")
    check(SKILL_MD.is_file(), "SKILL.md exists")
    if not SKILL_MD.is_file():
        return
    txt = SKILL_MD.read_text(encoding="utf-8")
    for req in [
        "V3", "grammar", "algorithm", "step_index", "problem_card",
        "clean_light", "clean_dark", "PptxGenJS", "YunyangNeural", "tts_text",
        "① 是什么", "① 模板题",
    ]:
        check(req in txt, f"SKILL.md V3 covers `{req}`")


def audit_slides_v52() -> None:
    print("\n[2] slides_samples_2.json (v5.2-structured) Dual-Track Audit")
    p = SAMPLES / "slides_samples_2.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    check(data.get("version") == "v5.2-structured", f"slides version == 'v5.2-structured' (got {data.get('version')})")

    specs = [
        ("p0_01_computer_env", "grammar", "clean_light"),
        ("p2_04_binary_search", "algorithm", "clean_dark"),
    ]
    for code, exp_track, exp_theme in specs:
        les = data["lessons"].get(code)
        check(les is not None, f"Lesson `{code}` present")
        if not les:
            continue
        check(les.get("track") == exp_track, f"{code} track == `{exp_track}` (got `{les.get('track')}`)")
        check(les.get("theme") == exp_theme, f"{code} theme == `{exp_theme}` (got `{les.get('theme')}`)")
        steps = les.get("steps") or []
        check(len(steps) == 4 and all(isinstance(x, str) and x.strip() for x in steps), f"{code} has 4 non-empty steps ({steps})")

        slides = les.get("slides") or []
        check(8 <= len(slides) <= 9, f"{code} slide count in 8..9 (got {len(slides)})")
        layouts = {s.get("layout") for s in slides}
        check(V52_LAYOUTS.issubset(layouts), f"{code} covers all 6 focused layouts (missing={sorted(V52_LAYOUTS - layouts)})")

        step_indices = [s.get("step_index") for s in slides]
        check(
            all(isinstance(i, int) and 0 <= i <= 3 for i in step_indices),
            f"{code} every slide has valid step_index in 0..3 ({step_indices})",
        )
        check(set(step_indices) == {0, 1, 2, 3}, f"{code} slides cover all 4 steps 0..3")
        check(step_indices == sorted(step_indices), f"{code} step_index progresses monotonically ({step_indices})")

        blob = json.dumps(les, ensure_ascii=False)
        slop = [w for w in BANNED_SLOP if w in blob.lower()]
        badges = [b for b in FAKE_ENGLISH_BADGES if b in blob]
        check(len(slop) == 0, f"{code} slides 0 AI clichés (found={slop})")
        check(len(badges) == 0, f"{code} slides 0 fake English badges (found={badges})")

        print(f"  --- {code} ({exp_track}) 4-Step Structured Progression ---")
        for i, s in enumerate(slides, 1):
            print(f"    S{i} [step={s.get('step_index')} | {s.get('layout')}] {s.get('title')}")

        if code == "p0_01_computer_env":
            check("机器人" not in blob, "p0_01 dropped contrived robot story in favor of clear beginner pedagogy")
            before = len(FAILURES)
            for s in slides:
                sid = s.get("id")
                if s.get("code"):
                    check(s["code"].get("stdin", "") == "", f"p0_01 {sid} stdin == ''")
                    check_p0_iron_law_code("\n".join(s["code"].get("lines") or []), f"slide {sid}.code")
                if s.get("pitfall"):
                    check_p0_iron_law_code(str(s["pitfall"].get("bad_code") or ""), f"slide {sid}.bad_code")
                    check_p0_iron_law_code(str(s["pitfall"].get("good_code") or ""), f"slide {sid}.good_code")
            if len(FAILURES) == before:
                print("  [PASS] p0_01_computer_env slides 100% obey Iron Law")

        if code == "p2_04_binary_search":
            check("字典" not in blob, "p2_04 dropped dictionary analogy in favor of template-problem editorial")
            prob_slides = [s for s in slides if s.get("problem_card")]
            check(len(prob_slides) >= 1, "p2_04 includes template `problem_card` on Step 1")
            if prob_slides:
                pc = prob_slides[0]["problem_card"]
                pc_blob = json.dumps(pc, ensure_ascii=False)
                check(
                    all(k in pc and pc[k] for k in ("title", "statement", "constraints", "sample_in", "sample_out")),
                    f"p2_04 problem_card has complete fields ({list(pc.keys())})",
                )
                check("10^5" in pc_blob or "10⁵" in pc_blob, "p2_04 problem_card specifies N,Q <= 10^5 constraints")
            check("10^10" in blob or "10¹⁰" in blob or "100 亿" in blob or "100亿" in blob, "p2_04 quantifies brute-force 10^10 TLE")
            check("l + (r - l) / 2" in blob, "p2_04 includes anti-overflow `l + (r - l) / 2`")
            check("-1" in blob, "p2_04 includes not-found `-1` validation")
            check("O((N" in blob or "O(log N)" in blob, "p2_04 summarizes time/space complexity")

        # Compile & run all runnable C++17 code blocks
        for s in slides:
            if s.get("code") and s["code"].get("lines"):
                src = "\n".join(s["code"]["lines"])
                if "int main" in src:
                    with tempfile.TemporaryDirectory() as td:
                        cpp = pathlib.Path(td) / "main.cpp"
                        exe = pathlib.Path(td) / "main.exe"
                        cpp.write_text(src, encoding="utf-8")
                        cp = subprocess.run(
                            ["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", str(cpp), "-o", str(exe)],
                            capture_output=True, text=True,
                        )
                        check(cp.returncode == 0 and not cp.stderr.strip(), f"g++ clean on {code}:{s['id']}")
                        if cp.returncode == 0:
                            rp = subprocess.run(
                                [str(exe)], input=s["code"].get("stdin", ""),
                                capture_output=True, text=True, timeout=5,
                            )
                            exp = (s["code"].get("stdout") or "").strip()
                            got = rp.stdout.strip()
                            check(rp.returncode == 0 and (not exp or got == exp), f"Run {code}:{s['id']} stdout match ({repr(got[:50])})")


def audit_pptx_v52() -> None:
    print("\n[3] Native-Editable 16:9 _v5_2.pptx XML, Step Ribbon & Geometry Audit")
    NS = {
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }
    EXPECTED_CX, EXPECTED_CY, TOL = 12192000, 6858000, 60000

    for code in ["p0_01_computer_env", "p2_04_binary_search"]:
        p = SAMPLES / f"{code}_v5_2.pptx"
        check(p.is_file() and p.stat().st_size > 50000, f"{p.name} exists ({p.stat().st_size if p.is_file() else 0} B)")
        if not p.is_file():
            continue
        with zipfile.ZipFile(p) as zf:
            names = zf.namelist()
            pres_xml = ET.fromstring(zf.read("ppt/presentation.xml"))
            sld_sz = pres_xml.find("p:sldSz", NS)
            cx = int(sld_sz.attrib.get("cx", 0)) if sld_sz is not None else 0
            cy = int(sld_sz.attrib.get("cy", 0)) if sld_sz is not None else 0
            check(abs(cx - EXPECTED_CX) < 10000 and abs(cy - EXPECTED_CY) < 10000, f"{p.name} 16:9 size {cx}x{cy} EMU")

            slide_files = sorted(
                [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
                key=lambda s: int(re.search(r"slide(\d+)\.xml", s).group(1)),
            )
            check(8 <= len(slide_files) <= 9, f"{p.name} has {len(slide_files)} slides")

            empty_slides, low_text, overflow, full_raster, rainbow_hits, missing_ribbon = [], [], [], [], [], []
            all_text = []
            for idx, sf in enumerate(slide_files, 1):
                root_el = ET.fromstring(zf.read(sf))
                if root_el.findall(".//a:gradFill", NS):
                    rainbow_hits.append(sf)
                tb, chars = 0, 0
                slide_texts = []
                for sp in root_el.findall(".//p:sp", NS):
                    texts = [t.text for t in sp.findall(".//a:t", NS) if t.text and t.text.strip()]
                    if texts:
                        tb += 1
                        chars += sum(len(x) for x in texts)
                        slide_texts.extend(texts)
                        all_text.extend(texts)
                    xfrm = sp.find("p:spPr/a:xfrm", NS)
                    if xfrm is not None and texts:
                        off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
                        if off is not None and ext is not None:
                            ox, oy = int(off.attrib.get("x", 0)), int(off.attrib.get("y", 0))
                            ex, ey = int(ext.attrib.get("cx", 0)), int(ext.attrib.get("cy", 0))
                            if ox < -TOL or oy < -TOL or (ox + ex) > (cx + TOL) or (oy + ey) > (cy + TOL):
                                overflow.append((sf, texts[0][:25]))
                for pic in root_el.findall(".//p:pic", NS):
                    xfrm = pic.find("p:spPr/a:xfrm", NS)
                    if xfrm is not None:
                        ext = xfrm.find("a:ext", NS)
                        if ext is not None:
                            px, py = int(ext.attrib.get("cx", 0)), int(ext.attrib.get("cy", 0))
                            if (px * py) / max(1, cx * cy) > 0.75:
                                full_raster.append(sf)
                if chars == 0:
                    empty_slides.append(sf)
                elif tb < 5:
                    low_text.append((sf, tb))
                joined = " ".join(slide_texts)
                if not all(sym in joined for sym in ("①", "②", "③", "④")):
                    missing_ribbon.append(sf)

            media_files = [n for n in names if n.startswith("ppt/media/") and not n.endswith("/")]
            bad_media, dims = [], []
            for mf in media_files:
                raw = zf.read(mf)
                if len(raw) < 100 or not (raw.startswith(b"\x89PNG\r\n\x1a\n") or raw.startswith(b"\xff\xd8\xff")):
                    bad_media.append(mf)
                elif raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
                    dims.append(f"{mf}:{int.from_bytes(raw[16:20],'big')}x{int.from_bytes(raw[20:24],'big')}")
                    dest = BRAIN / f"v5_2_pptx_{code}_{pathlib.Path(mf).name}"
                    dest.write_bytes(raw)

            check(len(empty_slides) == 0, f"{p.name} 0 empty slides")
            check(len(low_text) == 0, f"{p.name} every slide >= 5 native editable text boxes (low={low_text})")
            check(len(missing_ribbon) == 0, f"{p.name} every slide renders 4-step Step Ribbon ①②③④ (missing={missing_ribbon})")
            check(len(full_raster) == 0, f"{p.name} 0 full-slide flattened rasters")
            check(len(overflow) == 0, f"{p.name} 0 out-of-bounds text boxes (overflow={overflow[:5]})")
            check(len(rainbow_hits) == 0, f"{p.name} 0 flashy gradient/rainbow bars ({rainbow_hits})")
            check(len(bad_media) == 0 and len(media_files) >= 1, f"{p.name} valid HiDPI diagram PNGs ({dims})")
            blob = " ".join(all_text)
            check(
                not any(w in blob.lower() for w in BANNED_SLOP) and not any(b in blob for b in FAKE_ENGLISH_BADGES),
                f"{p.name} XML text has 0 AI clichés & 0 fake badges",
            )


def audit_audition_and_vibe_v52() -> None:
    print("\n[4] 3-Way Voice Auditions & vibe_samples_2.json (v5.2-structured-beats) Audit")
    ffmpeg = get_ffmpeg()

    for fn in ["A_yunxi_gentle.mp3", "B_yunyang_warm.mp3", "C_yunjian_bright.mp3"]:
        ap = AUDITION / fn
        check(ap.is_file() and ap.stat().st_size > 20_000, f"Audition MP3 `{fn}` exists ({ap.stat().st_size if ap.is_file() else 0} B)")
        if ap.is_file():
            ok, dur_s, mean_db, max_db = probe_mp3(ffmpeg, ap)
            check(ok and 8.0 <= dur_s <= 25.0 and mean_db > -35.0 and max_db > -10.0, f"Audition `{fn}` valid ({dur_s:.2f}s, mean={mean_db} dB, max={max_db} dB)")

    p = SAMPLES / "vibe_samples_2.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    check(data.get("version") == "v5.2-structured-beats", f"vibe version == 'v5.2-structured-beats' (got {data.get('version')})")

    gp = subprocess.run([sys.executable, str(ROOT / "scripts" / "tts_pronunciation_guard.py"), str(p)], capture_output=True, text=True)
    check(gp.returncode == 0, f"tts_pronunciation_guard.py exited 0 (out={gp.stdout.strip()[:120]})")

    raw_sym_re = re.compile(r"(<<|>>|!=|<=|>=|==|\[|\]|\{|\}|;|//|O\(|cout|endl|main\(\)|scanf|\bmid\b|\bint\b|\bl\b|\br\b)", re.I)

    total_beats = 0
    for code, exp_track in [("p0_01_computer_env", "grammar"), ("p2_04_binary_search", "algorithm")]:
        les = data["lessons"].get(code)
        check(les is not None, f"Vibe lesson `{code}` present")
        if not les:
            continue
        check(les.get("track") == exp_track, f"{code} vibe track == `{exp_track}`")
        check(len(les.get("steps") or []) == 4, f"{code} vibe has 4 steps")
        check(les.get("voice") == "zh-CN-YunyangNeural", f"{code} uses warm magnetic zh-CN-YunyangNeural (got {les.get('voice')})")
        scenes = les.get("scenes") or []
        check(5 <= len(scenes) <= 7, f"{code} has 5..7 scenes (got {len(scenes)})")
        sc_steps = [sc.get("step_index") for sc in scenes]
        check(all(isinstance(i, int) and 0 <= i <= 3 for i in sc_steps) and set(sc_steps) == {0, 1, 2, 3}, f"{code} scenes cover steps 0..3 ({sc_steps})")
        check(sc_steps == sorted(sc_steps), f"{code} scene step_index monotonic ({sc_steps})")

        total_ms = int(les.get("total_duration_ms") or 0)
        check(70000 <= total_ms <= 100000, f"{code} total_duration_ms={total_ms}ms (~{total_ms/1000:.2f}s)")

        blob = json.dumps(les, ensure_ascii=False)
        check(not any(w in blob.lower() for w in BANNED_SLOP), f"{code} vibe script 0 AI clichés")
        if code == "p0_01_computer_env":
            check("机器人" not in blob, "p0_01 vibe dropped robot story")
        else:
            check("字典" not in blob, "p2_04 vibe dropped dictionary analogy")

        cursor = 0
        sym_hits = []
        for sc in scenes:
            beats = sc.get("beats") or []
            check(len(beats) >= 1, f"{code} scene {sc.get('id')} has >= 1 beats")
            if not beats:
                continue
            check(int(sc["start_ms"]) == cursor, f"{code} scene {sc.get('id')} start_ms={sc['start_ms']} == cursor={cursor}")
            sc_start = cursor
            for bt in beats:
                total_beats += 1
                bs, be, bd = int(bt.get("start_ms", -1)), int(bt.get("end_ms", -1)), int(bt.get("duration_ms", -1))
                if bs != cursor or bd <= 0 or be != bs + bd:
                    check(False, f"{code} beat {bt.get('id')} broken timeline: s={bs}, e={be}, d={bd}, exp={cursor}")
                cursor = be
                tts, sub, foc = str(bt.get("tts_text") or ""), str(bt.get("subtitle") or ""), bt.get("focus")
                m_sym = raw_sym_re.search(tts)
                if m_sym:
                    sym_hits.append((bt.get("id"), m_sym.group(0), tts))
                check(bool(sub) and bool(tts) and isinstance(foc, dict), f"beat {bt.get('id')} has subtitle/tts_text/focus")
                if isinstance(foc, dict):
                    vis = sc.get("visual") or {}
                    stype = sc.get("type")
                    if stype == "code_walkthrough":
                        n_lines, n_out = len(vis.get("lines") or []), len(vis.get("stdout_lines") or [])
                        rl, hl, so = int(foc.get("reveal_lines") or 0), foc.get("highlight_lines") or [], int(foc.get("show_stdout_count") or 0)
                        if not (1 <= rl <= n_lines and all(1 <= x <= n_lines for x in hl) and 0 <= so <= n_out):
                            check(False, f"beat {bt.get('id')} out-of-range code focus {foc}")
                    elif stype == "array_dryrun":
                        n_arr = len(vis.get("array") or [])
                        lv, rv, mv = foc.get("l"), foc.get("r"), foc.get("mid")
                        if not (0 <= lv <= rv < n_arr and (mv is None or 0 <= mv < n_arr)):
                            check(False, f"beat {bt.get('id')} out-of-range array focus {foc}")
                    elif stype == "concept_visual" and vis.get("mode") == "pipeline":
                        node_ids = {nd.get("id") for nd in (vis.get("nodes") or [])}
                        if foc.get("active_node_id") not in node_ids:
                            check(False, f"beat {bt.get('id')} unknown pipeline node {foc.get('active_node_id')}")
                    elif stype == "summary_close":
                        n_pts = len(vis.get("points") or [])
                        vc = int(foc.get("visible_count") or 0)
                        if not (1 <= vc <= n_pts):
                            check(False, f"beat {bt.get('id')} invalid visible_count {vc}/{n_pts}")
            check(int(sc["duration_ms"]) == cursor - sc_start, f"{code} scene {sc.get('id')} duration_ms matches beats sum")
            if code == "p0_01_computer_env":
                vis = sc.get("visual") or {}
                for k in ("lines", "bad_code", "good_code"):
                    if vis.get(k):
                        val = "\n".join(vis[k]) if isinstance(vis[k], list) else str(vis[k])
                        check_p0_iron_law_code(val, f"vibe {sc.get('id')}.{k}")

        check(cursor == total_ms, f"{code} beat timeline exact sum ({cursor}ms == {total_ms}ms)")
        check(len(sym_hits) == 0, f"{code} 0 raw C++ symbols/identifiers fed to TTS (hits={sym_hits})")

        mp3_a = SAMPLES / "audio" / f"{code}.mp3"
        mp3_b = PUBLIC_AUDIO / f"{code}.mp3"
        check(mp3_a.is_file() and mp3_b.is_file(), f"{code}.mp3 exists in both samples/audio & public")
        if mp3_a.is_file() and mp3_b.is_file():
            check(
                hashlib.sha256(mp3_a.read_bytes()).hexdigest() == hashlib.sha256(mp3_b.read_bytes()).hexdigest(),
                f"{code}.mp3 byte-identical ({mp3_a.stat().st_size} B)",
            )
            ok, dur_s, mean_db, max_db = probe_mp3(ffmpeg, mp3_a)
            diff_ms = abs(dur_s * 1000.0 - total_ms)
            check(ok and diff_ms <= 150.0, f"{code}.mp3 valid & aligned (mp3={dur_s:.2f}s vs beats={total_ms/1000:.2f}s, diff={diff_ms:.0f}ms)")
            check(mean_db > -35.0 and max_db > -10.0, f"{code}.mp3 clear balanced audio (mean={mean_db} dB, max={max_db} dB)")

    print(f"  [INFO] Total atomic beats audited: {total_beats}")


def main() -> int:
    audit_skill_v3()
    audit_slides_v52()
    audit_pptx_v52()
    audit_audition_and_vibe_v52()
    print(f"\n=== V5.2 PHASE 1 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
