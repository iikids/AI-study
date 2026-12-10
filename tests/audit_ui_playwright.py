"""Live Playwright Headless Visual, Performance, Lazy-Chunk & UI Cleanliness Audit.

Captures 1440x900 light-mode full-window screenshots of every key screen from http://47.103.86.6,
checks for console errors, page errors, failed requests, lazy-loading chunk discipline,
and interactive UI behaviors (Knowledge Map click without refetch, Hydro Objective rendering,
Monaco editor mount, LLM Lab workbench, Mock Exam lock screen, Coach Heatmap, Admin CMS).

Usage:
    python tests/audit_ui_playwright.py http://47.103.86.6 <screenshot_output_dir>
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


BASE_URL = (sys.argv[1] if len(sys.argv) > 1 else "http://47.103.86.6").rstrip("/")
OUT_DIR = Path(
    sys.argv[2]
    if len(sys.argv) > 2
    else r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b"
)
OUT_DIR.mkdir(parents=True, exist_ok=True)


def find_chromium_exe() -> str | None:
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(local) / "ms-playwright" / "chromium-1228" / "chrome-win64" / "chrome.exe",
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def main() -> int:
    exe = find_chromium_exe()
    print(f"Using browser executable: {exe or 'playwright-default'}", flush=True)
    failures: list[str] = []
    report: dict = {"screenshots": [], "chunks_by_route": {}, "console_errors": [], "page_errors": [], "http_errors": []}

    def check(name: str, cond: bool, detail: str = "") -> None:
        tag = "PASS" if cond else "FAIL"
        line = f"[{tag}] {name}" + (f" — {detail}" if detail else "")
        print(line, flush=True)
        if not cond:
            failures.append(line)

    with sync_playwright() as p:
        launch_kwargs = {"headless": True, "args": ["--no-proxy-server"]}
        if exe:
            launch_kwargs["executable_path"] = exe
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="light")
        page = context.new_page()

        loaded_js_chunks: list[str] = []
        route_js_chunks: list[str] = []
        graph_requests = 0

        def on_console(msg):
            if msg.type == "error":
                report["console_errors"].append(msg.text)

        def on_pageerror(err):
            report["page_errors"].append(str(err))

        def on_response(resp):
            nonlocal graph_requests
            url = resp.url
            if "/assets/" in url and url.endswith(".js"):
                fname = url.split("/")[-1]
                if fname not in loaded_js_chunks:
                    loaded_js_chunks.append(fname)
                if fname not in route_js_chunks:
                    route_js_chunks.append(fname)
            if "/api/v1/tracks/" in url and "/graph" in url:
                graph_requests += 1
            if resp.status >= 400 and "/auth/login" not in url:
                report["http_errors"].append(f"{resp.status} {url}")

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)

        def snap(filename: str, caption: str) -> str:
            path = OUT_DIR / filename
            page.screenshot(path=str(path), full_page=False)
            report["screenshots"].append({"path": str(path), "caption": caption})
            print(f"CAPTURED: {path} | {caption}", flush=True)
            return str(path)

        # 1. Login Page — verify lean initial bundle (NO monaco / echarts / xyflow!)
        t0 = time.perf_counter()
        page.goto(f"{BASE_URL}/login", wait_until="networkidle")
        login_ms = (time.perf_counter() - t0) * 1000
        page.wait_for_selector("#login-username")
        snap("ui_login.png", "Clean light-mode login screen")
        login_chunks = list(loaded_js_chunks)
        report["chunks_by_route"]["login"] = login_chunks
        check(
            "Login page lazy-load discipline (NO monaco/echarts/xyflow)",
            not any("vendor-monaco" in c or "vendor-echarts" in c or "vendor-xyflow" in c for c in login_chunks),
            f"chunks={login_chunks}, load={login_ms:.0f}ms",
        )

        # Login as student
        page.fill("#login-username", "student")
        page.fill("#login-password", "Student123!")
        page.click('button[type="submit"]')
        page.wait_for_url(f"{BASE_URL}/", timeout=15000)
        page.wait_for_selector("canvas", timeout=15000)
        page.wait_for_timeout(600)  # allow ECharts canvas animation to settle
        snap("ui_dashboard_oi.png", "Student OI adaptive dashboard with radar")
        dash_chunks = list(loaded_js_chunks)
        report["chunks_by_route"]["dashboard"] = dash_chunks
        check(
            "Dashboard loads ECharts lazily and still does NOT load Monaco or ReactFlow",
            any("vendor-echarts" in c for c in dash_chunks)
            and not any("vendor-monaco" in c or "vendor-xyflow" in c for c in dash_chunks),
            f"chunks={dash_chunks}",
        )

        # 2. Knowledge Map — verify ReactFlow loads on demand, fills height (>600px) & clicking a node opens drawer without refetch!
        graph_requests = 0
        page.goto(f"{BASE_URL}/map", wait_until="networkidle")
        page.wait_for_selector(".react-flow__node", timeout=15000)
        page.wait_for_timeout(500)
        rf_box = page.locator(".react-flow").bounding_box()
        rf_height = rf_box["height"] if rf_box else 0
        req_before_click = graph_requests
        drawer_opened = False
        if rf_height > 600:
            page.locator(".react-flow__node").first.click(timeout=5000)
            page.wait_for_timeout(600)
            drawer_opened = page.locator("aside").count() > 0
        req_after_click = graph_requests
        snap("ui_knowledge_map.png", "Knowledge graph DAG with node detail panel")
        check(
            "Knowledge Map ReactFlow height >600px, node click opens drawer without graph refetch",
            any("vendor-xyflow" in c for c in loaded_js_chunks)
            and rf_height > 600
            and drawer_opened
            and req_after_click == req_before_click,
            f"rf_height={rf_height}, drawer_opened={drawer_opened}, graph_requests before={req_before_click}, after={req_after_click}",
        )

        # 3. Interactive Lesson Page (navigate via API/dashboard or link)
        lesson_link = page.locator('aside a[href^="/lessons/"]').first
        if lesson_link.count() > 0:
            lesson_link.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(700)
            snap("ui_lesson.png", "Interactive lesson viewer with runnable code block")
        else:
            # Fallback: open lesson via Dashboard today task
            page.goto(f"{BASE_URL}/", wait_until="networkidle")
            page.wait_for_timeout(500)
            lesson_btn = page.locator("button", has_text="精学").first
            if lesson_btn.count() > 0:
                lesson_btn.click()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(700)
                snap("ui_lesson.png", "Interactive lesson viewer with runnable code block")

        # 4. OI Objective Problem (Hydro {{select}}/{{multiselect}}/{{input}})
        page.goto(f"{BASE_URL}/problems", wait_until="networkidle")
        page.wait_for_timeout(400)
        scope_btn = page.get_by_role("button", name="当前赛段")
        if scope_btn.count() > 0:
            scope_btn.click()
            page.wait_for_timeout(500)
        obj_row = page.locator("tr", has_text="OI 客观").first
        if obj_row.count() > 0:
            obj_row.locator("a").first.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(700)
            snap("ui_oi_objective.png", "Hydro objective question renderer with inline Markdown")
            option_text = page.locator("button .academic-prose-inline").all_inner_texts()
            has_raw_backtick = any("`" in t for t in option_text)
            check(
                "Hydro Objective options render inline Markdown/KaTeX (no raw backticks)",
                len(option_text) > 0 and not has_raw_backtick,
                f"rendered_options={len(option_text)}, raw_backtick={has_raw_backtick}",
            )

        # 5. OI Coding Workbench (Monaco lazy-loaded + definite full height!)
        page.goto(f"{BASE_URL}/problems", wait_until="networkidle")
        page.wait_for_timeout(400)
        scope_btn = page.get_by_role("button", name="当前赛段")
        if scope_btn.count() > 0:
            scope_btn.click()
            page.wait_for_timeout(500)
        code_row = page.locator("tr", has_text="OI 编程").first
        if code_row.count() > 0:
            code_row.locator("a").first.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_selector(".monaco-editor", timeout=15000)
            page.wait_for_timeout(700)
            monaco_box = page.locator(".monaco-editor").first.bounding_box()
            monaco_h = monaco_box["height"] if monaco_box else 0
            split_box = page.locator("main > div > div").first.bounding_box()
            split_h = split_box["height"] if split_box else 0
            ai_btn = page.get_by_role("button", name="AI", exact=True)
            if ai_btn.count() > 0:
                ai_btn.click()
                page.wait_for_timeout(300)
            snap("ui_oi_coding.png", "OI Monaco IDE workbench with AI tutor drawer")
            check(
                "Monaco Editor loads lazily with full visible height (>300px) and full SplitPane height (>=820px)",
                any("vendor-monaco" in c for c in loaded_js_chunks) and monaco_h > 300 and split_h >= 820,
                f"monaco_h={monaco_h:.1f}px, split_h={split_h:.1f}px",
            )

        # 6. LLM Lab Prompt Workbench
        page.get_by_role("button", name="LLM 大赛").click()
        page.wait_for_timeout(300)
        page.get_by_role("link", name="题库").click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(500)
        prompt_row = page.locator("tr", has_text="Prompt 实验").first
        if prompt_row.count() > 0:
            prompt_row.locator("a").first.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(600)
            run_btn = page.get_by_role("button", name="试运行", exact=True)
            if run_btn.count() > 0:
                run_btn.click()
                page.wait_for_timeout(1000)
            llm_split = page.locator("main > div > div").first.bounding_box()
            llm_split_h = llm_split["height"] if llm_split else 0
            snap("ui_llm_lab.png", "LLM Prompt lab with Rubric and preview")
            check("LLM Prompt Lab SplitPane fills viewport height (>=820px)", llm_split_h >= 820, f"split_h={llm_split_h:.1f}px")

        # 7. Mistake Book
        page.goto(f"{BASE_URL}/mistakes", wait_until="networkidle")
        page.wait_for_timeout(400)
        snap("ui_mistakes.png", "Smart mistake book with Ebbinghaus review")

        # 8. Mock Exam page (verify no top nav chrome & no AI tutor)
        page.get_by_role("button", name="OI 信息学").click()
        page.wait_for_timeout(300)
        page.goto(f"{BASE_URL}/exams", wait_until="networkidle")
        page.wait_for_timeout(400)
        enter_btn = page.get_by_role("button", name="进入模考").first
        if enter_btn.count() > 0:
            enter_btn.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(800)
            snap("ui_mock_exam.png", "Fullscreen mock exam mode without AI tutor")
            has_ai_tutor = page.get_by_text("AI 助教").count() > 0
            check("Mock Exam screen hides AI Tutor completely", not has_ai_tutor)
            # Submit immediately so student account is NOT left exam-locked!
            page.get_by_role("button", name="交卷").click()
            page.wait_for_timeout(200)
            page.get_by_role("button", name="确认交卷").click()
            page.wait_for_timeout(1000)

        # 9. Coach Supervision Portal
        page.evaluate("localStorage.clear()")
        page.goto(f"{BASE_URL}/login", wait_until="networkidle")
        page.fill("#login-username", "coach")
        page.fill("#login-password", "Coach123!")
        page.click('button[type="submit"]')
        page.wait_for_url(f"{BASE_URL}/coach", timeout=15000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(700)
        snap("ui_coach_portal.png", "Coach supervision portal class mastery heatmap")

        # 10. Admin & Author CMS
        page.evaluate("localStorage.clear()")
        page.goto(f"{BASE_URL}/login", wait_until="networkidle")
        page.fill("#login-username", "admin")
        page.fill("#login-password", "Admin123!")
        page.click('button[type="submit"]')
        page.wait_for_url(f"{BASE_URL}/admin", timeout=15000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(600)
        snap("ui_admin_cms.png", "Admin CMS Hydro ZIP batch importer")

        browser.close()

    check("Zero browser console errors across all routes", len(report["console_errors"]) == 0, f"errors={report['console_errors']}")
    check("Zero uncaught page errors across all routes", len(report["page_errors"]) == 0, f"errors={report['page_errors']}")
    check("Zero unexpected HTTP >=400 errors across UI flows", len(report["http_errors"]) == 0, f"errors={report['http_errors']}")

    print("\n=== UI AUDIT SUMMARY ===", flush=True)
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
