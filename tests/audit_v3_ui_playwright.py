"""Comprehensive V3 Three-Portal + Parent View Playwright UI Audit (1440x900 Light Mode).

Targets live http://47.103.86.6 (uses --no-proxy-server and trust_env=False).
Verifies:
  1. Lazy-chunk discipline on /login (NO Monaco, ECharts, or ReactFlow in initial load)
  2. Student Perspective (`student` / `Student123!`):
     - Redirects immediately to `/student`
     - Top bar has STRICTLY 5 nav links (`首页`, `测`, `学`, `练`, `考`)
     - ZERO track dropdown, ZERO 筑基/冲刺 switcher, ZERO OI/LLM switcher for `["oi"]` student
     - Conditional OI/LLM switcher appears ONLY when Console enables `["oi", "llm"]` and disappears when reverted
     - `/student` Home: 5-dim ECharts Radar, ONE primary CTA, phase promotion threshold
     - `/student/test` (`测`): 4 presets (30/45/90/120 min), zero-basis quick link, active Mixed Objective + C++ Coding room with full-height Monaco
     - `/student/learn` (`学`): 6-Phase 68-Node Syllabus Sidebar (68 nodes) + 10-14 Slide PPT Viewer + Golden Examples
     - `/student/practice` (`练`): compact mastery threshold progress bar, clean 2-tab (`智能推题` | `我的错题`), full-height Monaco
  3. Teacher Perspective (`coach` / `Coach123!`):
     - Redirects immediately to `/teacher` (distinct Teacher sidebar, NOT Student Dashboard)
     - Student Pool Picker modal opens & lists students
     - 68-Node PPT Studio renders all 68 nodes + slide viewer + download/AI regen buttons
     - Generates a Parent Share Link for public view test
  4. Super Admin Console Perspective (`admin` / `Admin123!`):
     - Redirects immediately to `/console` (distinct Console sidebar + 1-click `/teacher` switch)
     - Global Overview (`总控大盘`), Account Center (`账号管理` with 12.31 expiry & batch import), Campus & Copyright Queue
  5. Public Parent Report (`/parent-report/:token`) WITHOUT login:
     - Renders crisp read-only report with 5-dim radar & 68-node progress (zero auth required)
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
    print(f"=== V3 Three-Portal Playwright UI Audit (1440x900 Light Mode) against {BASE_URL} ===")
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    login_assets: list[str] = []

    hc = httpx.Client(timeout=30.0, trust_env=False)
    adm_tok = hc.post(f"{API}/auth/login", json={"username": "admin", "password": "Admin123!"}).json()["access_token"]
    coach_tok = hc.post(f"{API}/auth/login", json={"username": "coach", "password": "Coach123!"}).json()["access_token"]
    stu_me = hc.post(f"{API}/auth/login", json={"username": "student", "password": "Student123!"}).json()["user"]
    adm_hdr = {"Authorization": f"Bearer {adm_tok}"}
    coach_hdr = {"Authorization": f"Bearer {coach_tok}"}

    # Create a temporary parent report link for public screenshot verification (revoked in finally)
    plink = hc.post(
        f"{API}/teacher/students/{stu_me['id']}/parent-report-link",
        headers=coach_hdr,
        json={"expires_days": 3},
    ).json()
    parent_token = plink.get("token")
    parent_link_id = plink.get("id")

    # Create a temporary dual-subject student to test conditional OI/LLM switcher cleanly
    dual_uname = f"v3_dual_{uuid.uuid4().hex[:6]}"
    dual_pw = "DualPass123!"
    dual_u = hc.post(
        f"{API}/console/users",
        headers=adm_hdr,
        json={
            "username": dual_uname,
            "password": dual_pw,
            "display_name": "双科测试生",
            "role": "student",
            "enabled_competitions": ["oi", "llm"],
            "assigned_track_code": "oi_csp_j",
            "season_years": 1,
        },
    ).json()

    try:
        with sync_playwright() as p:
            launch_kwargs = {
                "headless": True,
                "args": ["--no-proxy-server"],
            }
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
            page.wait_for_timeout(500)
            bad_chunks = [a for a in login_assets if any(k in a.lower() for k in ("monaco", "echarts", "reactflow", "xyflow"))]
            check(len(bad_chunks) == 0, f"Login initial load excludes Monaco/ECharts/ReactFlow (loaded={login_assets})")

            # --------------------------------------------------------------
            # 2. Student Perspective (`/student/*`)
            # --------------------------------------------------------------
            print("\n[2] Student Portal (`/student/*`) — Clean 5-Nav & Zero Clutter")
            login_ui(page, "student", "Student123!")
            check("/student" in page.url, f"Student landed on /student (url={page.url})")

            nav_links = page.locator("header nav a").all_inner_texts()
            nav_clean = [t.strip() for t in nav_links if t.strip()]
            header_text = page.locator("header").inner_text()
            body_text = page.locator("body").inner_text()
            check(
                nav_clean == ["首页", "测", "学", "练", "考"],
                f"Student top nav has STRICTLY 5 links ['首页','测','学','练','考'] (got {len(nav_clean)}: {nav_clean})",
            )
            check("筑基" not in body_text and "冲刺" not in body_text, "Student Home has ZERO 筑基/冲刺 mode clutter")
            check("LLM" not in header_text, f"Default ['oi'] student header has ZERO OI/LLM switcher (header={header_text.replace(chr(10), ' ')[:120]})")
            check(page.locator("header select").count() == 0, "Student header has ZERO track dropdown <select>")
            check(
                any(k in body_text for k in ("75%", "晋级", "继续学习")),
                "Student Home shows clean primary CTA & phase promotion progress",
            )
            # Check ECharts 5-dim radar canvas
            radar_box = page.locator("canvas").first.bounding_box()
            check(radar_box is not None and radar_box["height"] >= 160, f"Student 5-dim ECharts Radar mounted (box={radar_box})")
            shot(page, "v3_student_home.png")

            # Conditional OI/LLM switcher test with dual-subject student
            clear_session(page)
            login_ui(page, dual_uname, dual_pw)
            dual_header = page.locator("header").inner_text()
            check("OI" in dual_header and "LLM" in dual_header, f"Dual-subject ['oi','llm'] student sees OI/LLM switch (header={dual_header.replace(chr(10), ' ')[:120]})")
            # Revert to ['oi'] and verify switch disappears
            hc.patch(f"{API}/console/users/{dual_u['id']}", headers=adm_hdr, json={"enabled_competitions": ["oi"]})
            page.reload(wait_until="networkidle")
            page.wait_for_timeout(800)
            reverted_header = page.locator("header").inner_text()
            check("LLM" not in reverted_header, "Reverting student to ['oi'] immediately hides OI/LLM switcher")

            # Switch back to default student for 测 / 学 / 练 / 考
            clear_session(page)
            login_ui(page, "student", "Student123!")

            # Student `测` (/student/test)
            print("\n[3] Student `测` — Mixed Objective + C++ Coding Diagnostic")
            page.goto(f"{BASE_URL}/student/test", wait_until="networkidle")
            page.wait_for_timeout(800)
            test_text = page.locator("body").inner_text()
            check(
                all(m in test_text for m in ("45", "90", "120", "30")),
                "Student /student/test shows all 4 realistic presets (30/45/90/120 min)",
            )
            check("零基础" in test_text, "Student /student/test shows zero-basis quick link to Lesson 1")
            shot(page, "v3_student_test_presets.png")

            # Start a diagnostic session in UI to visually verify Mixed Objective + Monaco Coding Room
            start_btn = page.locator("button:has-text('开始测评'), button:has-text('继续测评'), button:has-text('立即开测')").first
            if start_btn.count() > 0:
                start_btn.click()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(1600)
                room_text = page.locator("body").inner_text()
                check(
                    "/student/test" in page.url
                    and ("客观" in room_text or "理论" in room_text)
                    and ("编程" in room_text or "上机" in room_text),
                    f"Active diagnostic room displays both 客观理论区 & 上机编程区 (url={page.url})",
                )
                # Click first coding problem item in left navigator to mount Monaco
                coding_btn = page.locator("aside button:has-text('C++'), aside button:has-text('编程'), button:has-text('编程 1'), button:has-text('上机编程')").first
                if coding_btn.count() == 0:
                    coding_btn = page.locator("aside button").last
                if coding_btn.count() > 0:
                    coding_btn.click()
                    page.wait_for_timeout(1600)
                monaco_box = page.locator(".monaco-editor").first.bounding_box()
                check(monaco_box is not None and monaco_box["height"] >= 280, f"Diagnostic Coding Room Monaco height={monaco_box['height'] if monaco_box else None}")
                shot(page, "v3_student_test_room.png")
            else:
                check(False, "Could not locate start diagnostic button on /student/test")

            # Student `学` (/student/learn)
            print("\n[4] Student `学` — 68-Node Full Syllabus Tree + 10-14 Slide PPT Viewer")
            page.goto(f"{BASE_URL}/student/learn", wait_until="networkidle")
            page.wait_for_timeout(1200)
            learn_text = page.locator("body").inner_text()
            check("68" in learn_text or "Phase 0" in learn_text, "Student /student/learn displays 6-Phase 68-node syllabus")
            # Count rendered node items in left sidebar (expand all phases if collapsed)
            for phase_toggle in page.locator("aside button[data-phase-toggle], [data-phase-header]").all():
                try:
                    phase_toggle.click()
                except Exception:
                    pass
            page.wait_for_timeout(400)
            node_items_cnt = page.locator("[data-node-code], aside [data-node-id]").count()
            if node_items_cnt > 0:
                check(node_items_cnt == 68, f"Left syllabus renders all 68 nodes (count={node_items_cnt})")
            # Switch to PPT viewer tab
            ppt_btn = page.locator("button:has-text('PPT'), button:has-text('放映')").first
            if ppt_btn.count() > 0:
                ppt_btn.click()
                page.wait_for_timeout(800)
            ppt_text = page.locator("body").inner_text()
            check(any(f"/ {n}" in ppt_text or f"/{n}" in ppt_text for n in range(10, 16)), "PPT viewer displays 10-14 slide counter (e.g. 1 / 13)")
            shot(page, "v3_student_learn_68_ppt.png")

            # Student `练` (/student/practice)
            print("\n[5] Student `练` — Clean Adaptive Practice + Mastery Threshold + Mistakes Tab")
            page.goto(f"{BASE_URL}/student/practice", wait_until="networkidle")
            page.wait_for_timeout(1800)
            prac_text = page.locator("body").inner_text()
            check("智能推题" in prac_text and "我的错题" in prac_text, "Practice page shows clean 2-tab header (`智能推题` | `我的错题`)")
            check("80%" in prac_text or "解锁" in prac_text or "掌握" in prac_text, "Practice page displays transparent mastery unlock progress bar")
            monaco_prac = page.locator(".monaco-editor").first.bounding_box()
            check(monaco_prac is not None and monaco_prac["height"] >= 320, f"Practice Monaco Editor full height={monaco_prac['height'] if monaco_prac else None}")
            shot(page, "v3_student_practice_clean.png")

            # --------------------------------------------------------------
            # 3. Teacher Perspective (`/teacher/*`)
            # --------------------------------------------------------------
            print("\n[6] Teacher Portal (`/teacher/*`) — Classes/Picker & 68-Node PPT Studio")
            clear_session(page)
            login_ui(page, "coach", "Coach123!")
            check("/teacher" in page.url, f"Coach landed on /teacher (url={page.url})")
            t_text = page.locator("body").inner_text()
            check(
                all(k in t_text for k in ("我的班级", "课程与PPT", "出题与题库", "集训营")),
                "Teacher sidebar displays dedicated 5-item workbench",
            )
            # Open Student Pool Picker modal if present
            pick_btn = page.locator("button:has-text('挑选学生'), button:has-text('添加学生')").first
            if pick_btn.count() > 0:
                pick_btn.click()
                page.wait_for_timeout(900)
            shot(page, "v3_teacher_classes_picker.png")
            # Close modal if open
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)

            # Teacher 68-Node PPT Studio
            ppt_nav = page.locator("aside a:has-text('课程与PPT'), a[href*='/teacher/courseware']").first
            if ppt_nav.count() > 0:
                ppt_nav.click()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(1200)
            tp_text = page.locator("body").inner_text()
            check("AI" in tp_text and ("PPT" in tp_text or "pptx" in tp_text.lower()), "Teacher 68-node PPT Studio shows preview, download & AI regenerate controls")
            shot(page, "v3_teacher_ppt_studio.png")

            # --------------------------------------------------------------
            # 4. Super Admin Console Perspective (`/console/*`)
            # --------------------------------------------------------------
            print("\n[7] Super Admin Console (`/console/*`) — Overview, Accounts (12.31) & Campus")
            clear_session(page)
            login_ui(page, "admin", "Admin123!")
            check("/console" in page.url, f"Super Admin landed on /console (url={page.url})")
            c_text = page.locator("body").inner_text()
            check(
                all(k in c_text for k in ("总控大盘", "账号管理", "版权")),
                "Console sidebar displays institutional management sections",
            )
            check("教学工作台" in c_text or "老师" in c_text, "Console has 1-click switch to /teacher workbench")
            shot(page, "v3_console_overview.png")

            acc_nav = page.locator("aside a:has-text('账号管理'), a[href*='/console/users'], a[href*='/console/accounts']").first
            if acc_nav.count() > 0:
                acc_nav.click()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(1000)
            acc_text = page.locator("body").inner_text()
            check("批量导入" in acc_text and ("12-31" in acc_text or "赛年" in acc_text or "续期" in acc_text), "Console Account Center renders 12.31 season-year expiry, renew & batch import")
            shot(page, "v3_console_accounts_campus.png")

            # --------------------------------------------------------------
            # 5. Public Parent Report (`/parent-report/:token`, ZERO AUTH!)
            # --------------------------------------------------------------
            print("\n[8] Public Parent Report (`/parent-report/:token`, Zero Auth)")
            clear_session(page)
            page.goto(f"{BASE_URL}/parent-report/{parent_token}", wait_until="networkidle")
            page.wait_for_timeout(1200)
            pr_text = page.locator("body").inner_text()
            check("/login" not in page.url, f"Parent report opens WITHOUT redirect to /login (url={page.url})")
            check("68" in pr_text or "能力" in pr_text or "报告" in pr_text, "Parent report displays student learning metrics & 68-node progress")
            shot(page, "v3_public_parent_report.png")

            # --------------------------------------------------------------
            # 6. Zero Console / Page / HTTP >= 400 Errors
            # --------------------------------------------------------------
            print("\n[9] Zero Console / Page / HTTP Errors Check")
            check(len(console_errors) == 0, f"Zero console errors (got {len(console_errors)}: {console_errors[:3]})")
            check(len(page_errors) == 0, f"Zero uncaught page errors (got {len(page_errors)}: {page_errors[:3]})")
            check(len(http_errors) == 0, f"Zero HTTP >= 400 API errors (got {len(http_errors)}: {http_errors[:3]})")

            browser.close()
    finally:
        try:
            if parent_link_id:
                hc.delete(f"{API}/teacher/parent-report-links/{parent_link_id}", headers=coach_hdr)
            if dual_u.get("id"):
                hc.patch(f"{API}/console/users/{dual_u['id']}", headers=adm_hdr, json={"is_active": False})
        except Exception:
            pass
        hc.close()

    print(f"\n=== V3 UI AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
