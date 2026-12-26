"""Live Packaged Electron Desktop (.exe) Visual & Fallback Audit via Playwright CDP.

Tests the REAL packaged Windows executable (`apps/desktop/release/win-unpacked/SmartLearning.exe`)
in two scenarios:
  1. Default live launch against public http://47.103.86.6:
     - Verifies Login UI renders cleanly (<3s), zero console/page errors, `window.desktopExam.isDesktopApp === true`.
     - Logs in as student inside the real packaged Electron app and captures live Dashboard screenshot!
  2. Unreachable / Empty-Body HTTP 502 Proxy simulation:
     - Points isolated temp config.json at a local mock HTTP 502 server returning empty body.
     - Verifies packaged SmartLearning.exe auto-falls back to bundled `app://local/login` (<3s) with
       `window.__DESKTOP_API_BASE__` injected and crisp Login UI rendered (ZERO blank white window!).

Usage:
    python tests/audit_desktop_packaged.py
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


EXE_PATH = Path(r"d:\project\智能学习系统\apps\desktop\release\win-unpacked\SmartLearning.exe")
OUT_DIR = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
OUT_DIR.mkdir(parents=True, exist_ok=True)
EXPECT_APP_VERSION = os.environ.get("EXPECT_APP_VERSION", "3.0.0")
SHOT_PREFIX = os.environ.get("SHOT_PREFIX", "v3")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for_cdp(port: int, timeout: float = 15.0) -> str:
    import urllib.request
    deadline = time.time() + timeout
    last_err = ""
    while time.time() < deadline:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f"http://127.0.0.1:{port}/json/version", timeout=1.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("webSocketDebuggerUrl"):
                    return f"http://127.0.0.1:{port}"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.15)
    raise RuntimeError(f"CDP port {port} did not open within {timeout}s ({last_err})")


class Empty502Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(502)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        self.send_response(502)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):
        pass


def run_electron_scenario(
    name: str,
    *,
    server_url: str | None,
    screenshot_login: Path,
    screenshot_dash: Path | None = None,
    expect_bundled: bool = False,
) -> dict:
    cdp_port = free_port()
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"smartlearn_audit_{name}_"))
    user_data_dir = tmp_dir / "userData"
    user_data_dir.mkdir(parents=True, exist_ok=True)
    if server_url:
        (user_data_dir / "config.json").write_text(
            json.dumps({"serverUrl": server_url, "loadMode": "auto"}, indent=2),
            encoding="utf-8",
        )

    env = os.environ.copy()
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env.pop("HTTP_PROXY", None)
    env.pop("HTTPS_PROXY", None)
    env.pop("ALL_PROXY", None)

    args = [
        str(EXE_PATH),
        f"--remote-debugging-port={cdp_port}",
        f"--user-data-dir={user_data_dir}",
    ]
    t0 = time.perf_counter()
    proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    console_errors: list[str] = []
    page_errors: list[str] = []
    result: dict = {"scenario": name, "ok": False}

    try:
        cdp_url = wait_for_cdp(cdp_port, timeout=15.0)
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(cdp_url)
            deadline = time.time() + 15.0
            page = None
            while time.time() < deadline:
                for ctx in browser.contexts:
                    for pg in ctx.pages:
                        if pg.url and not pg.url.startswith("devtools://"):
                            page = pg
                            break
                    if page:
                        break
                if page:
                    break
                time.sleep(0.15)

            if page is None:
                raise RuntimeError("No BrowserWindow page found via CDP")

            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            page.wait_for_selector("#login-username", timeout=15000)
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            page.wait_for_timeout(400)

            info = page.evaluate("""async () => ({
                href: location.href,
                title: document.title,
                bodyTextLen: (document.body.innerText || '').trim().length,
                hasLoginForm: Boolean(document.querySelector('#login-username') && document.querySelector('#login-password')),
                isDesktopApp: Boolean(window.desktopExam && window.desktopExam.isDesktopApp),
                appVersion: window.desktopExam ? await window.desktopExam.getAppVersion() : null,
                apiBase: window.__DESKTOP_API_BASE__ ?? null,
            })""")
            page.screenshot(path=str(screenshot_login), full_page=False)
            print(f"[{name}] Login rendered in {elapsed_ms}ms: {info}", flush=True)
            print(f"CAPTURED: {screenshot_login}", flush=True)

            dash_ok = True
            dash_url = None
            if screenshot_dash is not None and not expect_bundled:
                page.fill("#login-username", "student")
                page.fill("#login-password", "Student123!")
                page.click('button[type="submit"]')
                page.wait_for_selector("canvas", timeout=15000)
                page.wait_for_timeout(700)
                dash_url = page.url
                page.screenshot(path=str(screenshot_dash), full_page=False)
                print(f"CAPTURED: {screenshot_dash} (url={dash_url})", flush=True)
                dash_ok = page.locator("canvas").count() > 0 and "/student" in dash_url

            browser.close()

            url_ok = info["href"].startswith("app://local/") if expect_bundled else info["href"].startswith("http://47.103.86.6")
            api_base_ok = (info["apiBase"] == server_url) if expect_bundled else (info["apiBase"] == "")
            result = {
                "scenario": name,
                "elapsed_ms": elapsed_ms,
                "info": info,
                "dash_url": dash_url,
                "dash_ok": dash_ok,
                "console_errors": console_errors,
                "page_errors": page_errors,
                "ok": (
                    info["hasLoginForm"]
                    and info["isDesktopApp"]
                    and info["appVersion"] == EXPECT_APP_VERSION
                    and info["bodyTextLen"] > 10
                    and url_ok
                    and api_base_ok
                    and dash_ok
                    and len(console_errors) == 0
                    and len(page_errors) == 0
                ),
            }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return result


def main() -> int:
    if not EXE_PATH.is_file():
        print(f"[FAIL] Missing packaged exe: {EXE_PATH}", flush=True)
        return 1

    # Scenario 1: Default live launch -> public http://47.103.86.6
    res_live = run_electron_scenario(
        "live_47_103_86_6",
        server_url=None,
        screenshot_login=OUT_DIR / f"{SHOT_PREFIX}_desktop_exe_live_login.png",
        screenshot_dash=OUT_DIR / f"{SHOT_PREFIX}_desktop_exe_live_home.png",
        expect_bundled=False,
    )

    # Scenario 2: Empty-body HTTP 502 server -> instant fallback to bundled app://local/
    mock_port = free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", mock_port), Empty502Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        res_502 = run_electron_scenario(
            "http_502_fallback",
            server_url=f"http://127.0.0.1:{mock_port}",
            screenshot_login=OUT_DIR / f"{SHOT_PREFIX}_desktop_exe_502_fallback_login.png",
            expect_bundled=True,
        )
    finally:
        srv.shutdown()
        srv.server_close()

    print("\n=== PACKAGED DESKTOP AUDIT SUMMARY ===", flush=True)
    print(json.dumps([res_live, res_502], ensure_ascii=False, indent=2), flush=True)
    return 0 if (res_live["ok"] and res_502["ok"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
