"""V5 Sample Phase 1 Independent Auditor (SKILL, Rich Slides JSON, Vibe JSON, PPTX XML, Edge-TTS MP3s).

Strictly read-only against production/content files.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "packages" / "shared-specs" / "v5" / "samples"
PUBLIC_AUDIO = ROOT / "apps" / "web" / "public" / "v5-samples" / "audio"
SKILL_MD = ROOT / ".agents" / "skills" / "oi-slide-designer" / "SKILL.md"

ALL_LAYOUTS = {
    "cover",
    "story_card",
    "diagram",
    "bento_grid",
    "code_spotlight",
    "step_dryrun",
    "pitfall_vs",
    "quiz_card",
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
    "acwing",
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


def audit_skill() -> None:
    print("\n[1] SKILL.md Completeness Audit")
    check(SKILL_MD.is_file(), f"SKILL exists: {SKILL_MD}")
    if not SKILL_MD.is_file():
        return
    txt = SKILL_MD.read_text(encoding="utf-8")
    for req in [
        "name: oi-slide-designer",
        "bright_blocks",
        "dark_geek",
        "PptxGenJS",
        "13.333",
        *ALL_LAYOUTS,
    ]:
        check(req in txt, f"SKILL.md covers `{req}`")


def audit_slides_json() -> None:
    print("\n[2] slides_samples_2.json Audit (8 Layouts, Iron Law, Dryrun Math, g++ Compile)")
    p = SAMPLES / "slides_samples_2.json"
    check(p.is_file(), f"slides_samples_2.json exists ({p.stat().st_size if p.is_file() else 0} B)")
    data = json.loads(p.read_text(encoding="utf-8"))

    for code, expected_theme in [
        ("p0_01_computer_env", "bright_blocks"),
        ("p2_04_binary_search", "dark_geek"),
    ]:
        les = data["lessons"].get(code)
        check(les is not None, f"Lesson `{code}` present")
        if not les:
            continue
        check(les.get("theme") == expected_theme, f"{code} theme == `{expected_theme}` (got `{les.get('theme')}`)")
        slides = les.get("slides") or []
        check(9 <= len(slides) <= 10, f"{code} slide count in 9..10 (got {len(slides)})")
        layouts = {s.get("layout") for s in slides}
        check(ALL_LAYOUTS.issubset(layouts), f"{code} covers all 8 layouts (missing={sorted(ALL_LAYOUTS - layouts)})")

        low_blob = json.dumps(les, ensure_ascii=False).lower()
        found_slop = [w for w in BANNED_SLOP if w in low_blob]
        check(len(found_slop) == 0, f"{code} slides has 0 banned AI-slop words (found={found_slop})")

        if code == "p0_01_computer_env":
            before_fail = len(FAILURES)
            for s in slides:
                sid = s.get("id")
                if s.get("code"):
                    check(
                        s["code"].get("stdin", "") == "",
                        f"p0_01 slide {sid} code.stdin is strictly '' (got {repr(s['code'].get('stdin'))})",
                    )
                    check_p0_iron_law_code("\n".join(s["code"].get("lines") or []), f"slide {sid} code")
                if s.get("pitfall"):
                    check_p0_iron_law_code(str(s["pitfall"].get("bad_code") or ""), f"slide {sid} pitfall.bad_code")
                    check_p0_iron_law_code(str(s["pitfall"].get("good_code") or ""), f"slide {sid} pitfall.good_code")
                if s.get("quiz") and s["quiz"].get("code"):
                    check_p0_iron_law_code(str(s["quiz"]["code"]), f"slide {sid} quiz.code")
                # Also check non-code text does not teach forbidden syntax or complexity jargon
                s_txt = json.dumps(s, ensure_ascii=False)
                for tok in ["cin >>", "scanf(", "时间复杂度", "空间复杂度"]:
                    if tok in s_txt:
                        check(False, f"p0_01 slide {sid} mentions forbidden `{tok}`")
            if len(FAILURES) == before_fail:
                print("  [PASS] p0_01_computer_env slides 100% obey Iron Law (0 cin/scanf/vars/if/for/while, stdin=='')")

        if code == "p2_04_binary_search":
            check("l + (r - l) / 2" in json.dumps(les, ensure_ascii=False), "p2_04 includes `l + (r - l) / 2` anti-overflow")
            dr_slides = [s for s in slides if s.get("layout") == "step_dryrun"]
            check(len(dr_slides) >= 1, "p2_04 has step_dryrun slide")
            if dr_slides:
                steps = dr_slides[0].get("dryrun_steps") or []
                check(len(steps) >= 4, f"p2_04 step_dryrun has >= 4 steps (got {len(steps)})")
                expected_arr = [2, 5, 8, 12, 16, 23, 38, 56]
                for st in steps:
                    arr = st.get("array")
                    l_v, r_v, m_v, tgt = st.get("l"), st.get("r"), st.get("mid"), st.get("target")
                    check(
                        arr == expected_arr and tgt == 23,
                        f"p2_04 dryrun step {st.get('step')}: exact array & target=23",
                    )
                    if l_v is not None and r_v is not None and m_v is not None:
                        check(
                            m_v == l_v + (r_v - l_v) // 2,
                            f"p2_04 dryrun step {st.get('step')}: mid={m_v} == l+(r-l)//2 (l={l_v}, r={r_v}, a[mid]={arr[m_v]})",
                        )
                    check(bool(st.get("vars")) and bool(st.get("note")), f"p2_04 dryrun step {st.get('step')}: has vars & note")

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
                        check(cp.returncode == 0 and not cp.stderr.strip(), f"g++ -Wall -Wextra clean on {code}:{s['id']} (stderr={cp.stderr[:120]})")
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
                            check(rp.returncode == 0 and (not exp or got == exp), f"Run {code}:{s['id']} stdout exact match (got={repr(got[:60])})")


def audit_vibe_and_audio() -> None:
    print("\n[3] vibe_samples_2.json & Edge-TTS MP3 Audio Timeline Audit")
    p = SAMPLES / "vibe_samples_2.json"
    check(p.is_file(), f"vibe_samples_2.json exists ({p.stat().st_size if p.is_file() else 0} B)")
    data = json.loads(p.read_text(encoding="utf-8"))

    for code, expected_style, expected_voice in [
        ("p0_01_computer_env", "vibe_warm_dark", "zh-CN-XiaoxiaoNeural"),
        ("p2_04_binary_search", "vibe_cyber_dark", "zh-CN-YunjianNeural"),
    ]:
        les = data["lessons"].get(code)
        check(les is not None, f"Vibe lesson `{code}` present")
        if not les:
            continue
        check(les.get("style") == expected_style, f"{code} style == `{expected_style}`")
        check(les.get("voice") == expected_voice, f"{code} voice == `{expected_voice}`")
        scenes = les.get("scenes") or []
        check(7 <= len(scenes) <= 8, f"{code} scene count in 7..8 (got {len(scenes)})")
        total_ms = int(les.get("total_duration_ms") or 0)
        check(75000 <= total_ms <= 115000, f"{code} total_duration_ms={total_ms}ms (~{total_ms/1000:.2f}s in 75-115s)")

        # Check strict timeline contiguity (no overlap, no gap, exact end == total_duration_ms)
        cursor = 0
        timeline_ok = True
        for i, sc in enumerate(scenes):
            st = int(sc.get("start_ms", -1))
            dur = int(sc.get("duration_ms", 0))
            if st != cursor or dur <= 0:
                check(False, f"{code} scene[{i}] ({sc.get('id')}) bad timing: start={st} expected={cursor}, dur={dur}")
                timeline_ok = False
            cursor = st + dur
        check(timeline_ok and cursor == total_ms, f"{code} timeline contiguous & exact sum ({cursor}ms == {total_ms}ms)")

        low_blob = json.dumps(les, ensure_ascii=False).lower()
        found_slop = [w for w in BANNED_SLOP if w in low_blob]
        check(len(found_slop) == 0, f"{code} vibe script has 0 banned AI-slop words (found={found_slop})")

        if code == "p0_01_computer_env":
            before_fail = len(FAILURES)
            for sc in scenes:
                vis = sc.get("visual") or {}
                for k in ("lines", "bad_code", "good_code"):
                    if vis.get(k):
                        val = "\n".join(vis[k]) if isinstance(vis[k], list) else str(vis[k])
                        check_p0_iron_law_code(val, f"vibe {sc.get('id')}.{k}")
                narr = str(sc.get("narration") or "")
                for tok in ["cin", "scanf", "for循环", "while循环", "时间复杂度"]:
                    if tok in narr.lower():
                        check(False, f"p0_01 vibe {sc.get('id')} narration mentions `{tok}`")
            if len(FAILURES) == before_fail:
                print("  [PASS] p0_01_computer_env vibe script 100% obeys Iron Law")

        # Verify MP3 in BOTH samples/audio AND apps/web/public/v5-samples/audio
        mp3_a = SAMPLES / "audio" / f"{code}.mp3"
        mp3_b = PUBLIC_AUDIO / f"{code}.mp3"
        check(mp3_a.is_file() and mp3_b.is_file(), f"{code}.mp3 exists in both samples/audio & public/v5-samples/audio")
        if mp3_a.is_file() and mp3_b.is_file():
            h_a = hashlib.sha256(mp3_a.read_bytes()).hexdigest()
            h_b = hashlib.sha256(mp3_b.read_bytes()).hexdigest()
            check(h_a == h_b, f"{code}.mp3 byte-identical between samples/audio & public/ ({mp3_a.stat().st_size} B)")

            # Locate ffmpeg via PATH or imageio_ffmpeg
            import shutil
            ffmpeg_exe = shutil.which("ffmpeg")
            if not ffmpeg_exe:
                try:
                    import imageio_ffmpeg
                    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
                except Exception:
                    ffmpeg_exe = None

            check(bool(ffmpeg_exe), f"ffmpeg available ({ffmpeg_exe})")
            if ffmpeg_exe:
                # Inspect duration, audio stream, and non-silent human speech via ffmpeg + volumedetect
                vd = subprocess.run(
                    [ffmpeg_exe, "-i", str(mp3_a), "-af", "volumedetect", "-f", "null", "NUL"],
                    capture_output=True,
                    text=True,
                )
                err_txt = vd.stderr
                has_audio = "Audio: mp3" in err_txt
                m_dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err_txt)
                dur_s = (
                    int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
                    if m_dur
                    else 0.0
                )
                diff_ms = abs(dur_s * 1000.0 - total_ms)
                check(
                    has_audio and diff_ms <= 300.0,
                    f"{code}.mp3 audio stream valid & synced (mp3={dur_s:.2f}s vs json={total_ms/1000:.2f}s, diff={diff_ms:.0f}ms)",
                )
                m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err_txt)
                m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err_txt)
                mean_db = float(m_mean.group(1)) if m_mean else -99.0
                max_db = float(m_max.group(1)) if m_max else -99.0
                check(
                    mean_db > -35.0 and max_db > -10.0,
                    f"{code}.mp3 non-silent human speech (mean={mean_db} dB, max={max_db} dB)",
                )


def audit_pptx_xml() -> None:
    print("\n[4] Native-Editable 16:9 .pptx XML & Geometry Overflow Audit")
    NS = {
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }
    EXPECTED_CX = 12192000  # 13.333 in
    EXPECTED_CY = 6858000   # 7.5 in
    TOL = 60000             # ~0.065 in tolerance for decorative edge accents

    for code in ["p0_01_computer_env", "p2_04_binary_search"]:
        p = SAMPLES / f"{code}.pptx"
        check(p.is_file() and p.stat().st_size > 50000, f"{code}.pptx exists ({p.stat().st_size if p.is_file() else 0} B)")
        if not p.is_file():
            continue
        with zipfile.ZipFile(p) as zf:
            names = zf.namelist()
            pres_xml = ET.fromstring(zf.read("ppt/presentation.xml"))
            sld_sz = pres_xml.find("p:sldSz", NS)
            cx = int(sld_sz.attrib.get("cx", 0)) if sld_sz is not None else 0
            cy = int(sld_sz.attrib.get("cy", 0)) if sld_sz is not None else 0
            check(
                abs(cx - EXPECTED_CX) < 10000 and abs(cy - EXPECTED_CY) < 10000,
                f"{code}.pptx 16:9 slide size {cx}x{cy} EMU (13.333\"x7.5\")",
            )

            slide_files = sorted(
                [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
                key=lambda s: int(re.search(r"slide(\d+)\.xml", s).group(1)),
            )
            check(9 <= len(slide_files) <= 10, f"{code}.pptx contains {len(slide_files)} slides")

            empty_slides = []
            low_text_slides = []
            overflow_shapes = []
            full_raster_slides = []

            for sf in slide_files:
                root_el = ET.fromstring(zf.read(sf))
                # Count native editable text boxes (<p:sp> containing non-empty <a:t>)
                text_boxes = 0
                total_chars = 0
                for sp in root_el.findall(".//p:sp", NS):
                    texts = [t.text for t in sp.findall(".//a:t", NS) if t.text and t.text.strip()]
                    if texts:
                        text_boxes += 1
                        total_chars += sum(len(x) for x in texts)
                    xfrm = sp.find("p:spPr/a:xfrm", NS)
                    if xfrm is not None and texts:
                        off = xfrm.find("a:off", NS)
                        ext = xfrm.find("a:ext", NS)
                        if off is not None and ext is not None:
                            ox, oy = int(off.attrib.get("x", 0)), int(off.attrib.get("y", 0))
                            ex, ey = int(ext.attrib.get("cx", 0)), int(ext.attrib.get("cy", 0))
                            if ox < -TOL or oy < -TOL or (ox + ex) > (cx + TOL) or (oy + ey) > (cy + TOL):
                                overflow_shapes.append((sf, ox, oy, ox + ex, oy + ey, texts[0][:25]))

                # Check pictures (<p:pic>) are NOT full-slide dead screenshots (>75% of slide area)
                for pic in root_el.findall(".//p:pic", NS):
                    xfrm = pic.find("p:spPr/a:xfrm", NS)
                    if xfrm is not None:
                        ext = xfrm.find("a:ext", NS)
                        if ext is not None:
                            px, py = int(ext.attrib.get("cx", 0)), int(ext.attrib.get("cy", 0))
                            area_ratio = (px * py) / max(1, cx * cy)
                            if area_ratio > 0.75:
                                full_raster_slides.append((sf, round(area_ratio, 2)))

                if total_chars == 0:
                    empty_slides.append(sf)
                elif text_boxes < 3:
                    low_text_slides.append((sf, text_boxes))

            # Validate all embedded media files are valid PNG/JPEG (skip directory entries ending in '/')
            media_files = [n for n in names if n.startswith("ppt/media/") and not n.endswith("/")]
            bad_media = []
            media_dims = []
            for mf in media_files:
                raw = zf.read(mf)
                if len(raw) < 100 or not (raw.startswith(b"\x89PNG\r\n\x1a\n") or raw.startswith(b"\xff\xd8\xff")):
                    bad_media.append(mf)
                elif raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
                    w = int.from_bytes(raw[16:20], "big")
                    h = int.from_bytes(raw[20:24], "big")
                    media_dims.append(f"{mf}:{w}x{h}({len(raw)}B)")

            check(len(empty_slides) == 0, f"{code}.pptx has 0 empty slides ({empty_slides})")
            check(len(low_text_slides) == 0, f"{code}.pptx every slide has >= 3 native editable text boxes (low={low_text_slides})")
            check(len(full_raster_slides) == 0, f"{code}.pptx has 0 full-slide flattened raster screenshots ({full_raster_slides})")
            check(len(overflow_shapes) == 0, f"{code}.pptx has 0 out-of-bounds text boxes (overflow={overflow_shapes[:5]})")
            check(len(bad_media) == 0 and len(media_files) >= 1, f"{code}.pptx all {len(media_files)} embedded media files valid HiDPI PNG/JPEG ({media_dims})")


def audit_secrets() -> None:
    print("\n[5] V5 New Files Secret Hygiene Check")
    hits = []
    targets = [
        SKILL_MD,
        ROOT / "scripts" / "build_pptx_v5.mjs",
        ROOT / "scripts" / "generate_vibe_audio.py",
        SAMPLES / "slides_samples_2.json",
        SAMPLES / "vibe_samples_2.json",
    ]
    for p in targets:
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for s in SECRETS:
            if s in txt:
                hits.append((p.name, s))
    check(len(hits) == 0, f"0 hardcoded secrets across V5 deliverables (hits={hits})")


def main() -> int:
    audit_skill()
    audit_slides_json()
    audit_vibe_and_audio()
    audit_pptx_xml()
    audit_secrets()
    print(f"\n=== V5 PHASE 1 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
