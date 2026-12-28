"""V5.3 Option A Phase 2 Audit:
1. Build hygiene (`apps/web/dist` cleanliness, preload check, tsc --noEmit, secret hygiene)
2. Real MP4 codec/duration/audio audit + 0ms beat-sync frame extraction + mixed audio extraction
3. Live Playwright E2E check of `/v5-samples?pack=v5_3` + V5.2 regression check (0 console/HTTP errors)
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import imageio_ffmpeg
from PIL import Image, ImageChops, ImageStat
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(r"d:\project\智能学习系统")
WEB_DIR = ROOT / "apps" / "web"
DIST_DIR = WEB_DIR / "dist"
V5_3_DIR = ROOT / "packages" / "shared-specs" / "v5" / "samples_v5_3"
JSON_PATH = V5_3_DIR / "vibe_samples_v5_3.json"
PREVIEWS_DIR = V5_3_DIR / "previews_v5_3"
OUT_DIR = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def ffmpeg_probe_and_volume(mp4: pathlib.Path) -> dict:
    p = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", str(mp4), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    txt = p.stderr
    dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
    dur_s = int(dur_m.group(1)) * 3600 + int(dur_m.group(2)) * 60 + float(dur_m.group(3)) if dur_m else 0.0
    vid_m = re.search(r"Video:\s*([^,\n]+),\s*([^,\n]+(?:\([^)]*\))?),\s*(\d+x\d+).*?(\d+(?:\.\d+)?)\s*fps", txt)
    aud_m = re.search(r"Audio:\s*([^,\n]+),\s*(\d+)\s*Hz,\s*([^,\n]+)", txt)
    mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", txt)
    max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", txt)
    return {
        "duration_s": dur_s,
        "vcodec": vid_m.group(1).strip() if vid_m else "",
        "pix_fmt": vid_m.group(2).strip() if vid_m else "",
        "res": vid_m.group(3).strip() if vid_m else "",
        "fps": float(vid_m.group(4)) if vid_m else 0.0,
        "acodec": aud_m.group(1).strip() if aud_m else "",
        "sample_rate": int(aud_m.group(2)) if aud_m else 0,
        "channels": aud_m.group(3).strip() if aud_m else "",
        "mean_db": float(mean_m.group(1)) if mean_m else -99.0,
        "max_db": float(max_m.group(1)) if max_m else -99.0,
    }


def extract_frame(mp4: pathlib.Path, ts_sec: float, out_png: pathlib.Path) -> None:
    # Accurate seek: -ss before -i for fast seek then exact -ss, or for short <2min files exact -ss after -i is frame-exact
    cp = subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp4), "-ss", f"{ts_sec:.3f}", "-frames:v", "1", str(out_png)],
        capture_output=True,
        text=True,
    )
    check(cp.returncode == 0 and out_png.exists() and out_png.stat().st_size > 5000, f"Extracted {out_png.name} @ {ts_sec:.3f}s ({out_png.stat().st_size if out_png.exists() else 0} B)")


def extract_audio_clip(mp4: pathlib.Path, start_s: float, dur_s: float, out_mp3: pathlib.Path) -> None:
    cp = subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start_s:.2f}", "-t", f"{dur_s:.2f}", "-i", str(mp4), "-vn", "-c:a", "libmp3lame", "-b:a", "128k", str(out_mp3)],
        capture_output=True,
        text=True,
    )
    check(cp.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 10000, f"Extracted audio clip {out_mp3.name} ({start_s}s+{dur_s}s)")


def img_brightness_stats(png: pathlib.Path) -> tuple[float, float]:
    im = Image.open(png).convert("L")
    mean_luma = ImageStat.Stat(im).mean[0]
    hist = im.histogram()
    total = sum(hist)
    bright_pct = sum(hist[45:]) * 100.0 / max(1, total)
    return mean_luma, bright_pct


def img_diff_pct(png_a: pathlib.Path, png_b: pathlib.Path) -> float:
    a = Image.open(png_a).convert("RGB")
    b = Image.open(png_b).convert("RGB")
    diff = ImageChops.difference(a, b).convert("L")
    hist = diff.histogram()
    total = sum(hist)
    changed = sum(hist[15:]) * 100.0 / max(1, total)
    return changed


def wait_port(host: str, port: int, timeout_s: float = 20.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.25)
    return False


def main() -> int:
    doc = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    lessons = doc["lessons"]

    print("\n[1] Frontend Build, Dist Cleanliness & Security Hygiene")
    check(DIST_DIR.exists(), f"apps/web/dist exists")
    idx_html = (DIST_DIR / "index.html").read_text(encoding="utf-8")
    preloads = re.findall(r'rel="modulepreload"[^>]+href="([^"]+)"', idx_html)
    check(all("monaco" not in p and "echarts" not in p and "reactflow" not in p for p in preloads), f"index.html preloads clean (no eager heavy vendors): {preloads}")
    leaked_media = [str(p.relative_to(DIST_DIR)) for p in DIST_DIR.rglob("*") if p.is_file() and (p.suffix in (".mp3", ".mp4") or "v5-samples" in str(p))]
    check(len(leaked_media) == 0, f"apps/web/dist has ZERO leaked V5.3 sample media ({leaked_media})")
    dist_bytes = sum(p.stat().st_size for p in DIST_DIR.rglob("*") if p.is_file())
    check(dist_bytes < 10 * 1024 * 1024, f"apps/web/dist total size compact ({dist_bytes / 1024 / 1024:.2f} MB < 10 MB)")

    # TypeScript check
    npx_bin = shutil.which("npx") or "npx.cmd"
    tsc_cp = subprocess.run([npx_bin, "tsc", "--noEmit"], cwd=str(WEB_DIR), capture_output=True, text=True)
    check(tsc_cp.returncode == 0, f"apps/web `npx tsc --noEmit` exit=0 (stderr={tsc_cp.stderr[:120]!r})")

    # Generic secret hygiene check across modified web + v5_3 JSON files
    token_re = re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|BEGIN (RSA|OPENSSH) PRIVATE KEY|sk-[A-Za-z0-9]{32,})")
    secret_hits = []
    for f in [
        WEB_DIR / "src" / "types" / "v5.ts",
        WEB_DIR / "src" / "components" / "VibeVideoPlayer.tsx",
        WEB_DIR / "src" / "pages" / "V5SampleShowcasePage.tsx",
        WEB_DIR / "vite.config.ts",
        JSON_PATH,
    ]:
        if f.exists():
            txt = f.read_text(encoding="utf-8", errors="ignore")
            if token_re.search(txt):
                secret_hits.append(str(f))
    check(len(secret_hits) == 0, f"0 secret patterns in V5.3 source/spec files (hits={secret_hits})")

    # Previews check
    expected_previews = [
        "v5_3_p2_12_problem_brief.png",
        "v5_3_p2_12_dp_dryrun.png",
        "v5_3_p2_12_code_stdout.png",
        "v5_3_p3_07_problem_brief.png",
        "v5_3_p3_07_graph_dryrun.png",
        "v5_3_p3_07_code_stdout.png",
    ]
    for pname in expected_previews:
        pf = PREVIEWS_DIR / pname
        check(pf.exists() and pf.stat().st_size > 20000, f"Preview {pname} exists ({pf.stat().st_size if pf.exists() else 0} B)")
        if pf.exists():
            im = Image.open(pf)
            check(im.size == (1920, 1080), f"Preview {pname} is 1920x1080 (got {im.size})")

    print("\n[2] Decoded MP4 Codec, Audio Balance, Opening Frame & 0ms Beat-Sync Audit")
    mp4_specs = [
        ("p2_12_linear_dp", V5_3_DIR / "p2_12_linear_dp_v5_3.mp4"),
        ("p3_07_shortest_path", V5_3_DIR / "p3_07_shortest_path_v5_3.mp4"),
    ]
    for code, mp4 in mp4_specs:
        check(mp4.exists() and mp4.stat().st_size > 1_000_000, f"{mp4.name} exists ({mp4.stat().st_size if mp4.exists() else 0} B)")
        if not mp4.exists():
            continue
        meta = ffmpeg_probe_and_volume(mp4)
        exp_s = lessons[code]["total_duration_ms"] / 1000.0
        diff_ms = abs(meta["duration_s"] - exp_s) * 1000.0
        check("h264" in meta["vcodec"].lower(), f"{code} vcodec h264 ({meta['vcodec']})")
        check("yuv420p" in meta["pix_fmt"].lower(), f"{code} pix_fmt yuv420p ({meta['pix_fmt']})")
        check(meta["res"] == "1920x1080", f"{code} resolution 1920x1080 ({meta['res']})")
        check(abs(meta["fps"] - 30.0) < 0.1, f"{code} fps == 30 ({meta['fps']})")
        check("aac" in meta["acodec"].lower() and meta["sample_rate"] == 48000 and "stereo" in meta["channels"].lower(),
              f"{code} audio aac 48000Hz stereo ({meta['acodec']}, {meta['sample_rate']}Hz, {meta['channels']})")
        check(diff_ms < 150.0, f"{code} MP4 duration aligned with JSON within 150ms (mp4={meta['duration_s']:.3f}s vs json={exp_s:.3f}s, diff={diff_ms:.1f}ms)")
        check(-35.0 < meta["mean_db"] < -12.0 and -10.0 < meta["max_db"] < -0.2,
              f"{code} MP4 audio balanced & non-clipping (mean={meta['mean_db']} dB, max={meta['max_db']} dB)")

    # Extract key decoded frames + exact beat-boundary pairs
    p2_mp4 = V5_3_DIR / "p2_12_linear_dp_v5_3.mp4"
    p3_mp4 = V5_3_DIR / "p3_07_shortest_path_v5_3.mp4"

    # P2 frames: lis_s3_b4 starts at 46691ms
    p2_b4_s = lessons["p2_12_linear_dp"]["scenes"][2]["beats"][3]["start_ms"] / 1000.0
    p2_frames = [
        ("v5_3_mp4_p2_t0.png", 0.000),
        ("v5_3_mp4_p2_s1_sample.png", 10.000),
        ("v5_3_mp4_p2_s3_before_b4.png", p2_b4_s - 0.350),
        ("v5_3_mp4_p2_s3_after_b4.png", p2_b4_s + 0.350),
        ("v5_3_mp4_p2_s3_final.png", 55.000),
        ("v5_3_mp4_p2_s4_code.png", 76.500),
        ("v5_3_mp4_p2_s5_pitfall.png", 92.500),
    ]
    for fname, ts in p2_frames:
        extract_frame(p2_mp4, ts, OUT_DIR / fname)

    # P3 frames: dij_s3_b3 starts at 35618ms
    p3_b3_s = lessons["p3_07_shortest_path"]["scenes"][2]["beats"][2]["start_ms"] / 1000.0
    p3_frames = [
        ("v5_3_mp4_p3_t0.png", 0.000),
        ("v5_3_mp4_p3_s1_sample.png", 8.000),
        ("v5_3_mp4_p3_s3_before_b3.png", p3_b3_s - 0.350),
        ("v5_3_mp4_p3_s3_after_b3.png", p3_b3_s + 0.350),
        ("v5_3_mp4_p3_s3_final.png", 48.000),
        ("v5_3_mp4_p3_s4_code.png", 67.000),
        ("v5_3_mp4_p3_s5_pitfall.png", 80.500),
    ]
    for fname, ts in p3_frames:
        extract_frame(p3_mp4, ts, OUT_DIR / fname)

    # Opening poster non-blank checks (catch blank black t=0 regression!)
    for label, fn in [("p2_12 t=0.000s", "v5_3_mp4_p2_t0.png"), ("p3_07 t=0.000s", "v5_3_mp4_p3_t0.png")]:
        ml, bp = img_brightness_stats(OUT_DIR / fn)
        check(ml > 12.0 and bp > 4.0, f"{label} opening frame is NON-BLANK (mean_luma={ml:.1f}, bright_pct={bp:.1f}%)")

    # Beat boundary pixel diff proof
    d_p2 = img_diff_pct(OUT_DIR / "v5_3_mp4_p2_s3_before_b4.png", OUT_DIR / "v5_3_mp4_p2_s3_after_b4.png")
    d_p3 = img_diff_pct(OUT_DIR / "v5_3_mp4_p3_s3_before_b3.png", OUT_DIR / "v5_3_mp4_p3_s3_after_b3.png")
    check(d_p2 > 1.0, f"p2_12 dp_dryrun beat b3->b4 boundary @ {p2_b4_s:.3f}s triggers crisp visual step (diff={d_p2:.2f}%)")
    check(d_p3 > 1.0, f"p3_07 graph_dryrun beat b2->b3 boundary @ {p3_b3_s:.3f}s triggers crisp visual step (diff={d_p3:.2f}%)")

    # Extract mixed audio clips for direct ear verification
    extract_audio_clip(p2_mp4, 31.0, 26.0, OUT_DIR / "v5_3_mp4_audio_p2_12.mp3")
    extract_audio_clip(p3_mp4, 25.5, 25.0, OUT_DIR / "v5_3_mp4_audio_p3_07.mp3")

    print("\n[3] Live Vite Dev UI Verification (`/v5-samples?pack=v5_3` + V5.2 Backward Compat)")
    port = 5193
    npm_bin = shutil.which("npm") or "npm.cmd"
    vite_proc = subprocess.Popen(
        [npm_bin, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
        cwd=str(WEB_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        ready = wait_port("127.0.0.1", port, timeout_s=25.0)
        check(ready, f"Vite dev server listening on 127.0.0.1:{port}")
        if ready:
            # Verify /v5-samples-3/ dev middleware endpoints directly
            for rel in ["vibe_samples_v5_3.json", "audio/p2_12_linear_dp.mp3", "audio/p3_07_shortest_path.mp3"]:
                url = f"http://127.0.0.1:{port}/v5-samples-3/{rel}"
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    body = resp.read()
                    check(resp.status == 200 and len(body) > 1000, f"Dev middleware GET /v5-samples-3/{rel} -> 200 ({len(body)} B)")

            with sync_playwright() as p:
                chrome_exe = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"
                launch_kw = {"headless": True, "args": ["--no-proxy-server"]}
                if os.path.exists(chrome_exe):
                    launch_kw["executable_path"] = chrome_exe
                browser = p.chromium.launch(**launch_kw)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                console_errs: list[str] = []
                page_errs: list[str] = []
                bad_reqs: list[str] = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))
                page.on("response", lambda r: bad_reqs.append(f"{r.status} {r.url}") if r.status >= 400 else None)

                # Test V5.3 showcase landing
                page.goto(f"http://127.0.0.1:{port}/v5-samples?pack=v5_3", wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(1200)
                body_txt = page.inner_text("body")
                check("最长严格上升子序列" in body_txt and "堆优化 Dijkstra" in body_txt, "V5.3 showcase renders both editorial lessons")
                p2_ui = OUT_DIR / "v5_3_live_ui_p2_landing.png"
                page.screenshot(path=str(p2_ui), full_page=False)
                check(p2_ui.exists(), f"Captured {p2_ui.name}")

                # Switch to Dijkstra tab/card
                dij_btn = page.locator("button", has_text="Dijkstra").first
                check(dij_btn.count() > 0, "Dijkstra lesson switcher button found")
                if dij_btn.count() > 0:
                    dij_btn.click()
                    page.wait_for_timeout(900)
                    p3_ui = OUT_DIR / "v5_3_live_ui_p3_landing.png"
                    page.screenshot(path=str(p3_ui), full_page=False)
                    check(p3_ui.exists(), f"Captured {p3_ui.name}")

                # V5.2 default showcase regression check
                page.goto(f"http://127.0.0.1:{port}/v5-samples", wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(1000)
                v52_txt = page.inner_text("body")
                check(len(v52_txt.strip()) > 60, f"Default /v5-samples (V5.2) still loads cleanly ({len(v52_txt.strip())} chars)")

                check(len(console_errs) == 0, f"0 console errors across V5.3 + V5.2 UI ({console_errs})")
                check(len(page_errs) == 0, f"0 uncaught page errors ({page_errs})")
                check(len(bad_reqs) == 0, f"0 HTTP >= 400 responses ({bad_reqs})")
                browser.close()
    finally:
        vite_proc.terminate()
        try:
            vite_proc.wait(timeout=5)
        except Exception:
            vite_proc.kill()

    print(f"\n=== V5.3 PHASE 2 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  [X] {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
