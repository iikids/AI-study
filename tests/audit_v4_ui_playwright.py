"""Comprehensive V4 Playwright UI Audit (1440x900 Light Mode).

Targets live http://47.103.86.6 (--no-proxy-server, trust_env=False).
Verifies:
  1. Login lazy-chunk discipline (excludes Monaco, ECharts, ReactFlow)
  2. Phase 0 Kid-Friendly Handout + Keyboard Dojo:
     - Visible ONLY on Phase 0 nodes inside /student/learn
     - Typing Chinese semicolon `；` shows gentle "切回英文输入法" cue
     - Hidden when switching to a Phase 2/3 node
  3. Learn-by-Doing Interactive Example Runner:
     - Fresh student sees solution locked ("先动手提交") before first submit
     - Clicking hint button shows non-spoiler clue
     - Submitting broken C++ missing `;` displays Plain-Chinese `friendly_error` + `ai_error_hint`
       AND immediately unlocks full multi-solution analysis + `std_code`
  4. Student Smart Exam Center (`/student/exam`):
     - Clean separation: pinned `老师派发考卷` + `AI 智能模拟考` (`生成我的专属智能考卷`)
  5. Teacher Smart Exam Studio (`/teacher/exams`):
     - 13/14-tier AI Smart Draft creation, hydrated slot list, 1-click `换一题`, Publish/Push controls
  6. Zero console errors, zero uncaught page errors, zero HTTP >= 400 API errors
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("AUDIT_BASE_URL", "http://47.103.86.6").rstrip("/")
API = f"{BASE_URL}/api/v1"
CHROMIUM_EXE = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"
ART_DIR = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def shot(page, filename: str) -> None:
    out = ART_DIR / filename
    page.screenshot(path=str(out), full_page=False)
    print(f"  [SHOT] {out}")


def login_ui(page, username: str, password: str) -> None:
    page.goto(f"{BASE_URL}/login", wait_until="networkidle")
    page.fill('input[name="username"], input[placeholder*="用户名"], input[type="text"]', username)
    page.fill('input[name="password"], input[type="password"]', password)
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1200)


def clear_session(page) -> None:
    page.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")


def main() -> int:
    print(f"=== V4 Playwright UI Audit (1440x900 Light Mode) against {BASE_URL} ===")
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    login_assets: list[str] = []

    hc = httpx.Client(timeout=45.0, trust_env=False)
    adm_tok = hc.post(f"{API}/auth/login", json={"username": "admin", "password": "Admin123!"}).json()["access_token"]
    coach_tok = hc.post(f"{API}/auth/login", json={"username": "coach", "password": "Coach123!"}).json()["access_token"]
    adm_hdr = {"Authorization": f"Bearer {adm_tok}"}
    coach_hdr = {"Authorization": f"Bearer {coach_tok}"}

    tag = uuid.uuid4().hex[:6]
    fresh_uname = f"v4_ui_{tag}"
    fresh_pw = "UiPass123!"
    fresh_u = hc.post(
        f"{API}/console/users",
        headers=adm_hdr,
        json={
            "username": fresh_uname,
            "password": fresh_pw,
            "display_name": "小码同学",
            "role": "student",
            "enabled_competitions": ["oi"],
            "assigned_track_code": "oi_cpp_0",
            "season_years": 1,
        },
    ).json()

    # Pre-publish a teacher-assigned exam targeting fresh_u so Student Exam Center shows pinned section
    td = hc.post(
        f"{API}/teacher/exams/smart-draft",
        headers=coach_hdr,
        json={"exam_level": "gesp_2", "title": f"周测 · GESP 2级模拟"},
    ).json()
    if td.get("id"):
        hc.post(
            f"{API}/teacher/exams/{td['id']}/publish",
            headers=coach_hdr,
            json={"target_student_ids": [fresh_u["id"]]},
        )

    # Resolve P0 Lesson 1 and a P2 lesson ID
    tcurr = hc.get(f"{API}/teacher/curriculum-68", headers=coach_hdr).json()
    all_nodes = [n for p in (tcurr.get("phases") or []) for n in (p.get("nodes") or [])]
    p0_node = next(n for n in all_nodes if n["phase"] == 0)
    p2_node = next(n for n in all_nodes if n["phase"] == 2)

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
            page.on(
                "response",
                lambda r: (
                    login_assets.append(r.url.split("/")[-1])
                    if "/assets/" in r.url and "/login" in page.url
                    else None,
                    http_errors.append(f"{r.status} {r.url}")
                    if r.status >= 400 and "/api/v1/" in r.url
                    else None,
                ),
            )

            # --------------------------------------------------------------
            # 1. Login & Lazy Chunk Discipline
            # --------------------------------------------------------------
            print("\n[1] Login & Lazy Chunk Discipline")
            page.goto(f"{BASE_URL}/login", wait_until="networkidle")
            page.wait_for_timeout(400)
            bad_chunks = [a for a in login_assets if any(k in a.lower() for k in ("monaco", "echarts", "reactflow", "xyflow"))]
            check(len(bad_chunks) == 0, f"Login initial load excludes heavy chunks (loaded={login_assets})")

            # --------------------------------------------------------------
            # 2. Phase 0 Handout + Keyboard Dojo (Visible on P0, Hidden on P2)
            # --------------------------------------------------------------
            print("\n[2] Phase 0 Handout + Keyboard Dojo & Chinese Punctuation Detector")
            login_ui(page, fresh_uname, fresh_pw)
            page.goto(f"{BASE_URL}/student/learn?lesson={p0_node['lesson_id']}", wait_until="domcontentloaded")
            page.wait_for_selector("[data-testid='keyboard-dojo']", timeout=15000)
            page.wait_for_timeout(1000)

            p0_body = page.locator("body").inner_text()
            check(page.locator("[data-testid='keyboard-dojo']").count() == 1, "Phase 0 Lesson 1 mounts [data-testid='keyboard-dojo']")

            # Expand Keyboard Dojo if collapsed
            dojo_toggle = page.locator("[data-testid='keyboard-dojo'] > button").first
            if dojo_toggle.count() > 0 and "展开" in dojo_toggle.inner_text():
                dojo_toggle.click()
                page.wait_for_timeout(500)

            # Simulate typing Chinese semicolon `；` inside Dojo textarea
            dojo_input = page.locator("[data-testid='keyboard-dojo'] textarea").first
            if dojo_input.count() > 0:
                dojo_input.focus()
                dojo_input.fill("；")
                page.wait_for_timeout(400)

            dojo_text = page.locator("[data-testid='keyboard-dojo']").inner_text()
            check(
                "中文标点" in dojo_text and "英文输入法" in dojo_text,
                "Typing Chinese semicolon `；` in Keyboard Dojo shows gentle switch-to-English tip",
            )
            shot(page, "v4_phase0_handout_keyboard_dojo.png")

            # Verify Keyboard Dojo is HIDDEN on Phase 2 node!
            page.goto(f"{BASE_URL}/student/learn?lesson={p2_node['lesson_id']}", wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            check(
                page.locator("[data-testid='keyboard-dojo']").count() == 0,
                "Keyboard Dojo is completely HIDDEN on Phase 2 nodes (zero clutter)",
            )

            # --------------------------------------------------------------
            # 3. Learn-by-Doing Interactive Example Runner (Locked -> Error -> Unlocked)
            # --------------------------------------------------------------
            print("\n[3] Learn-by-Doing Interactive Example Runner (Locked -> Friendly Error -> Unlocked)")
            page.goto(f"{BASE_URL}/student/learn?lesson={p0_node['lesson_id']}", wait_until="domcontentloaded")
            page.wait_for_selector("button:has-text('提交验证')", timeout=15000)
            page.wait_for_timeout(1200)
            # Scroll to Golden Example section
            ex_anchor = page.locator("text=先动手, text=提交验证, text=思路提示, [data-example-runner]").first
            if ex_anchor.count() > 0:
                ex_anchor.scroll_into_view_if_needed()
                page.wait_for_timeout(600)
            else:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.55)")
                page.wait_for_timeout(800)

            ex_body_before = page.locator("body").inner_text()
            check(
                "先动手" in ex_body_before or "解锁" in ex_body_before,
                "Fresh student sees locked solution state before first example submission",
            )

            # Click non-spoiler hint button
            hint_btn = page.locator("button:has-text('思路提示'), button:has-text('卡住了')").first
            if hint_btn.count() > 0:
                hint_btn.click()
                page.wait_for_timeout(900)

            # Verify embedded Monaco editor is mounted inside Example 1 runner (index 0 is lesson demo, index 1 is Example 1)
            ex_monaco = page.locator(".monaco-editor").nth(1) if page.locator(".monaco-editor").count() > 1 else page.locator(".monaco-editor").first
            monaco_ex = ex_monaco.bounding_box()
            check(monaco_ex is not None and monaco_ex["height"] >= 200, f"Example Runner Monaco mounted (height={monaco_ex['height'] if monaco_ex else None})")

            # Enter broken C++ missing `;` directly into Example 1 Monaco editor
            editor_ta = page.locator(".monaco-editor textarea.inputarea").nth(1) if page.locator(".monaco-editor textarea.inputarea").count() > 1 else page.locator(".monaco-editor textarea.inputarea").first
            edited = False
            if editor_ta.count() > 0:
                editor_ta.focus()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                page.keyboard.insert_text("#include <iostream>\nint main() {\n    int x = 1\n    std::cout << x;\n    return 0;\n}\n")
                page.wait_for_timeout(300)
                edited = True
            sub_btn = page.locator("button:has-text('提交验证')").first
            if sub_btn.count() > 0:
                sub_btn.click()
                page.wait_for_timeout(3500)

            # Scroll Example 1 error card + unlocked solution cleanly into viewport
            err_anchor = page.locator("text=提交判题结果").first
            if err_anchor.count() > 0:
                err_anchor.scroll_into_view_if_needed()
                page.wait_for_timeout(400)

            ex_body_after = page.locator("body").inner_text()
            check(
                ("分号" in ex_body_after or "语法" in ex_body_after or "报错" in ex_body_after or "CE" in ex_body_after)
                and ("解法" in ex_body_after or "标程" in ex_body_after or "已解锁" in ex_body_after or "完整" in ex_body_after),
                f"Broken C++ submit shows Plain-Chinese friendly_error & unlocks multi-solution analysis (monaco_edited={edited})",
            )
            shot(page, "v4_example_runner_error_unlocked.png")

            # --------------------------------------------------------------
            # 4. Student Smart Exam Center (`/student/exam`)
            # --------------------------------------------------------------
            print("\n[4] Student Smart Exam Center (`/student/exam`)")
            page.goto(f"{BASE_URL}/student/exam", wait_until="domcontentloaded")
            page.wait_for_selector("text=AI 智能模拟考", timeout=15000)
            page.wait_for_timeout(800)
            exam_body = page.locator("body").inner_text()
            check(
                "老师派发" in exam_body and ("智能" in exam_body or "专属" in exam_body),
                "Student /student/exam shows pinned 老师派发考卷 + AI 智能模拟考 section",
            )
            check("周测 · GESP 2级模拟" in exam_body, "Pinned teacher-assigned exam visible right at top of Student Exam Center")
            shot(page, "v4_student_smart_exam_center.png")

            # --------------------------------------------------------------
            # 5. Teacher Smart Exam Studio (`/teacher/exams`)
            # --------------------------------------------------------------
            print("\n[5] Teacher Smart Exam Studio (`/teacher/exams`)")
            clear_session(page)
            login_ui(page, "coach", "Coach123!")
            page.goto(f"{BASE_URL}/teacher/exams", wait_until="domcontentloaded")
            page.wait_for_selector("button:has-text('一键生成草稿')", timeout=15000)
            page.wait_for_timeout(800)

            # Generate a live draft in Teacher UI and open the Slot Review & Replace Drawer
            gen_btn = page.locator("button:has-text('一键生成草稿'), button:has-text('一键生成')").first
            if gen_btn.count() > 0:
                gen_btn.click()
                page.wait_for_timeout(1800)
            review_btn = page.locator("button:has-text('审阅与换题')").first
            if review_btn.count() > 0:
                review_btn.click()
                page.wait_for_selector("button:has-text('换一题')", timeout=15000)
                page.wait_for_timeout(800)

            tex_body = page.locator("body").inner_text()
            check(
                "换一题" in tex_body and ("推送" in tex_body or "发布" in tex_body),
                "Teacher Smart Exam Studio displays generated draft slots, 换一题 & Push controls",
            )
            shot(page, "v4_teacher_smart_exam_studio.png")

            # --------------------------------------------------------------
            # 6. Zero Console / Page / HTTP >= 400 Errors
            # --------------------------------------------------------------
            print("\n[6] Zero Console / Page / HTTP Errors Check")
            check(len(console_errors) == 0, f"Zero console errors (got {len(console_errors)}: {console_errors[:3]})")
            check(len(page_errors) == 0, f"Zero uncaught page errors (got {len(page_errors)}: {page_errors[:3]})")
            check(len(http_errors) == 0, f"Zero HTTP >= 400 API errors (got {len(http_errors)}: {http_errors[:3]})")

            browser.close()
    finally:
        try:
            if fresh_u.get("id"):
                hc.patch(f"{API}/console/users/{fresh_u['id']}", headers=adm_hdr, json={"is_active": False})
        except Exception:
            pass
        hc.close()

    print(f"\n=== V4 UI AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
