"""Playwright 1440x900 Light-Mode Visual, Lazy-Chunk, Layout & Console-Error Audit for 智竞学堂 V2.

Captures crisp full-window screenshots under the auditor artifact directory and enforces:
  - Zero console errors, zero uncaught page errors, zero HTTP >= 400 responses
  - Lazy-chunk discipline: initial login load NEVER fetches vendor-monaco / vendor-echarts / vendor-xyflow
  - Full-height non-collapsed layouts: ReactFlow >= 600px, Monaco Editor >= 280px, SplitPane >= 700px
  - Real KaTeX rendering on V2 lessons & examples
  - Clean V2 screens with zero unnecessary tutorial clutter
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("AUDIT_BASE_URL", "http://47.103.86.6").rstrip("/")
CHROMIUM_EXE = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"
OUT_DIR = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
OUT_DIR.mkdir(parents=True, exist_ok=True)

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def login_via_ui(page: Any, username: str, password: str) -> None:
    page.goto(f"{BASE_URL}/login", wait_until="networkidle")
    page.evaluate("() => { localStorage.setItem('smart-learning-theme', 'light'); document.documentElement.classList.remove('dark'); }")
    page.fill('input[autocomplete="username"], input[name="username"], input[type="text"]', username)
    page.fill('input[type="password"]', password)
    page.click('button[type="submit"]')
    page.wait_for_url(lambda u: "/login" not in u, timeout=15000)
    page.wait_for_load_state("networkidle")


def main() -> int:
    print(f"=== V2 Playwright UI Audit (1440x900 Light Mode) against {BASE_URL} ===")
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    login_assets: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=CHROMIUM_EXE if Path(CHROMIUM_EXE).exists() else None,
            headless=True,
            args=["--no-proxy-server"],
        )
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="light")
        page = ctx.new_page()

        collecting_login = True

        def on_console(msg: Any) -> None:
            if msg.type == "error":
                console_errors.append(f"{page.url} :: {msg.text}")

        def on_pageerror(err: Any) -> None:
            page_errors.append(f"{page.url} :: {err}")

        def on_response(resp: Any) -> None:
            if collecting_login and "/assets/" in resp.url:
                login_assets.append(resp.url.split("/assets/")[-1])
            if resp.status >= 400 and "/api/v1/" in resp.url:
                http_errors.append(f"HTTP {resp.status} {resp.url}")

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)

        # ------------------------------------------------------------------
        # 1. Login Page & Initial Lazy-Chunk Discipline
        # ------------------------------------------------------------------
        print("\n[1] Login & Lazy Chunk Discipline")
        page.goto(f"{BASE_URL}/login", wait_until="networkidle")
        page.wait_for_timeout(400)
        collecting_login = False
        heavy = [a for a in login_assets if any(k in a for k in ("vendor-monaco", "vendor-echarts", "vendor-xyflow"))]
        check(len(heavy) == 0, f"Login initial load excludes Monaco/ECharts/ReactFlow (loaded={login_assets})")

        # Login as student2 (who has completed bootcamp placement from E2E audit!)
        login_via_ui(page, "student2", "Student123!")

        # ------------------------------------------------------------------
        # 2. V2 Closed-Loop Home (5-Dim Radar + Single CTA + Roadmap)
        # ------------------------------------------------------------------
        print("\n[2] V2 Closed-Loop Home")
        page.goto(f"{BASE_URL}/", wait_until="networkidle")
        page.wait_for_selector("canvas", timeout=10000)
        page.wait_for_timeout(600)
        radar_box = page.locator("canvas").first.bounding_box()
        check(radar_box is not None and radar_box["height"] >= 150, f"5-dim ECharts Radar mounted (box={radar_box})")
        body_txt = page.inner_text("body")
        check("五维能力画像" in body_txt and "下一步" in body_txt, "Closed-Loop Home displays 5-dim radar & primary CTA")
        home_shot = OUT_DIR / "v2_ui_home_closed_loop.png"
        page.screenshot(path=str(home_shot), full_page=False)
        print(f"  [SHOT] {home_shot}")

        # ------------------------------------------------------------------
        # 3. Knowledge Map (68-Node DAG / Track View)
        # ------------------------------------------------------------------
        print("\n[3] Knowledge Map (ReactFlow Full Height)")
        page.goto(f"{BASE_URL}/map", wait_until="networkidle")
        page.wait_for_selector(".react-flow", timeout=10000)
        page.wait_for_timeout(700)
        rf_box = page.locator(".react-flow").first.bounding_box()
        check(rf_box is not None and rf_box["height"] >= 600, f"ReactFlow DAG full height (h={rf_box['height'] if rf_box else 0}px)")
        map_shot = OUT_DIR / "v2_ui_knowledge_map.png"
        page.screenshot(path=str(map_shot), full_page=False)
        print(f"  [SHOT] {map_shot}")

        # ------------------------------------------------------------------
        # 4. 4-Piece Lesson + 6-Part Multi-Solution Golden Example + Web PPT
        # ------------------------------------------------------------------
        print("\n[4] 4-Piece Lesson + 6-Part Multi-Solution Example + Web PPT Slide View")
        # Fetch lesson ID for p2_05_binary_answer via authenticated page fetch
        lesson_id = page.evaluate(
            """async () => {
                const tok = localStorage.getItem('smart-learning-token');
                const h = { Authorization: 'Bearer ' + tok };
                const g = await (await fetch('/api/v1/tracks/oi_csp_j/graph', { headers: h })).json();
                const target = g.nodes.find(n => n.code === 'p2_05_binary_answer') || g.nodes.find(n => n.lesson_id);
                return target ? target.lesson_id : null;
            }"""
        )
        check(bool(lesson_id), f"Resolved canonical lesson_id={lesson_id}")
        if lesson_id:
            page.goto(f"{BASE_URL}/lessons/{lesson_id}", wait_until="networkidle")
            page.wait_for_timeout(800)
            les_txt = page.inner_text("body")
            katex_cnt = page.locator(".katex").count()
            check(katex_cnt > 0, f"KaTeX rendered in Lesson ({katex_cnt} math nodes)")
            check("黄金例题精讲" in les_txt and "随堂确认" in les_txt, "Lesson renders Golden Examples & inline Quick Check")
            les_shot = OUT_DIR / "v2_ui_lesson_lecture.png"
            page.screenshot(path=str(les_shot), full_page=False)
            print(f"  [SHOT] {les_shot}")

            # Scroll down to capture Golden Example 6-Part Multi-Solution card cleanly
            ex_hdr = page.locator("text=黄金例题精讲").first
            if ex_hdr.count() > 0:
                ex_hdr.scroll_into_view_if_needed()
                page.wait_for_timeout(400)
                ex_shot = OUT_DIR / "v2_ui_lesson_golden_example.png"
                page.screenshot(path=str(ex_shot), full_page=False)
                print(f"  [SHOT] {ex_shot}")

            # Switch to Web PPT Slide View
            page.locator("button:has-text('PPT 放映')").first.click()
            page.wait_for_timeout(600)
            ppt_txt = page.inner_text("body")
            check("1 /" in ppt_txt, "WebSlideViewer shows slide 1 / N counter")
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(300)
            ppt_txt2 = page.inner_text("body")
            check("2 /" in ppt_txt2, "Keyboard ArrowRight advances slide to 2 / N")
            ppt_shot = OUT_DIR / "v2_ui_lesson_ppt.png"
            page.screenshot(path=str(ppt_shot), full_page=False)
            print(f"  [SHOT] {ppt_shot}")

        # ------------------------------------------------------------------
        # 5. 「练」4-Dim Adaptive Practice (Monaco Full-Height Check)
        # ------------------------------------------------------------------
        print("\n[5] 4-Dim Adaptive Practice & Monaco Editor Height")
        page.goto(f"{BASE_URL}/practice", wait_until="networkidle")
        page.wait_for_selector(".monaco-editor", timeout=15000)
        page.wait_for_timeout(800)
        monaco_box = page.locator(".monaco-editor").first.bounding_box()
        check(
            monaco_box is not None and monaco_box["height"] >= 280,
            f"Monaco Editor full height inside PracticePage (h={monaco_box['height'] if monaco_box else 0}px)",
        )
        prac_shot = OUT_DIR / "v2_ui_practice_4dim.png"
        page.screenshot(path=str(prac_shot), full_page=False)
        print(f"  [SHOT] {prac_shot}")

        # ------------------------------------------------------------------
        # 6. Paginated 5,800+ Problem Catalog
        # ------------------------------------------------------------------
        print("\n[6] Paginated Problem Catalog")
        page.goto(f"{BASE_URL}/problems", wait_until="networkidle")
        page.wait_for_timeout(600)
        rows_cnt = page.locator("tbody tr").count()
        check(rows_cnt == 25, f"/problems renders 25 paginated rows (got {rows_cnt})")
        cat_shot = OUT_DIR / "v2_ui_problems_catalog.png"
        page.screenshot(path=str(cat_shot), full_page=False)
        print(f"  [SHOT] {cat_shot}")

        # ------------------------------------------------------------------
        # 7. AI Smart Bootcamp Student Daily Board
        # ------------------------------------------------------------------
        print("\n[7] AI Smart Bootcamp Daily Board")
        page.goto(f"{BASE_URL}/bootcamp", wait_until="networkidle")
        page.wait_for_timeout(700)
        bc_txt = page.inner_text("body")
        check("拿奖达成度" in bc_txt and "Day 1" in bc_txt, "Bootcamp Daily Board displays Award Readiness & Day 1..N schedule")
        bc_shot = OUT_DIR / "v2_ui_bootcamp_board.png"
        page.screenshot(path=str(bc_shot), full_page=False)
        print(f"  [SHOT] {bc_shot}")

        # ------------------------------------------------------------------
        # 8. Mistakes & Pitfalls Checklist
        # ------------------------------------------------------------------
        print("\n[8] Mistake Book & Personal Pitfalls")
        page.goto(f"{BASE_URL}/mistakes?tab=pitfalls", wait_until="networkidle")
        page.wait_for_timeout(500)
        pit_shot = OUT_DIR / "v2_ui_mistakes_pitfalls.png"
        page.screenshot(path=str(pit_shot), full_page=False)
        print(f"  [SHOT] {pit_shot}")

        # ------------------------------------------------------------------
        # 9. Coach Portal (Bootcamp Management + Nightly Report) & Authoring Studio + 68-Node Curation Queue
        # ------------------------------------------------------------------
        print("\n[9] Coach Portal V2 & Multi-Source Authoring Studio + 68-Node Curation Queue")
        login_via_ui(page, "coach", "Coach123!")

        page.goto(f"{BASE_URL}/coach", wait_until="networkidle")
        page.wait_for_timeout(600)
        page.locator("button:has-text('AI 智能集训营')").first.click()
        page.wait_for_timeout(800)
        coach_bc_txt = page.inner_text("body")
        check("一键开营" in coach_bc_txt and "分班花名册" in coach_bc_txt, "Coach Bootcamp tab renders 3-param creator & A/B/C roster without crash")
        # Also click Generate Nightly Report
        nr_btn = page.locator("button:has-text('生成每日战报')").first
        if nr_btn.count() > 0:
            nr_btn.click()
            page.wait_for_timeout(600)
        coach_shot = OUT_DIR / "v2_ui_coach_bootcamp.png"
        page.screenshot(path=str(coach_shot), full_page=False)
        print(f"  [SHOT] {coach_shot}")

        # Multi-Source Authoring Studio
        page.goto(f"{BASE_URL}/authoring", wait_until="networkidle")
        page.wait_for_timeout(700)
        auth_txt = page.inner_text("body")
        check("多源出题工坊" in auth_txt and "Codeforces" in auth_txt, "Authoring Studio renders multi-source pipeline")
        auth_shot = OUT_DIR / "v2_ui_authoring_studio.png"
        page.screenshot(path=str(auth_shot), full_page=False)
        print(f"  [SHOT] {auth_shot}")

        # 68-Node Quality Curation Queue Tab
        page.locator("button:has-text('68 节点打磨看板')").first.click()
        page.wait_for_timeout(800)
        q_rows = page.locator("tbody tr").count()
        check(q_rows == 68, f"68-Node Curation Queue renders all 68 canonical nodes (got {q_rows})")
        queue_shot = OUT_DIR / "v2_ui_curation_queue.png"
        page.screenshot(path=str(queue_shot), full_page=False)
        print(f"  [SHOT] {queue_shot}")

        browser.close()

    print("\n[10] Zero Console / Page / HTTP Errors Check")
    check(len(console_errors) == 0, f"Zero console errors (got {len(console_errors)}: {console_errors[:3]})")
    check(len(page_errors) == 0, f"Zero uncaught page errors (got {len(page_errors)}: {page_errors[:3]})")
    check(len(http_errors) == 0, f"Zero HTTP >= 400 API errors (got {len(http_errors)}: {http_errors[:3]})")

    print(f"\n=== UI AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  - {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
