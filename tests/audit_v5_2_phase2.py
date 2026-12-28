"""V5.2 Phase 2 Independent Auditor:
- Frontend build chunks, asset parity & 9 HD previews (`previews_v5_2/`)
- 1080p 30fps H.264/AAC `_v5_2.mp4` specs, YunyangNeural mixed audio & dynamic 0ms beat-sync frame extraction
- Live Playwright 1440x900 E2E audit (Step Ribbon, Algorithm problem_card, non-blank t=0 poster, 0 errors)
- 1920x1080 export route zero-overflow checks & secret hygiene scan
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import pathlib
import re
import shutil
import socketserver
import subprocess
import sys
import threading
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "packages" / "shared-specs" / "v5" / "samples"
PREVIEWS_V52 = SAMPLES / "previews_v5_2"
DIST = ROOT / "apps" / "web" / "dist"
BRAIN = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
CHROME_EXE = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"

BANNED_SLOP = [
    "暴力瓶颈", "痛点引入", "综上所述", "总而言之", "不难发现", "由此可见",
    "降维打击", "极限飙车", "硬核锚点", "彻底终结玄学", "一秒测出", "神器", "保姆级", "acwing",
]
FAKE_ENGLISH_BADGES = [
    "KEYNOTE", "RED-BLUE INVARIANT", "ZERO OVERFLOW", "LIVE CODE", "SLOW /", "FAST /", "PRO TIP",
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


def get_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def audit_dist_and_previews() -> None:
    print("\n[1] Frontend Build Chunks, Asset Parity & previews_v5_2 Audit")
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    preloads = re.findall(r'rel="modulepreload"[^>]+href="([^"]+)"', index_html)
    check(
        len(preloads) == 1 and "vendor-react" in preloads[0],
        f"dist/index.html preloads ONLY vendor-react (preloads={preloads})",
    )
    assets_dir = DIST / "assets"
    monaco_chunks = [p.name for p in assets_dir.glob("vendor-monaco*.js")]
    v5_chunks = [p for p in assets_dir.glob("V5SampleShowcasePage*.js")]
    check(len(monaco_chunks) == 1, f"Exactly 1 lazy vendor-monaco chunk ({monaco_chunks})")
    check(
        len(v5_chunks) == 1 and v5_chunks[0].stat().st_size < 100_000,
        f"Lazy V5SampleShowcasePage chunk compact ({[(p.name, p.stat().st_size) for p in v5_chunks]})",
    )

    for rel in [
        "slides_samples_2.json",
        "vibe_samples_2.json",
        "audio/p0_01_computer_env.mp3",
        "audio/p2_04_binary_search.mp3",
    ]:
        src = SAMPLES / rel
        dst = DIST / "v5-samples" / rel
        check(
            src.is_file() and dst.is_file()
            and hashlib.sha256(src.read_bytes()).hexdigest() == hashlib.sha256(dst.read_bytes()).hexdigest(),
            f"dist/v5-samples/{rel} byte-identical to samples/{rel}",
        )

    pngs = sorted(PREVIEWS_V52.glob("*.png")) if PREVIEWS_V52.is_dir() else []
    check(len(pngs) == 9, f"previews_v5_2 has 9 HD PNG previews (got {len(pngs)}: {[p.name for p in pngs]})")
    for p in pngs:
        raw = p.read_bytes()
        valid = raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24
        w = int.from_bytes(raw[16:20], "big") if valid else 0
        h = int.from_bytes(raw[20:24], "big") if valid else 0
        check(valid and w == 1920 and h == 1080 and len(raw) > 20_000, f"Preview {p.name} valid 1920x1080 PNG ({len(raw)} B)")


def find_beat(lesson: dict, predicate) -> dict | None:
    for sc in lesson.get("scenes") or []:
        for bt in sc.get("beats") or []:
            if predicate(sc, bt):
                return {"scene": sc, "beat": bt}
    return None


def audit_mp4_and_extract_sync_frames() -> None:
    print("\n[2] V5.2 _v5_2.mp4 Technical Specs & Dynamic 0ms Beat-Sync Frame Extraction")
    ffmpeg = get_ffmpeg()
    vibe = json.loads((SAMPLES / "vibe_samples_2.json").read_text(encoding="utf-8"))

    # Build dynamic extraction plan directly from V5.2 beat timestamps
    p0 = vibe["lessons"]["p0_01_computer_env"]
    p2 = vibe["lessons"]["p2_04_binary_search"]

    p0_stdout1 = find_beat(p0, lambda sc, bt: sc.get("type") == "code_walkthrough" and (bt.get("focus") or {}).get("show_stdout_count") == 1)
    p0_stdout2 = find_beat(p0, lambda sc, bt: sc.get("type") == "code_walkthrough" and (bt.get("focus") or {}).get("show_stdout_count") == 2)
    p0_fix = find_beat(p0, lambda sc, bt: sc.get("type") == "pitfall_fix" and (bt.get("focus") or {}).get("stage") == "fix")

    p2_cmp = find_beat(p2, lambda sc, bt: sc.get("type") == "concept_visual" and (bt.get("focus") or {}).get("highlight_side") == "right")
    p2_found = find_beat(p2, lambda sc, bt: sc.get("type") == "array_dryrun" and (bt.get("focus") or {}).get("status") == "found")
    p2_mid_code = find_beat(p2, lambda sc, bt: sc.get("type") == "code_walkthrough" and 3 in ((bt.get("focus") or {}).get("highlight_lines") or []))
    p2_fix = find_beat(p2, lambda sc, bt: sc.get("type") == "pitfall_fix" and (bt.get("focus") or {}).get("stage") == "fix")

    extract_plan: dict[str, list[tuple[float, str, str]]] = {
        "p0_01_computer_env": [
            (0.0, "v5_2_mp4_p0_0_0s_poster.png", "t=0.0s opening poster"),
        ],
        "p2_04_binary_search": [
            (0.0, "v5_2_mp4_p2_0_0s_poster.png", "t=0.0s opening poster"),
        ],
    }

    if p0_stdout1:
        s_ms = p0_stdout1["beat"]["start_ms"]
        extract_plan["p0_01_computer_env"].append(((s_ms - 350) / 1000.0, "v5_2_mp4_p0_pre_stdout.png", f"350ms BEFORE {p0_stdout1['beat']['id']} stdout=1 ({s_ms}ms)"))
        extract_plan["p0_01_computer_env"].append(((s_ms + 350) / 1000.0, "v5_2_mp4_p0_post_stdout.png", f"350ms AFTER {p0_stdout1['beat']['id']} stdout=1 ({s_ms}ms)"))
    if p0_stdout2:
        b = p0_stdout2["beat"]
        extract_plan["p0_01_computer_env"].append(((b["start_ms"] + b["end_ms"]) / 2000.0, "v5_2_mp4_p0_calc8_beat.png", f"mid {b['id']} ({b['subtitle'][:20]})"))
    if p0_fix:
        b = p0_fix["beat"]
        extract_plan["p0_01_computer_env"].append(((b["start_ms"] + b["end_ms"]) / 2000.0, "v5_2_mp4_p0_pitfall_fix.png", f"mid {b['id']} ({b['subtitle'][:20]})"))

    for item, fname in [
        (p2_cmp, "v5_2_mp4_p2_compare_right.png"),
        (p2_found, "v5_2_mp4_p2_found23.png"),
        (p2_mid_code, "v5_2_mp4_p2_code_mid.png"),
        (p2_fix, "v5_2_mp4_p2_pitfall_fix.png"),
    ]:
        if item:
            b = item["beat"]
            extract_plan["p2_04_binary_search"].append(((b["start_ms"] + b["end_ms"]) / 2000.0, fname, f"mid {b['id']} ({b['subtitle'][:20]})"))

    for code in ["p0_01_computer_env", "p2_04_binary_search"]:
        mp4 = SAMPLES / f"{code}_v5_2.mp4"
        expected_ms = int(vibe["lessons"][code]["total_duration_ms"])
        check(mp4.is_file() and mp4.stat().st_size > 2_000_000, f"{mp4.name} exists ({mp4.stat().st_size if mp4.is_file() else 0} B)")
        if not mp4.is_file():
            continue

        vd = subprocess.run([ffmpeg, "-i", str(mp4), "-af", "volumedetect", "-f", "null", "NUL"], capture_output=True, text=True)
        err = vd.stderr
        has_h264 = bool(re.search(r"Video:\s*h264.*yuv420p.*1920x1080", err))
        has_30fps = bool(re.search(r"30\s*fps", err))
        has_aac = bool(re.search(r"Audio:\s*aac.*48000\s*Hz.*stereo", err))
        m_dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
        dur_s = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3)) if m_dur else 0.0
        diff_ms = abs(dur_s * 1000.0 - expected_ms)
        m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
        m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
        mean_db = float(m_mean.group(1)) if m_mean else -99.0
        max_db = float(m_max.group(1)) if m_max else -99.0

        check(has_h264 and has_30fps, f"{mp4.name} 1920x1080 30fps H.264 yuv420p")
        check(has_aac, f"{mp4.name} AAC 48kHz stereo audio")
        check(diff_ms <= 150.0, f"{mp4.name} duration aligned (mp4={dur_s:.2f}s vs beats={expected_ms/1000:.2f}s, diff={diff_ms:.0f}ms)")
        check(mean_db > -35.0 and -10.0 < max_db < -0.5, f"{mp4.name} balanced non-clipping audio (mean={mean_db} dB, max={max_db} dB)")

        # Extract mixed MP4 audio for direct ear check
        mix_mp3 = BRAIN / f"v5_2_mp4_audio_{code}.mp3"
        subprocess.run([ffmpeg, "-y", "-i", str(mp4), "-vn", "-c:a", "libmp3lame", "-b:a", "128k", str(mix_mp3)], capture_output=True, text=True)
        check(mix_mp3.is_file() and mix_mp3.stat().st_size > 100_000, f"Extracted mixed MP4 audio: {mix_mp3.name}")

        for ts, fname, desc in extract_plan[code]:
            out_png = BRAIN / fname
            res = subprocess.run([ffmpeg, "-y", "-ss", f"{ts:.3f}", "-i", str(mp4), "-frames:v", "1", str(out_png)], capture_output=True, text=True)
            ok = res.returncode == 0 and out_png.is_file() and out_png.stat().st_size > 15_000
            check(ok, f"Decoded {mp4.name} @{ts:.2f}s ({desc}) -> {fname} ({out_png.stat().st_size if out_png.is_file() else 0} B)")


class QuietSpaHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path).path
        fs_path = pathlib.Path(self.directory) / parsed.lstrip("/")
        if parsed != "/" and not fs_path.is_file():
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, format: str, *args) -> None:
        pass


def audit_live_playwright() -> None:
    print("\n[3] Live Playwright 1440x900 E2E Functional & UI Cleanliness Audit (/v5-samples)")
    from playwright.sync_api import sync_playwright

    handler = functools.partial(QuietSpaHandler, directory=str(DIST))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    console_errors: list[str] = []
    page_errors: list[str] = []
    bad_http: list[str] = []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=CHROME_EXE, headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("response", lambda r: bad_http.append(f"{r.status} {r.url}") if r.status >= 400 else None)

            page.goto(f"{base}/v5-samples", wait_until="networkidle")
            page.wait_for_timeout(500)

            # Verify non-blank Vibe landing at t=0ms + Step Ribbon
            h1_op = page.evaluate("() => { const h = document.querySelector('h1'); return h ? parseFloat(getComputedStyle(h).opacity) : -1; }")
            check(h1_op >= 0.9, f"Default Phase 0 Vibe landing at t=0ms renders crisp visible h1 (opacity={h1_op})")
            v0_text = page.locator("body").inner_text()
            check(all(s in v0_text for s in ("① 是什么", "② 怎么写", "③ 看例子", "④ 避坑")), "Phase 0 Vibe top Step Ribbon shows all 4 Grammar steps")
            page.screenshot(path=str(BRAIN / "v5_2_audit_ui_p0_vibe.png"), full_page=False)

            audio_src_0 = page.eval_on_selector("audio", "el => el.getAttribute('src')")
            check(bool(audio_src_0 and "p0_01_computer_env.mp3" in audio_src_0), f"Phase 0 Vibe audio loaded ({audio_src_0})")

            mode_btn = page.locator("button", has_text=re.compile("旁白|纯音效"))
            check(mode_btn.count() >= 1, "Vibe player has narration/geek-mode toggle")
            if mode_btn.count() >= 1:
                b_lbl = mode_btn.first.inner_text()
                mode_btn.first.click()
                page.wait_for_timeout(180)
                a_lbl = mode_btn.first.inner_text()
                check(b_lbl != a_lbl, f"Narration/SFX toggle works ({b_lbl!r} -> {a_lbl!r})")
                mode_btn.first.click()
                page.wait_for_timeout(120)

            # Switch to Phase 0 Grammar PPT (clean_light)
            ppt_tab = page.get_by_role("button", name=re.compile("富版式 PPT|PPT")).first
            vibe_tab = page.get_by_role("button", name=re.compile("Vibe 视频课|Vibe")).first
            ppt_tab.click()
            page.wait_for_timeout(450)

            p0_ppt_text = page.locator("body").inner_text()
            slop = [w for w in BANNED_SLOP if w in p0_ppt_text.lower()]
            badges = [b for b in FAKE_ENGLISH_BADGES if b in p0_ppt_text]
            check(len(slop) == 0 and len(badges) == 0, f"Live Phase 0 PPT DOM has 0 AI clichés & 0 fake badges")
            check(all(s in p0_ppt_text for s in ("① 是什么", "② 怎么写", "③ 看例子", "④ 避坑")), "Phase 0 PPT Cover displays 4-step Grammar roadmap")
            check(bool(re.search(r"0?1\s*/\s*0?8", p0_ppt_text)), "Phase 0 PPT starts at 01 / 08")
            page.screenshot(path=str(BRAIN / "v5_2_audit_ui_p0_ppt_cover.png"), full_page=False)

            for idx in range(7):
                page.keyboard.press("ArrowRight")
                page.wait_for_timeout(140)
                if idx == 3:
                    page.screenshot(path=str(BRAIN / "v5_2_audit_ui_p0_ppt_code.png"), full_page=False)

            check(bool(re.search(r"0?8\s*/\s*0?8", page.locator("body").inner_text())), "Phase 0 ArrowRight reaches 08 / 08")

            # Switch to Phase 2 Algorithm Track (clean_dark)
            p2_btn = page.locator("button", has_text=re.compile("二分查找|Phase 2")).first
            p2_btn.click()
            page.wait_for_timeout(450)

            p2_s1 = page.locator("body").inner_text()
            check(all(s in p2_s1 for s in ("① 模板题·为什么", "② 核心思想·是什么", "③ 推导与代码·怎么做", "④ 避坑与总结")), "Phase 2 Algorithm PPT shows 4-step editorial roadmap")

            # Slide 2: Template Problem Card + Brute Force TLE vs O(log N)
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(250)
            p2_s2 = page.locator("body").inner_text()
            check("10^5" in p2_s2 or "10⁵" in p2_s2, "Phase 2 Slide 2 renders template problem_card constraints")
            check("TLE" in p2_s2 or "超时" in p2_s2, "Phase 2 Slide 2 shows brute-force TLE comparison")
            page.screenshot(path=str(BRAIN / "v5_2_audit_ui_p2_ppt_problem.png"), full_page=False)

            # Slide 4: Step Dryrun
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(160)
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(200)
            next_btn = page.locator("button", has_text=re.compile("下一步"))
            if next_btn.count() > 0:
                next_btn.first.click()
                page.wait_for_timeout(220)
            page.screenshot(path=str(BRAIN / "v5_2_audit_ui_p2_ppt_dryrun.png"), full_page=False)

            # Switch to Phase 2 Vibe player
            vibe_tab.click()
            page.wait_for_timeout(450)
            h1_op2 = page.evaluate("() => { const h = document.querySelector('h1'); return h ? parseFloat(getComputedStyle(h).opacity) : -1; }")
            check(h1_op2 >= 0.9, f"Phase 2 Vibe landing at t=0ms renders crisp visible h1 (opacity={h1_op2})")
            v2_text = page.locator("body").inner_text()
            check(all(s in v2_text for s in ("① 模板题·为什么", "② 核心思想·是什么", "③ 推导与代码·怎么做", "④ 避坑与总结")), "Phase 2 Vibe top Step Ribbon shows all 4 Algorithm steps")
            page.screenshot(path=str(BRAIN / "v5_2_audit_ui_p2_vibe.png"), full_page=False)

            # 1920x1080 export mode zero-overflow verification across ALL 8 slides of both lessons!
            exp_ctx = browser.new_context(viewport={"width": 1920, "height": 1080})
            ep = exp_ctx.new_page()
            ep.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            ep.on("pageerror", lambda e: page_errors.append(str(e)))
            ep.on("response", lambda r: bad_http.append(f"{r.status} {r.url}") if r.status >= 400 else None)

            for lesson in ("p0_01_computer_env", "p2_04_binary_search"):
                overflow_slides = []
                for sidx in range(8):
                    ep.goto(f"{base}/v5-samples?export=1&mode=ppt&lesson={lesson}&slide={sidx}", wait_until="networkidle")
                    ep.wait_for_timeout(120)
                    ov = ep.evaluate("() => ({ sw: document.documentElement.scrollWidth, cw: window.innerWidth, sh: document.documentElement.scrollHeight, ch: window.innerHeight })")
                    if ov["sw"] > ov["cw"] + 2 or ov["sh"] > ov["ch"] + 2:
                        overflow_slides.append((sidx, ov))
                check(len(overflow_slides) == 0, f"Export PPT {lesson} ALL 8 slides 0 viewport overflow at 1920x1080 (bad={overflow_slides})")

            browser.close()
    finally:
        httpd.shutdown()

    check(len(console_errors) == 0, f"0 console errors (got {console_errors})")
    check(len(page_errors) == 0, f"0 uncaught page errors (got {page_errors})")
    check(len(bad_http) == 0, f"0 failed HTTP responses (got {bad_http})")


def audit_secret_hygiene() -> None:
    print("\n[4] Secret Hygiene Scan")
    hits = []
    scan_dirs = [
        ROOT / ".agents" / "skills" / "oi-slide-designer",
        ROOT / "packages" / "shared-specs" / "v5",
        ROOT / "scripts",
        ROOT / "apps" / "web" / "src",
    ]
    exts = {".md", ".py", ".mjs", ".js", ".ts", ".tsx", ".json", ".css"}
    for d in scan_dirs:
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if p.is_file() and p.suffix.lower() in exts and p.stat().st_size < 5_000_000:
                txt = p.read_text(encoding="utf-8", errors="ignore")
                for sec in SECRETS:
                    if sec in txt:
                        hits.append((str(p.relative_to(ROOT)), sec))
    check(len(hits) == 0, f"0 hardcoded secrets/passwords/PATs across V5.2 files (hits={hits})")


def main() -> int:
    audit_dist_and_previews()
    audit_mp4_and_extract_sync_frames()
    audit_live_playwright()
    audit_secret_hygiene()
    print(f"\n=== V5.2 PHASE 2 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
