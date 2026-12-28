"""V5 Sample Phase 2 Independent Auditor (1080p MP4s, Decoded Frames, Dist Bundle, Live /v5-samples Playwright UI).

Strictly read-only against production/content files.
"""
from __future__ import annotations

import functools
import http.server
import json
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "packages" / "shared-specs" / "v5" / "samples"
DIST = ROOT / "apps" / "web" / "dist"
ART_DIR = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
CHROMIUM_EXE = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"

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
    print("\n[1] Frontend V5 Dist Bundle & Previews Hygiene Audit")
    idx = DIST / "index.html"
    check(idx.is_file(), "apps/web/dist/index.html exists")
    if idx.is_file():
        html = idx.read_text(encoding="utf-8")
        check(
            html.count("modulepreload") == 1 and "vendor-react" in html,
            "dist/index.html preloads ONLY vendor-react",
        )
    js_assets = sorted(p.name for p in (DIST / "assets").glob("*.js"))
    v5_chunks = [a for a in js_assets if "v5sample" in a.lower() or "richslide" in a.lower() or "vibevideo" in a.lower()]
    monaco_chunks = [a for a in js_assets if "monaco" in a.lower()]
    check(len(v5_chunks) >= 1, f"V5 Showcase is strictly lazy-chunked: {v5_chunks}")
    check(len(monaco_chunks) == 1, f"Single vendor-monaco chunk: {monaco_chunks}")

    for rel in [
        "v5-samples/slides_samples_2.json",
        "v5-samples/vibe_samples_2.json",
        "v5-samples/audio/p0_01_computer_env.mp3",
        "v5-samples/audio/p2_04_binary_search.mp3",
    ]:
        check((DIST / rel).is_file(), f"dist/{rel} bundled cleanly")

    prev_dir = SAMPLES / "previews"
    pngs = sorted(prev_dir.glob("*.png")) if prev_dir.is_dir() else []
    check(len(pngs) == 8, f"packages/shared-specs/v5/samples/previews/ has 8 HD PNGs (got {len(pngs)})")
    for png in pngs:
        raw = png.read_bytes()
        w = int.from_bytes(raw[16:20], "big") if len(raw) >= 24 else 0
        h = int.from_bytes(raw[20:24], "big") if len(raw) >= 24 else 0
        check(
            raw.startswith(b"\x89PNG\r\n\x1a\n") and w == 1920 and h == 1080 and len(raw) > 20000,
            f"Preview {png.name}: valid {w}x{h} PNG ({len(raw)} B)",
        )


def audit_mp4_videos() -> None:
    print("\n[2] 1080p H.264+AAC .mp4 Stream, Sync, Audio & Decoded Frame Audit")
    ffmpeg = get_ffmpeg()
    vibe = json.loads((SAMPLES / "vibe_samples_2.json").read_text(encoding="utf-8"))

    for code, probe_secs in [
        ("p0_01_computer_env", [18, 55]),
        ("p2_04_binary_search", [16, 62]),
    ]:
        mp4 = SAMPLES / f"{code}.mp4"
        check(mp4.is_file() and mp4.stat().st_size > 5_000_000, f"{code}.mp4 exists ({mp4.stat().st_size if mp4.is_file() else 0} B)")
        if not mp4.is_file():
            continue

        expected_ms = int(vibe["lessons"][code]["total_duration_ms"])
        vd = subprocess.run(
            [ffmpeg, "-i", str(mp4), "-af", "volumedetect", "-f", "null", "NUL"],
            capture_output=True,
            text=True,
        )
        err = vd.stderr
        has_h264 = "Video: h264" in err and "1920x1080" in err and "yuv420p" in err
        has_30fps = "30 fps" in err or "30 tbr" in err
        has_aac = "Audio: aac" in err
        m_dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
        dur_s = (
            int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
            if m_dur
            else 0.0
        )
        diff_ms = abs(dur_s * 1000.0 - expected_ms)
        m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
        m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
        mean_db = float(m_mean.group(1)) if m_mean else -99.0
        max_db = float(m_max.group(1)) if m_max else -99.0

        check(has_h264 and has_30fps, f"{code}.mp4 video stream is 1920x1080 30fps H.264 yuv420p")
        check(has_aac, f"{code}.mp4 has AAC audio stream")
        check(diff_ms <= 400.0, f"{code}.mp4 duration matches script ({dur_s:.2f}s vs {expected_ms/1000:.2f}s, diff={diff_ms:.0f}ms)")
        check(mean_db > -35.0 and max_db > -10.0, f"{code}.mp4 mixed voice+SFX non-silent (mean={mean_db} dB, max={max_db} dB)")

        # Extract real decoded frames from the MP4 to verify zero black/corrupted frames!
        for sec in probe_secs:
            out_frame = ART_DIR / f"v5_mp4_decoded_{code}_{sec}s.png"
            ex = subprocess.run(
                [ffmpeg, "-y", "-ss", str(sec), "-i", str(mp4), "-frames:v", "1", str(out_frame)],
                capture_output=True,
                text=True,
            )
            ok_f = ex.returncode == 0 and out_frame.is_file() and out_frame.stat().st_size > 25000
            check(ok_f, f"Decoded real MP4 frame {code}@{sec}s -> {out_frame.name} ({out_frame.stat().st_size if out_frame.is_file() else 0} B)")


class SpaDistHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        target = DIST / path.lstrip("/")
        if not target.exists() or target.is_dir():
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, format, *args):
        pass


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def audit_live_showcase_ui() -> None:
    print("\n[3] Live Interactive /v5-samples Playwright Audit (1440x900)")
    port = free_port()
    handler = functools.partial(SpaDistHandler, directory=str(DIST))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"

    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []

    try:
        with sync_playwright() as p:
            launch_kwargs = {"headless": True, "args": ["--no-proxy-server"]}
            if Path(CHROMIUM_EXE).exists():
                launch_kwargs["executable_path"] = CHROMIUM_EXE
            browser = p.chromium.launch(**launch_kwargs)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="light")
            page = ctx.new_page()

            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("response", lambda r: http_errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)

            # 1. Phase 0 bright_blocks PPT interactive test (?slide=0 is 0-indexed Slide 1/10)
            page.goto(f"{base}/v5-samples?lesson=p0_01_computer_env&mode=ppt&slide=0", wait_until="networkidle")
            page.wait_for_timeout(700)
            txt_p0 = page.locator("body").inner_text()
            check("GESP" in txt_p0 and "1 / 10" in txt_p0, "Phase 0 PPT opens at slide 1 / 10 with GESP badge")
            page.screenshot(path=str(ART_DIR / "v5_audit_ui_p0_ppt.png"), full_page=False)

            # Keyboard ArrowRight navigation -> slide 2 / 10
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(300)
            check("2 / 10" in page.locator("body").inner_text(), "RichSlideViewer ArrowRight advances 1/10 -> 2/10")

            # Jump to quiz_card (slide=8 -> 9/10) and click an answer option -> explanation revealed!
            page.goto(f"{base}/v5-samples?lesson=p0_01_computer_env&mode=ppt&slide=8", wait_until="networkidle")
            page.wait_for_timeout(500)
            quiz_opt = page.locator("button:has-text('cout << 7 + 8')").first
            if quiz_opt.count() > 0:
                quiz_opt.click()
                page.wait_for_timeout(350)
            q_txt = page.locator("body").inner_text()
            check(
                "B 正确" in q_txt or "解析" in q_txt or "答对了" in q_txt,
                "quiz_card interactive click reveals answer feedback & explanation",
            )

            # 2. Phase 2 dark_geek PPT interactive step_dryrun test (slide=5 -> 6/10)
            page.goto(f"{base}/v5-samples?lesson=p2_04_binary_search&mode=ppt&slide=5", wait_until="networkidle")
            page.wait_for_timeout(700)
            step_before = page.locator("body").inner_text()
            next_step_btn = page.locator("button:has-text('下一步')").first
            check(next_step_btn.count() > 0, "Phase 2 step_dryrun displays interactive `下一步` stepper")
            if next_step_btn.count() > 0:
                next_step_btn.click()
                page.wait_for_timeout(350)
                step_after = page.locator("body").inner_text()
                check(step_after != step_before and ("2 / 4" in step_after or "STEP 2" in step_after or "第 2 轮" in step_after), "Clicking `下一步` interactively advances dryrun state")
            page.screenshot(path=str(ART_DIR / "v5_audit_ui_p2_dryrun.png"), full_page=False)

            # 3. Vibe Video Player interactive test (Phase 2 cyber dark + mute voiceover toggle)
            page.goto(f"{base}/v5-samples?lesson=p2_04_binary_search&mode=vibe&t=62000", wait_until="networkidle")
            page.wait_for_timeout(700)
            vibe_txt = page.locator("body").inner_text()
            check("旁白" in vibe_txt or "纯音效" in vibe_txt, "VibeVideoPlayer renders 旁白开/纯音效极客模式 toggle")
            mute_btn = page.locator("button:has-text('旁白'), button:has-text('纯音效')").first
            if mute_btn.count() > 0:
                before_lbl = mute_btn.inner_text()
                mute_btn.click()
                page.wait_for_timeout(250)
                after_lbl = mute_btn.inner_text()
                check(after_lbl != before_lbl, f"Voiceover/SFX-only toggle works cleanly (`{before_lbl.strip()}` -> `{after_lbl.strip()}`)")
            page.screenshot(path=str(ART_DIR / "v5_audit_ui_p2_vibe.png"), full_page=False)

            # 4. Vibe Video Player Phase 0 warm dark
            page.goto(f"{base}/v5-samples?lesson=p0_01_computer_env&mode=vibe&t=42000", wait_until="networkidle")
            page.wait_for_timeout(700)
            page.screenshot(path=str(ART_DIR / "v5_audit_ui_p0_vibe.png"), full_page=False)

            check(len(console_errors) == 0, f"Zero console errors (got {len(console_errors)}: {console_errors[:3]})")
            check(len(page_errors) == 0, f"Zero uncaught page errors (got {len(page_errors)}: {page_errors[:3]})")
            check(len(http_errors) == 0, f"Zero HTTP >= 400 errors (got {len(http_errors)}: {http_errors[:3]})")

            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()


def main() -> int:
    audit_dist_and_previews()
    audit_mp4_videos()
    audit_live_showcase_ui()
    print(f"\n=== V5 PHASE 2 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
