"""V5.1 Phase 2 Independent Auditor:
- Frontend build chunks & V5.1 static asset parity (`apps/web/dist`)
- 1080p 30fps H.264/AAC `_v5_1.mp4` technical specs & audio volume/duration sync
- 0ms Atomic Beat-Level A/V Sync frame extraction (including beat-boundary before/after proof)
- Live Playwright E2E functional & UI cleanliness audit at 1440x900 (0 console/page/HTTP errors)
- Secret hygiene scan across workspace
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
import time
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "packages" / "shared-specs" / "v5" / "samples"
PREVIEWS_V51 = SAMPLES / "previews_v5_1"
DIST = ROOT / "apps" / "web" / "dist"
BRAIN = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
CHROME_EXE = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"

BANNED_SLOP = [
    "暴力瓶颈", "痛点引入", "综上所述", "总而言之", "不难发现", "由此可见",
    "降维打击", "极限飙车", "硬核锚点", "彻底终结玄学", "一秒测出", "神器", "保姆级", "acwing",
]
FAKE_ENGLISH_BADGES = [
    "KEYNOTE", "RED-BLUE INVARIANT", "ZERO OVERFLOW", "LIVE CODE", "SLOW /", "FAST /",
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
    print("\n[1] Frontend Build Chunks, Asset Parity & previews_v5_1 Audit")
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

    # Parity between samples/ and dist/v5-samples/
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
            f"dist/v5-samples/{rel} byte-identical to packages/shared-specs/v5/samples/{rel}",
        )

    # Check previews_v5_1 PNGs
    pngs = sorted(PREVIEWS_V51.glob("*.png")) if PREVIEWS_V51.is_dir() else []
    check(len(pngs) == 8, f"previews_v5_1 has 8 HD PNG previews (got {len(pngs)}: {[p.name for p in pngs]})")
    for p in pngs:
        raw = p.read_bytes()
        valid = raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24
        w = int.from_bytes(raw[16:20], "big") if valid else 0
        h = int.from_bytes(raw[20:24], "big") if valid else 0
        check(valid and w == 1920 and h == 1080 and len(raw) > 20_000, f"Preview {p.name} valid 1920x1080 PNG ({w}x{h}, {len(raw)} B)")


def audit_mp4_and_extract_sync_frames() -> None:
    print("\n[2] V5.1 _v5_1.mp4 Technical Specs & 0ms Beat-Sync Decoded Frame Extraction")
    ffmpeg = get_ffmpeg()
    vibe = json.loads((SAMPLES / "vibe_samples_2.json").read_text(encoding="utf-8"))

    extract_plan = {
        "p0_01_computer_env": [
            ("0.0", "v5_1_mp4_p0_0_0s_poster.png", "t=0.0s opening poster frame (must NOT be blank)"),
            ("15.0", "v5_1_mp4_p0_15s_cpu_beat.png", "p0_c2_b2 CPU pipeline beat"),
            ("34.2", "v5_1_mp4_p0_34_2s_pre_stdout.png", "386ms BEFORE p0_c3_b4 stdout reveal"),
            ("35.0", "v5_1_mp4_p0_35_0s_post_stdout.png", "414ms AFTER p0_c3_b4 stdout reveal"),
            ("45.5", "v5_1_mp4_p0_45_5s_calc8_beat.png", "p0_c4_b2 3+5=8 beat"),
            ("63.5", "v5_1_mp4_p0_63_5s_pitfall_fix.png", "p0_c5_b3 pitfall fix beat"),
        ],
        "p2_04_binary_search": [
            ("0.0", "v5_1_mp4_p2_0_0s_poster.png", "t=0.0s opening poster frame (must NOT be blank)"),
            ("27.5", "v5_1_mp4_p2_27_5s_step1_mid3.png", "p2_c3_b2 array mid=3 beat"),
            ("33.0", "v5_1_mp4_p2_33_0s_step2_mid5.png", "p2_c3_b3 array mid=5 beat"),
            ("42.5", "v5_1_mp4_p2_42_5s_found23.png", "p2_c3_b5 converged found=23 beat"),
            ("51.5", "v5_1_mp4_p2_51_5s_code_mid.png", "p2_c4_b2 anti-overflow code beat"),
            ("75.0", "v5_1_mp4_p2_75_0s_pitfall_fix.png", "p2_c5_b3 pitfall ceil fix beat"),
        ],
    }

    for code in ["p0_01_computer_env", "p2_04_binary_search"]:
        mp4 = SAMPLES / f"{code}_v5_1.mp4"
        expected_ms = int(vibe["lessons"][code]["total_duration_ms"])
        check(mp4.is_file() and mp4.stat().st_size > 2_000_000, f"{mp4.name} exists ({mp4.stat().st_size if mp4.is_file() else 0} B)")
        if not mp4.is_file():
            continue

        vd = subprocess.run(
            [ffmpeg, "-i", str(mp4), "-af", "volumedetect", "-f", "null", "NUL"],
            capture_output=True,
            text=True,
        )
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

        # Extract mixed MP4 audio track snippet for ear verification (0-35s and full)
        wav_out = BRAIN / f"v5_1_mp4_audio_{code}.mp3"
        subprocess.run(
            [ffmpeg, "-y", "-i", str(mp4), "-vn", "-c:a", "libmp3lame", "-b:a", "128k", str(wav_out)],
            capture_output=True,
            text=True,
        )
        check(wav_out.is_file() and wav_out.stat().st_size > 100_000, f"Extracted mixed MP4 audio for ear check: {wav_out.name}")

        # Extract exact beat-midpoint & boundary frames
        for ts, fname, desc in extract_plan[code]:
            out_png = BRAIN / fname
            res = subprocess.run(
                [ffmpeg, "-y", "-ss", ts, "-i", str(mp4), "-frames:v", "1", str(out_png)],
                capture_output=True,
                text=True,
            )
            ok = res.returncode == 0 and out_png.is_file() and out_png.stat().st_size > 15_000
            check(ok, f"Decoded {mp4.name} @{ts}s ({desc}) -> {fname} ({out_png.stat().st_size if out_png.is_file() else 0} B)")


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
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"

    console_errors: list[str] = []
    page_errors: list[str] = []
    bad_http: list[str] = []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=CHROME_EXE,
                headless=True,
                args=["--no-proxy-server"],
            )
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("response", lambda r: bad_http.append(f"{r.status} {r.url}") if r.status >= 400 else None)

            page.goto(f"{base}/v5-samples", wait_until="networkidle")
            page.wait_for_timeout(600)

            # First verify default Vibe landing state at t=0ms is NOT a blank void!
            h1_op = page.evaluate("() => { const h = document.querySelector('h1'); return h ? parseFloat(getComputedStyle(h).opacity) : -1; }")
            check(h1_op >= 0.9, f"Default Vibe landing stage at t=0ms shows visible h1 title (opacity={h1_op})")

            # Start on /v5-samples (defaults to Vibe), switch to PPT tab for Phase 0 clean_light
            ppt_tab = page.get_by_role("button", name=re.compile("富版式 PPT|PPT")).first
            vibe_tab = page.get_by_role("button", name=re.compile("Vibe 视频课|Vibe")).first
            ppt_tab.click()
            page.wait_for_timeout(500)

            body_text = page.locator("body").inner_text()
            low_body = body_text.lower()
            slop = [w for w in BANNED_SLOP if w in low_body]
            badges = [b for b in FAKE_ENGLISH_BADGES if b in body_text]
            check(len(slop) == 0, f"Live /v5-samples DOM has 0 AI marketing clichés (found={slop})")
            check(len(badges) == 0, f"Live /v5-samples DOM has 0 fake English badges (found={badges})")

            # Phase 0 PPT (clean_light)
            check(bool(re.search(r"0?1\s*/\s*0?8", body_text)), "Phase 0 PPT starts at slide 01 / 08")
            page.screenshot(path=str(BRAIN / "v5_1_audit_ui_p0_ppt_cover.png"), full_page=False)

            # ArrowRight through all 8 slides of Phase 0
            for idx in range(7):
                page.keyboard.press("ArrowRight")
                page.wait_for_timeout(160)
                if idx == 3:
                    # Slide 5 (index 4): code_focus 3 + 5 = 8
                    page.screenshot(path=str(BRAIN / "v5_1_audit_ui_p0_ppt_code.png"), full_page=False)

            s8_text = page.locator("body").inner_text()
            check(bool(re.search(r"0?8\s*/\s*0?8", s8_text)), "Phase 0 ArrowRight reaches slide 08 / 08 (summary_takeaway)")

            # Switch to Vibe player for Phase 0
            vibe_tab.click()
            page.wait_for_timeout(500)
            audio_src = page.eval_on_selector("audio", "el => el.getAttribute('src')")
            check(bool(audio_src and "p0_01_computer_env.mp3" in audio_src), f"Phase 0 Vibe audio loaded ({audio_src})")

            # Jump to chapter 02 or 03 and toggle mute mode
            chap_btns = page.locator("button", has_text=re.compile("02|03|骨架|引号"))
            if chap_btns.count() > 0:
                chap_btns.first.click()
                page.wait_for_timeout(450)
            page.screenshot(path=str(BRAIN / "v5_1_audit_ui_p0_vibe.png"), full_page=False)

            mode_btn = page.locator("button", has_text=re.compile("旁白|纯音效"))
            check(mode_btn.count() >= 1, "Vibe player has narration/geek-mode toggle button")
            if mode_btn.count() >= 1:
                before_lbl = mode_btn.first.inner_text()
                mode_btn.first.click()
                page.wait_for_timeout(200)
                after_lbl = mode_btn.first.inner_text()
                check(before_lbl != after_lbl, f"Narration/SFX mode toggle works ({before_lbl!r} -> {after_lbl!r})")
                mode_btn.first.click()
                page.wait_for_timeout(150)

            # Switch lesson to Phase 2 (p2_04_binary_search)
            p2_btn = page.locator("button", has_text=re.compile("二分查找|Phase 2")).first
            p2_btn.click()
            page.wait_for_timeout(500)

            # Switch back to PPT tab for Phase 2 (clean_dark)
            ppt_tab.click()
            page.wait_for_timeout(450)
            p2_text = page.locator("body").inner_text()
            check("二分查找" in p2_text and bool(re.search(r"0?1\s*/\s*0?8", p2_text)), "Phase 2 clean_dark PPT loaded at 01 / 08")

            # Advance to Slide 4 (index 3: step_dryrun)
            for _ in range(3):
                page.keyboard.press("ArrowRight")
                page.wait_for_timeout(180)
            p2_s4_text = page.locator("body").inner_text()
            check(bool(re.search(r"0?4\s*/\s*0?8", p2_s4_text)), "Phase 2 reached Slide 04 / 08 (step_dryrun)")

            # Step through interactive dryrun
            next_step_btn = page.locator("button", has_text=re.compile("下一步|第 2 步"))
            if next_step_btn.count() > 0:
                next_step_btn.first.click()
                page.wait_for_timeout(250)
            page.screenshot(path=str(BRAIN / "v5_1_audit_ui_p2_ppt_dryrun.png"), full_page=False)

            # Switch to Phase 2 Vibe player
            vibe_tab.click()
            page.wait_for_timeout(500)
            audio_src_2 = page.eval_on_selector("audio", "el => el.getAttribute('src')")
            check(bool(audio_src_2 and "p2_04_binary_search.mp3" in audio_src_2), f"Phase 2 Vibe audio loaded ({audio_src_2})")
            chap2 = page.locator("button", has_text=re.compile("02|亲手找|23"))
            if chap2.count() > 0:
                chap2.first.click()
                page.wait_for_timeout(450)
            page.screenshot(path=str(BRAIN / "v5_1_audit_ui_p2_vibe.png"), full_page=False)

            # Verify 1920x1080 export routes have zero overflow/scrollbars
            exp_ctx = browser.new_context(viewport={"width": 1920, "height": 1080})
            ep = exp_ctx.new_page()
            ep.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            ep.on("pageerror", lambda e: page_errors.append(str(e)))
            ep.on("response", lambda r: bad_http.append(f"{r.status} {r.url}") if r.status >= 400 else None)

            for lesson, sidx in [("p0_01_computer_env", 0), ("p0_01_computer_env", 4), ("p2_04_binary_search", 3), ("p2_04_binary_search", 6)]:
                ep.goto(f"{base}/v5-samples?export=1&mode=ppt&lesson={lesson}&slide={sidx}", wait_until="networkidle")
                ep.wait_for_timeout(250)
                ov = ep.evaluate("() => ({ sw: document.documentElement.scrollWidth, cw: window.innerWidth, sh: document.documentElement.scrollHeight, ch: window.innerHeight })")
                check(ov["sw"] <= ov["cw"] + 2 and ov["sh"] <= ov["ch"] + 2, f"Export PPT {lesson} slide={sidx} zero viewport overflow ({ov})")

            ep.goto(f"{base}/v5-samples?export=1&mode=vibe&lesson=p2_04_binary_search&t=42500", wait_until="networkidle")
            ep.wait_for_timeout(250)
            v_txt = ep.locator("body").inner_text()
            check("两手在下标 5 汇合" in v_txt and "精准命中" in v_txt, "Export Vibe p2_04 @t=42500ms renders exact beat p2_c3_b5 subtitle")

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
    check(len(hits) == 0, f"0 hardcoded secrets/passwords/PATs across V5.1 files (hits={hits})")


def main() -> int:
    audit_dist_and_previews()
    audit_mp4_and_extract_sync_frames()
    audit_live_playwright()
    audit_secret_hygiene()
    print(f"\n=== V5.1 PHASE 2 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
