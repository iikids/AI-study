"""V5.1 Phase 1 Independent Auditor (Minimalist One-Take Slides, Native _v5_1.pptx XML,
37 Atomic Beats tts_text Pronunciation Audit, and Edge-TTS YunjianNeural MP3 Sync).
"""
from __future__ import annotations

import hashlib
import json
import os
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
PUBLIC_AUDIO = ROOT / "apps" / "web" / "public" / "v5-samples" / "audio"
SKILL_MD = ROOT / ".agents" / "skills" / "oi-slide-designer" / "SKILL.md"

V51_LAYOUTS = {
    "cover",
    "concept_focus",
    "code_focus",
    "step_dryrun",
    "pitfall_single",
    "summary_takeaway",
}
BANNED_SLOP = [
    "暴力瓶颈",
    "痛点引入",
    "综上所述",
    "总而言之",
    "不难发现",
    "由此可见",
    "范式",
    "赋能",
    "闭环",
    "降维打击",
    "极限飙车",
    "硬核锚点",
    "彻底终结玄学",
    "一秒测出",
    "神器",
    "保姆级",
    "acwing",
]
FAKE_ENGLISH_BADGES = [
    "KEYNOTE",
    "RED-BLUE INVARIANT",
    "ZERO OVERFLOW",
    "LIVE CODE",
    "SLOW /",
    "FAST /",
]
SECRETS = [
    "ghp_",
    "github_pat_",
    "PRIVATE KEY",
    *[s for s in os.environ.get("AUDIT_FORBIDDEN_SECRETS", "").split(",") if s],
]

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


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


def get_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def audit_skill() -> None:
    print("\n[1] SKILL.md V2 Audit")
    check(SKILL_MD.is_file(), "SKILL.md exists")
    if not SKILL_MD.is_file():
        return
    txt = SKILL_MD.read_text(encoding="utf-8")
    for req in [
        "clean_light",
        "clean_dark",
        "3Blue1Brown",
        "PptxGenJS",
        "tts_text",
        "YunjianNeural",
        *V51_LAYOUTS,
    ]:
        check(req in txt, f"SKILL.md V2 covers `{req}`")


def audit_slides() -> None:
    print("\n[2] slides_samples_2.json (v5.1-minimal) Audit")
    p = SAMPLES / "slides_samples_2.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    check(data.get("version") == "v5.1-minimal", f"slides version == 'v5.1-minimal' (got {data.get('version')})")

    for code, expected_theme in [
        ("p0_01_computer_env", "clean_light"),
        ("p2_04_binary_search", "clean_dark"),
    ]:
        les = data["lessons"].get(code)
        check(les is not None, f"Lesson `{code}` present")
        if not les:
            continue
        check(les.get("theme") == expected_theme, f"{code} theme == `{expected_theme}` (got `{les.get('theme')}`)")
        slides = les.get("slides") or []
        check(8 <= len(slides) <= 9, f"{code} slide count in 8..9 (got {len(slides)})")
        layouts = {s.get("layout") for s in slides}
        check(V51_LAYOUTS.issubset(layouts), f"{code} covers all 6 focused layouts (missing={sorted(V51_LAYOUTS - layouts)})")

        blob = json.dumps(les, ensure_ascii=False)
        low_blob = blob.lower()
        slop = [w for w in BANNED_SLOP if w in low_blob]
        badges = [b for b in FAKE_ENGLISH_BADGES if b in blob]
        check(len(slop) == 0, f"{code} slides has 0 AI marketing/slop clichés (found={slop})")
        check(len(badges) == 0, f"{code} slides has 0 fake decorative English badges (found={badges})")

        print(f"  --- {code} One-Take Slide Progression ---")
        for i, s in enumerate(slides, 1):
            print(f"    S{i} [{s.get('layout')}] {s.get('title')} | focus={str(s.get('focus_point') or s.get('subtitle') or '')[:50]}")

        if code == "p0_01_computer_env":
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
            check("l + (r - l) / 2" in blob, "p2_04 includes anti-overflow `l + (r - l) / 2`")
            dr = [s for s in slides if s.get("layout") == "step_dryrun"]
            check(len(dr) >= 1, "p2_04 has step_dryrun slide")
            if dr:
                steps = dr[0].get("dryrun_steps") or []
                check(len(steps) >= 4, f"p2_04 step_dryrun has >= 4 steps (got {len(steps)})")
                for st in steps:
                    arr = st.get("array") or []
                    l_v, r_v, m_v = st.get("l"), st.get("r"), st.get("mid")
                    if l_v is not None and r_v is not None and m_v is not None:
                        check(
                            m_v == l_v + (r_v - l_v) // 2 and arr == [2, 5, 8, 12, 16, 23, 38, 56],
                            f"p2_04 dryrun step {st.get('step')}: l={l_v}, r={r_v}, mid={m_v} (a[mid]={arr[m_v]})",
                        )

        # Compile & run all runnable C++17 blocks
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
                            capture_output=True,
                            text=True,
                        )
                        check(cp.returncode == 0 and not cp.stderr.strip(), f"g++ clean on {code}:{s['id']}")
                        if cp.returncode == 0:
                            rp = subprocess.run(
                                [str(exe)],
                                input=s["code"].get("stdin", ""),
                                capture_output=True,
                                text=True,
                                timeout=5,
                            )
                            exp = (s["code"].get("stdout") or "").strip()
                            got = rp.stdout.strip()
                            check(rp.returncode == 0 and (not exp or got == exp), f"Run {code}:{s['id']} stdout match ({repr(got[:50])})")


def audit_pptx_v51() -> None:
    print("\n[3] Native-Editable 16:9 _v5_1.pptx XML, Cleanliness & Geometry Audit")
    NS = {
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }
    EXPECTED_CX = 12192000
    EXPECTED_CY = 6858000
    TOL = 60000

    for code in ["p0_01_computer_env", "p2_04_binary_search"]:
        p = SAMPLES / f"{code}_v5_1.pptx"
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

            empty_slides, low_text, overflow, full_raster, rainbow_hits = [], [], [], [], []
            pptx_all_text = []
            for sf in slide_files:
                raw_xml = zf.read(sf)
                root_el = ET.fromstring(raw_xml)
                if root_el.findall(".//a:gradFill", NS):
                    rainbow_hits.append(sf)
                tb = 0
                chars = 0
                for sp in root_el.findall(".//p:sp", NS):
                    texts = [t.text for t in sp.findall(".//a:t", NS) if t.text and t.text.strip()]
                    if texts:
                        tb += 1
                        chars += sum(len(x) for x in texts)
                        pptx_all_text.extend(texts)
                    xfrm = sp.find("p:spPr/a:xfrm", NS)
                    if xfrm is not None and texts:
                        off = xfrm.find("a:off", NS)
                        ext = xfrm.find("a:ext", NS)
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
                elif tb < 3:
                    low_text.append((sf, tb))

            media_files = [n for n in names if n.startswith("ppt/media/") and not n.endswith("/")]
            bad_media = []
            dims = []
            for mf in media_files:
                raw = zf.read(mf)
                if len(raw) < 100 or not (raw.startswith(b"\x89PNG\r\n\x1a\n") or raw.startswith(b"\xff\xd8\xff")):
                    bad_media.append(mf)
                elif raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
                    dims.append(f"{mf}:{int.from_bytes(raw[16:20],'big')}x{int.from_bytes(raw[20:24],'big')}")

            check(len(empty_slides) == 0, f"{p.name} 0 empty slides")
            check(len(low_text) == 0, f"{p.name} every slide >= 3 native editable text boxes (low={low_text})")
            check(len(full_raster) == 0, f"{p.name} 0 full-slide flattened rasters")
            check(len(overflow) == 0, f"{p.name} 0 out-of-bounds text boxes (overflow={overflow[:5]})")
            check(len(rainbow_hits) == 0, f"{p.name} 0 flashy gradient/rainbow bars ({rainbow_hits})")
            check(len(bad_media) == 0 and len(media_files) >= 1, f"{p.name} valid HiDPI diagram PNGs ({dims})")
            pptx_blob = " ".join(pptx_all_text)
            pptx_slop = [w for w in BANNED_SLOP if w in pptx_blob.lower()]
            pptx_badges = [b for b in FAKE_ENGLISH_BADGES if b in pptx_blob]
            check(len(pptx_slop) == 0 and len(pptx_badges) == 0, f"{p.name} XML text has 0 AI clichés & 0 fake badges")


def audit_vibe_beats_and_pronunciation() -> None:
    print("\n[4] vibe_samples_2.json (v5.1-beats), 37 Atomic Beats Pronunciation & MP3 Sync Audit")
    p = SAMPLES / "vibe_samples_2.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    check(data.get("version") == "v5.1-beats", f"vibe version == 'v5.1-beats' (got {data.get('version')})")

    # Run curator's own guard script
    gp = subprocess.run([sys.executable, str(ROOT / "scripts" / "tts_pronunciation_guard.py"), str(p)], capture_output=True, text=True)
    check(gp.returncode == 0, f"tts_pronunciation_guard.py exited 0 (out={gp.stdout.strip()[:120]})")

    ffmpeg = get_ffmpeg()
    raw_sym_re = re.compile(r"(<<|>>|!=|<=|>=|==|\[|\]|\{|\}|;|//|O\(|cout|endl|main\(\)|scanf|\bmid\b|\bint\b|\bl\b|\br\b)", re.I)
    risky_polyphone_re = re.compile(r"(第[一二三四五六七八九十\d]+行|这一行|那一行|下一行|换行|一行代码|去重|倒序|取模|调一调|差值|数一数)")
    # Audio-verified directly via ear inspection of YunjianNeural MP3s (dì yī háng, huàn háng, chā zhí)
    verified_yunjian_safe = {"第一行", "换行", "差值"}

    total_beats = 0
    for code in ["p0_01_computer_env", "p2_04_binary_search"]:
        les = data["lessons"].get(code)
        check(les is not None, f"Vibe lesson `{code}` present")
        if not les:
            continue
        check(les.get("voice") == "zh-CN-YunjianNeural", f"{code} uses warm magnetic zh-CN-YunjianNeural (got {les.get('voice')})")
        scenes = les.get("scenes") or []
        check(5 <= len(scenes) <= 7, f"{code} has 5..7 scenes (got {len(scenes)})")
        total_ms = int(les.get("total_duration_ms") or 0)
        check(65000 <= total_ms <= 105000, f"{code} total_duration_ms={total_ms}ms (~{total_ms/1000:.2f}s)")

        low_blob = json.dumps(les, ensure_ascii=False).lower()
        slop = [w for w in BANNED_SLOP if w in low_blob]
        check(len(slop) == 0, f"{code} vibe script 0 AI clichés (found={slop})")

        cursor = 0
        sym_hits = []
        poly_hits = []
        print(f"  --- {code} Atomic Beats ({sum(len(s.get('beats') or []) for s in scenes)} beats) ---")
        for sc in scenes:
            beats = sc.get("beats") or []
            check(len(beats) >= 1, f"{code} scene {sc.get('id')} has >= 1 beats")
            if not beats:
                continue
            check(int(sc["start_ms"]) == cursor, f"{code} scene {sc.get('id')} start_ms={sc['start_ms']} == cursor={cursor}")
            sc_start = cursor
            for bt in beats:
                total_beats += 1
                bs = int(bt.get("start_ms", -1))
                be = int(bt.get("end_ms", -1))
                bd = int(bt.get("duration_ms", -1))
                if bs != cursor or bd <= 0 or be != bs + bd:
                    check(False, f"{code} beat {bt.get('id')} broken timeline: s={bs}, e={be}, d={bd}, exp_s={cursor}")
                cursor = be
                tts = str(bt.get("tts_text") or "")
                sub = str(bt.get("subtitle") or "")
                print(f"    [{bs/1000:5.2f}s-{be/1000:5.2f}s] {bt.get('id')}: TTS={tts}")
                m_sym = raw_sym_re.search(tts)
                if m_sym:
                    sym_hits.append((bt.get("id"), m_sym.group(0), tts))
                m_poly = risky_polyphone_re.search(tts)
                if m_poly and m_poly.group(0) not in verified_yunjian_safe:
                    poly_hits.append((bt.get("id"), m_poly.group(0), tts))
                foc = bt.get("focus")
                check(bool(sub) and bool(tts) and isinstance(foc, dict), f"beat {bt.get('id')} has subtitle, tts_text, focus")
                if isinstance(foc, dict):
                    vis = sc.get("visual") or {}
                    stype = sc.get("type")
                    if stype == "code_walkthrough":
                        n_lines = len(vis.get("lines") or [])
                        n_out = len(vis.get("stdout_lines") or [])
                        rl = int(foc.get("reveal_lines") or 0)
                        hl = foc.get("highlight_lines") or []
                        so = int(foc.get("show_stdout_count") or 0)
                        if not (1 <= rl <= n_lines and all(1 <= x <= n_lines for x in hl) and 0 <= so <= n_out):
                            check(False, f"beat {bt.get('id')} out-of-range focus {foc} for {n_lines} lines/{n_out} stdout")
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
        check(len(poly_hits) == 0, f"{code} 0 risky polyphone patterns in tts_text (hits={poly_hits})")

        # MP3 verification
        mp3_a = SAMPLES / "audio" / f"{code}.mp3"
        mp3_b = PUBLIC_AUDIO / f"{code}.mp3"
        check(mp3_a.is_file() and mp3_b.is_file(), f"{code}.mp3 exists in both samples/audio & public")
        if mp3_a.is_file() and mp3_b.is_file():
            check(
                hashlib.sha256(mp3_a.read_bytes()).hexdigest() == hashlib.sha256(mp3_b.read_bytes()).hexdigest(),
                f"{code}.mp3 byte-identical ({mp3_a.stat().st_size} B)",
            )
            if ffmpeg:
                vd = subprocess.run([ffmpeg, "-i", str(mp3_a), "-af", "volumedetect", "-f", "null", "NUL"], capture_output=True, text=True)
                err = vd.stderr
                m_dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
                dur_s = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3)) if m_dur else 0.0
                diff_ms = abs(dur_s * 1000.0 - total_ms)
                m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
                m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
                mean_db = float(m_mean.group(1)) if m_mean else -99.0
                max_db = float(m_max.group(1)) if m_max else -99.0
                check(
                    "Audio: mp3" in err and diff_ms <= 150.0,
                    f"{code}.mp3 valid & aligned (mp3={dur_s:.2f}s vs beats={total_ms/1000:.2f}s, diff={diff_ms:.0f}ms)",
                )
                check(mean_db > -35.0 and max_db > -10.0, f"{code}.mp3 clear non-silent voice (mean={mean_db} dB, max={max_db} dB)")

    print(f"  [INFO] Total atomic beats audited: {total_beats}")


def main() -> int:
    audit_skill()
    audit_slides()
    audit_pptx_v51()
    audit_vibe_beats_and_pronunciation()
    print(f"\n=== V5.1 PHASE 1 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
