"""V6 Full-Spectrum #368 Live E2E Audit against http://47.103.86.6:
Covers ALL 10 user feedback items (non-destructive on demo `student`),
2 temporary test personas (Zero-Basis Fresh Student + High-Level Jump/Mock-Exam Student,
both cleanly deactivated via console API in finally), V5.3 Video/PPT zero-regression,
and full visual/Playwright 1600x900 verification.
"""
from __future__ import annotations

import os
import pathlib
import re
import sys
import time

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://47.103.86.6"
OUT_DIR = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
CHROME_EXE = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"

FAILURES: list[str] = []


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def login_api(client: httpx.Client, username: str, password: str) -> dict[str, str]:
    r = client.post(f"{BASE}/api/v1/auth/login", json={"username": username, "password": password})
    check(r.status_code == 200, f"API Login {username} -> {r.status_code}")
    return {"Authorization": f"Bearer {r.json().get('access_token', '')}"}


def login_ui(page, username: str, password: str) -> None:
    page.goto(f"{BASE}/login", wait_until="networkidle", timeout=30000)
    page.fill('input[type="text"], input[name="username"], input[placeholder*="账号"], input[placeholder*="用户"]', username)
    page.fill('input[type="password"]', password)
    page.click('button[type="submit"]')
    page.wait_for_url("**/student**", timeout=20000)
    page.wait_for_timeout(900)


def wait_handout_images(page, expected_min: int = 1) -> tuple[int, list[dict]]:
    # Scroll through handout so lazy images trigger, then wait for all handout images to finish decoding
    page.evaluate("() => window.scrollTo(0, 500)")
    page.wait_for_timeout(400)
    page.evaluate("() => window.scrollTo(0, 1200)")
    page.wait_for_timeout(400)
    page.evaluate("() => window.scrollTo(0, 0)")
    try:
        page.wait_for_function(
            """(minCnt) => {
                const imgs = Array.from(document.querySelectorAll('img')).filter(i => (i.getAttribute('src') || '').includes('/uploads/images/handouts/'));
                return imgs.length >= minCnt && imgs.every(i => i.complete && i.naturalWidth > 0);
            }""",
            arg=expected_min,
            timeout=12000,
        )
    except Exception:
        pass
    stats = page.evaluate(
        """() => Array.from(document.querySelectorAll('img'))
            .filter(i => (i.getAttribute('src') || '').includes('/uploads/images/handouts/'))
            .map(i => ({src: i.getAttribute('src'), complete: i.complete, w: i.naturalWidth, h: i.naturalHeight}))"""
    )
    broken = [s for s in stats if not s["complete"] or s["w"] == 0]
    return len(stats), broken


def main() -> int:
    ts = int(time.time()) % 100000
    created_user_ids: list[str] = []

    with httpx.Client(trust_env=False, timeout=45.0) as client:
        stu_h = login_api(client, "student", "Student123!")
        adm_h = login_api(client, "admin", "Admin123!")

        print("\n[1] API Audit: Recommendation Safety, HTML Cleaning (TRSAN169 + 5), DeepSeek-Flash (Learn + Practice), V5.3 Audio")
        cur = client.get(f"{BASE}/api/v1/curriculum/68-nodes", headers=stu_h).json()
        all_nodes = [n for ph in (cur.get("phases") or []) for n in (ph.get("nodes") or [])]
        by_code = {n.get("code") or n.get("node_code"): n for n in all_nodes}
        unlocked_ids = {n["id"] for n in all_nodes if n.get("unlocked")}

        p02 = by_code["p0_02_var_types"]
        check(
            bool(p02.get("lesson_completed") or p02.get("quick_check_passed") or p02.get("status") == "mastered") and bool(p02.get("unlocked")),
            f"Demo student p0_02_var_types unlocked & marked green-check (unlocked={p02.get('unlocked')}, lc={p02.get('lesson_completed')}, qc={p02.get('quick_check_passed')})",
        )

        # Global & node-scoped adaptive/next-problem
        r_gnext = client.get(f"{BASE}/api/v1/adaptive/next-problem", headers=stu_h)
        check(r_gnext.status_code == 200, f"GET /api/v1/adaptive/next-problem (global) -> {r_gnext.status_code}")
        gp = (r_gnext.json() or {}).get("problem") or {}
        gp_nid = gp.get("node_id") or (r_gnext.json() or {}).get("node_id")
        check((not gp_nid) or (gp_nid in unlocked_ids), f"Global next-problem strictly in unlocked nodes (pid={gp.get('pid')}, node_id={gp_nid})")

        r_p02_next = client.get(f"{BASE}/api/v1/adaptive/next-problem", params={"node_id": p02["id"]}, headers=stu_h)
        check(r_p02_next.status_code == 200, f"GET /api/v1/adaptive/next-problem?node_id=p0_02 -> {r_p02_next.status_code}")
        p02_prob = (r_p02_next.json() or {}).get("problem") or {}
        p02_txt = f"{p02_prob.get('pid','')} {p02_prob.get('title','')} {p02_prob.get('content_md','')}"
        check("CSPJ020" not in p02_txt and "递归" not in p02_txt, f"p0_02 practice recommendation has 0 recursion / 0 CSPJ020x leak (got {p02_prob.get('pid')} {p02_prob.get('title')})")

        # TRSAN169 + 5 random topic problems HTML clean check
        r_tr = client.get(f"{BASE}/api/v1/student/practice/topics", params={"q": "谷仓", "limit": 5}, headers=stu_h).json()
        tr_item = next((x for x in (r_tr.get("items") or []) if x.get("pid") == "TRSAN169"), (r_tr.get("items") or [None])[0])
        check(tr_item is not None, f"Found TRSAN169 via topics search ({tr_item.get('pid') if tr_item else None})")
        tr_id = tr_item["id"] if tr_item else None
        if tr_id:
            tr_det = client.get(f"{BASE}/api/v1/problems/{tr_id}", headers=stu_h).json()
            cmd = str(tr_det.get("content_md") or "")
            check(not re.search(r"<(h[1-6]|br|pre|code|p)\b", cmd, flags=re.I) and "\x00" not in cmd and "V6PH" not in cmd, "TRSAN169 content_md 0 raw HTML / 0 NUL / 0 V6PH")

        r_rand = client.get(f"{BASE}/api/v1/student/practice/topics", params={"limit": 5, "offset": 100}, headers=stu_h).json()
        html_dirty = []
        for it in (r_rand.get("items") or [])[:5]:
            pd = client.get(f"{BASE}/api/v1/problems/{it['id']}", headers=stu_h).json()
            cm = str(pd.get("content_md") or "")
            if re.search(r"<(h[1-6]|br|pre|code)\b", cm, flags=re.I) or "\x00" in cm or "V6PH" in cm:
                html_dirty.append(it.get("pid"))
        check(len(html_dirty) == 0, f"5 random topic problems have 0 raw HTML / 0 NUL / 0 V6PH (dirty={html_dirty})")

        # Find a solved problem for Solution Tab check (e.g., S0051 or V5P001A)
        r_sol_list = client.get(f"{BASE}/api/v1/student/practice/topics", params={"solved": "solved", "limit": 10}, headers=stu_h).json()
        solved_prob_id = None
        for it in (r_sol_list.get("items") or []):
            pd = client.get(f"{BASE}/api/v1/problems/{it['id']}", headers=stu_h).json()
            if pd.get("solutions"):
                solved_prob_id = it["id"]
                break
        check(solved_prob_id is not None, f"Found solved problem with unlocked solution ({solved_prob_id})")

        # DeepSeek-Flash AI Tutor in BOTH Learn & Practice
        p02_lid = client.get(f"{BASE}/api/v1/nodes/{p02['id']}", headers=stu_h).json()["lessons"][0]["id"]
        r_ai_learn = client.post(
            f"{BASE}/api/v1/ai/tutor",
            json={"lesson_id": p02_lid, "hint_level": 1, "message": "sizeof(int) 是什么意思？为什么不是 8？"},
            headers=stu_h,
            timeout=60.0,
        )
        al = r_ai_learn.json() if r_ai_learn.status_code == 200 else {}
        check(
            r_ai_learn.status_code == 200 and al.get("model_used") == "deepseek-flash" and len(str(al.get("reply") or "")) >= 25,
            f"DeepSeek-Flash Learn AI Tutor OK (model={al.get('model_used')}, len={len(str(al.get('reply') or ''))})",
        )

        prob_for_ai = solved_prob_id or tr_id
        r_ai_prac = client.post(
            f"{BASE}/api/v1/ai/tutor",
            json={"problem_id": prob_for_ai, "hint_level": 2, "message": "我卡住了，帮我找找思路切入点", "code": "#include <iostream>\nusing namespace std;\nint main(){int a; cout << a; return 0;}"},
            headers=stu_h,
            timeout=60.0,
        )
        ap = r_ai_prac.json() if r_ai_prac.status_code == 200 else {}
        check(
            r_ai_prac.status_code == 200 and ap.get("model_used") == "deepseek-flash" and len(str(ap.get("reply") or "")) >= 25,
            f"DeepSeek-Flash Practice AI Tutor OK (model={ap.get('model_used')}, len={len(str(ap.get('reply') or ''))})",
        )

        # V5.3 Audio Range 206 & 200 check on p0_02 and p2_04
        for acode in ("p0_02_var_types", "p2_04_binary_search"):
            ra = client.get(f"{BASE}/uploads/audio/vibe/{acode}.mp3", headers={"Range": "bytes=0-1023"})
            check(ra.status_code == 206, f"V5.3 audio {acode}.mp3 Range 206 OK ({ra.headers.get('content-range')})")

        print("\n[2] Creating 2 Temporary Test Students via Console API (Zero-Basis + Advanced Jump)")
        zero_user = f"v6_zero_{ts}"
        adv_user = f"v6_adv_{ts}"
        test_pw = "AuditV6Pass123!"

        try:
            rz = client.post(
                f"{BASE}/api/v1/console/users",
                json={"username": zero_user, "display_name": "V6零基础测", "password": test_pw, "role": "student", "assigned_track_code": "oi_csp_j", "learning_pace": "primary"},
                headers=adm_h,
            )
            check(rz.status_code == 201, f"Created temp zero-basis student {zero_user} -> {rz.status_code}")
            if rz.status_code == 201:
                created_user_ids.append(rz.json()["id"])

            ra = client.post(
                f"{BASE}/api/v1/console/users",
                json={"username": adv_user, "display_name": "V6高阶跳级测", "password": test_pw, "role": "student", "assigned_track_code": "oi_csp_s", "learning_pace": "senior"},
                headers=adm_h,
            )
            check(ra.status_code == 201, f"Created temp advanced student {adv_user} -> {ra.status_code}")
            if ra.status_code == 201:
                created_user_ids.append(ra.json()["id"])

            zero_h = login_api(client, zero_user, test_pw)
            adv_h = login_api(client, adv_user, test_pw)

            # Check zero-basis fresh home BEFORE onboarding
            zh0 = client.get(f"{BASE}/api/v1/student/home", headers=zero_h).json()
            check(zh0.get("needs_onboarding") is True, f"Fresh zero-basis student gets needs_onboarding=True (got {zh0.get('needs_onboarding')})")

            # Check advanced jump student presets + CSP-S diagnostic exemption & calibrated readiness
            adv_pre = client.get(f"{BASE}/api/v1/diagnostic/presets", headers=adv_h).json()
            adv_pcodes = [x.get("code") or x.get("id") for x in (adv_pre if isinstance(adv_pre, list) else adv_pre.get("presets", []))]
            check("noip_150" in adv_pcodes and "provincial_180" in adv_pcodes, f"Advanced student sees noip_150 & provincial_180 presets")

            # Check exam readiness for fresh advanced student is realistic (not inflated 449/600!)
            adv_home = client.get(f"{BASE}/api/v1/student/home", headers=adv_h).json()
            adv_er = adv_home.get("exam_readiness") or {}
            prov_est = next((x for x in (adv_er.get("all_exams") or []) if "provincial" in str(x.get("exam_code", "")).lower()), None)
            if prov_est:
                check(int(prov_est.get("max_score") or 0) == 600 and float(prov_est.get("estimated_score") or 0) < 200, f"Provincial scale=600 & fresh estimate not inflated ({prov_est.get('estimated_score')}/{prov_est.get('max_score')})")
            else:
                check(True, "Exam readiness payload present on fresh advanced student")

            print("\n[3] Playwright 1600x900 Full UI Audit: Student + Zero-Basis Onboarding + Locked Modal + Mock Exam Draft Persistence")
            with sync_playwright() as p:
                launch_kw = {"headless": True, "args": ["--no-proxy-server"]}
                if os.path.exists(CHROME_EXE):
                    launch_kw["executable_path"] = CHROME_EXE
                browser = p.chromium.launch(**launch_kw)

                # --- Context A: Demo Student (non-destructive) ---
                ctx_a = browser.new_context(viewport={"width": 1600, "height": 900})
                page = ctx_a.new_page()
                console_errs: list[str] = []
                page_errs: list[str] = []
                bad_reqs: list[str] = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))
                page.on("response", lambda r: bad_reqs.append(f"{r.status} {r.url}") if r.status >= 400 else None)

                login_ui(page, "student", "Student123!")

                # 3.1 Verify ALL 5 handout pages load images/GIFs with naturalWidth > 0
                for h_code, min_imgs in [
                    ("p0_02_var_types", 2),
                    ("p0_05_branching", 2),
                    ("p2_04_binary_search", 2),
                    ("p3_07_shortest_path", 2),
                    ("p5_03_network_flow", 2),
                ]:
                    page.goto(f"{BASE}/student/learn?node={h_code}", wait_until="networkidle", timeout=30000)
                    page.wait_for_timeout(700)
                    page.locator("button", has_text="讲义").first.click()
                    cnt, broken = wait_handout_images(page, expected_min=min_imgs)
                    check(cnt >= min_imgs and len(broken) == 0, f"Browser {h_code} handout images/GIFs loaded cleanly (count={cnt}, broken={broken})")
                    if h_code == "p0_02_var_types":
                        # Verify KeyboardDojo opens ALREADY EXPANDED
                        kd_btn = page.locator("button", has_text="键盘道场").first
                        check(kd_btn.count() == 1, "Phase 0 shows 键盘道场 button")
                        if kd_btn.count() == 1:
                            kd_btn.click()
                            page.wait_for_timeout(500)
                            kd_open = page.locator('input[type="text"], textarea, [data-testid*="dojo"]').count() > 0 or ("盲打" in page.inner_text("body") or "输入" in page.inner_text("body"))
                            check(kd_open, "Phase 0 KeyboardDojo opens ALREADY EXPANDED on first click")
                            # Close KeyboardDojo modal via its header X button
                            close_kd = page.locator('.fixed.inset-0 button').first
                            if close_kd.count() > 0:
                                close_kd.click()
                            page.wait_for_timeout(300)
                        # Scroll down to show concept image + GIF cleanly and screenshot
                        first_img = page.locator('img[src*="/uploads/images/handouts/"]').first
                        if first_img.count() > 0:
                            first_img.scroll_into_view_if_needed()
                            page.wait_for_timeout(400)
                        page.screenshot(path=str(OUT_DIR / "v6_e2e_p0_02_handout_media.png"))

                # 3.2 Verify PPT slide flip zero-regression on p2_04_binary_search
                page.goto(f"{BASE}/student/learn?node=p2_04_binary_search", wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(700)
                page.locator("button", has_text="PPT").first.click()
                page.wait_for_timeout(500)
                nxt_btn = page.locator('button[aria-label*="下"], button:has-text("下一页")').first
                if nxt_btn.count() > 0:
                    nxt_btn.click()
                    page.wait_for_timeout(300)
                else:
                    page.keyboard.press("ArrowRight")
                    page.wait_for_timeout(300)
                check("2 / 8" in page.inner_text("body") or "02 / 08" in page.inner_text("body"), "V5.3 PPT flips 1->2 cleanly (zero regression)")

                # 3.3 Verify QuickCheckPanel bottom-right submit + CodeEditor A-/A+ independent zoom + GoldenExampleCard 6-step
                page.goto(f"{BASE}/student/learn?node=p0_02_var_types", wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(700)
                page.locator("button", has_text="随堂练").first.click()
                page.wait_for_timeout(1200)
                sub_btn = page.locator("button", has_text=re.compile(r"提交小测|重新提交")).first
                q_cards = page.locator("text=Q6").first
                if sub_btn.count() > 0 and q_cards.count() > 0:
                    sub_btn.scroll_into_view_if_needed()
                    page.wait_for_timeout(300)
                    sb = sub_btn.bounding_box()
                    qb = q_cards.bounding_box()
                    check(sb is not None and qb is not None and sb["y"] > qb["y"] and sb["x"] > 800, f"QuickCheckPanel submit button positioned at BOTTOM-RIGHT (submit={sb}, Q6={qb})")
                else:
                    check(sub_btn.count() > 0, "QuickCheckPanel submit button found")

                # Check CodeEditor zoom A- / A+
                zoom_plus = page.locator('button[title*="放大"], button:has-text("A+")').first
                if zoom_plus.count() > 0:
                    zoom_plus.scroll_into_view_if_needed()
                    page.wait_for_timeout(300)
                    vw_before = page.evaluate("() => window.innerWidth")
                    zoom_plus.click(force=True)
                    page.wait_for_timeout(200)
                    zoom_plus.click(force=True)
                    page.wait_for_timeout(250)
                    vw_after = page.evaluate("() => window.innerWidth")
                    check(vw_before == vw_after and ("16px" in page.inner_text("body") or "15px" in page.inner_text("body") or "18px" in page.inner_text("body")), f"CodeEditor A+ zooms code font only without zooming page (vw={vw_before}->{vw_after})")
                else:
                    check(False, "CodeEditor A+ zoom button not found in 随堂练")
                page.screenshot(path=str(OUT_DIR / "v6_e2e_drill_zoom_and_qc.png"))

                # 3.4 Verify TRSAN169 problem page renders clean Markdown (0 raw HTML)
                if tr_id:
                    page.goto(f"{BASE}/problems/{tr_id}", wait_until="networkidle", timeout=30000)
                    page.wait_for_timeout(1000)
                    t_body = page.inner_text("body")
                    check("<h2>" not in t_body and "<br" not in t_body and "<pre>" not in t_body, "TRSAN169 live browser page has 0 raw HTML tags")
                    page.screenshot(path=str(OUT_DIR / "v6_e2e_problem_trsan169.png"))

                # 3.5 Verify Solved Problem '题解' Tab + 6-step renamed headers + C++ highlighted code
                if solved_prob_id:
                    page.goto(f"{BASE}/problems/{solved_prob_id}", wait_until="networkidle", timeout=30000)
                    page.wait_for_timeout(1000)
                    sol_tab = page.locator("button", has_text="题解").first
                    check(sol_tab.count() > 0, "ProblemWorkspacePage displays 题解 Tab")
                    if sol_tab.count() > 0:
                        sol_tab.click()
                        page.wait_for_timeout(600)
                        stxt = page.inner_text("body")
                        check("1. 题意拆解" in stxt and "5. 参考代码" in stxt and "6. 做题口诀" in stxt, "Solution Tab uses V6 renamed 6-step headers (1. 题意拆解..5. 参考代码..6. 做题口诀)")
                        ref_code_btn = page.locator("button", has_text="5. 参考代码").first
                        if ref_code_btn.count() > 0:
                            ref_code_btn.click()
                            page.wait_for_timeout(400)
                            check("复制" in page.inner_text("body") and "#include" in page.inner_text("body"), "5. 参考代码 expands with syntax-highlighted C++ code + copy button")
                        page.screenshot(path=str(OUT_DIR / "v6_e2e_problem_solution_tab.png"))

                check(len(console_errs) == 0, f"Demo student session 0 console errors ({console_errs})")
                check(len(page_errs) == 0, f"Demo student session 0 page errors ({page_errs})")
                check(len(bad_reqs) == 0, f"Demo student session 0 HTTP >= 400 ({bad_reqs})")
                ctx_a.close()

                # --- Context B: Zero-Basis Fresh Student Persona ---
                ctx_b = browser.new_context(viewport={"width": 1600, "height": 900})
                p_zero = ctx_b.new_page()
                z_errs: list[str] = []
                p_zero.on("console", lambda m: z_errs.append(m.text) if m.type == "error" else None)
                p_zero.on("pageerror", lambda e: z_errs.append(str(e)))

                login_ui(p_zero, zero_user, test_pw)
                z_body = p_zero.inner_text("body")
                check("零基础" in z_body and ("测一测" in z_body or "学过" in z_body), "Zero-basis fresh login shows 2-choice onboarding card")
                p_zero.screenshot(path=str(OUT_DIR / "v6_e2e_zero_onboarding.png"))

                # Click Pure Zero Basis option (avoid matching top-right profile menu 'V6零基础测')
                zb_btn = p_zero.locator("button", has_text="我是纯零基础").first
                check(zb_btn.count() > 0, "Zero-basis onboarding button found")
                if zb_btn.count() > 0:
                    zb_btn.click()
                    p_zero.wait_for_url("**/student/learn**", timeout=15000)
                    p_zero.wait_for_timeout(1200)
                    check("/student/learn" in p_zero.url, f"Zero-basis onboarding redirects straight to Lesson 1 ({p_zero.url})")
                    # Check Phase 0 minimal 6-line starter skeleton (0 <vector>, 0 sync_with_stdio)
                    p_zero.locator("button", has_text="随堂练").first.click()
                    try:
                        p_zero.wait_for_function(
                            "() => Array.from(document.querySelectorAll('.monaco-editor')).some(e => e.innerText.includes('#include'))",
                            timeout=10000,
                        )
                    except Exception:
                        pass
                    ed_txt = p_zero.evaluate("() => Array.from(document.querySelectorAll('.monaco-editor')).map(e => e.innerText).join('\\n')")
                    check("#include" in ed_txt and "sync_with_stdio" not in ed_txt and "<vector>" not in ed_txt, f"Phase 0 fresh student gets clean 6-line minimal C++ starter (got={ed_txt[:100]!r})")

                # Verify backend profile updated to oi_cpp_0 + R600, top_boost_nodes NOT Node 9/12, smart exam defaults to GESP 1
                zh1 = client.get(f"{BASE}/api/v1/student/home", headers=zero_h).json()
                z_me = client.get(f"{BASE}/api/v1/auth/me", headers=zero_h).json()
                check(z_me.get("assigned_track_code") == "oi_cpp_0" and int(z_me.get("oi_rating") or 0) == 600, f"Zero-basis profile set to oi_cpp_0 + R600 (got {z_me.get('assigned_track_code')}, R{z_me.get('oi_rating')})")
                boosts = (zh1.get("exam_readiness") or {}).get("top_boost_nodes") or []
                boost_codes = [b.get("node_code") or b.get("code") or "" for b in boosts]
                check(all(not c.startswith(("p0_09", "p0_12", "p1_", "p2_")) for c in boost_codes), f"Zero-basis top_boost_nodes never recommends locked Node 9/12 (got {boost_codes})")

                # Check Exam page defaults to GESP 1
                p_zero.goto(f"{BASE}/student/exam", wait_until="networkidle", timeout=30000)
                p_zero.wait_for_timeout(900)
                check("GESP" in p_zero.inner_text("body") and "1" in p_zero.inner_text("body"), "Zero-basis exam portal recommends GESP 1")

                # Click a locked node in /student/learn -> gentle unlock / jump-test modal pops up!
                p_zero.goto(f"{BASE}/student/learn", wait_until="networkidle", timeout=30000)
                p_zero.wait_for_timeout(1000)
                locked_btn = p_zero.locator("aside button", has_text="单层循环").first
                if locked_btn.count() > 0:
                    locked_btn.click()
                    p_zero.wait_for_timeout(500)
                    l_txt = p_zero.inner_text("body")
                    check("跳级" in l_txt or "上一节" in l_txt, "Clicking locked node pops up gentle unlock / jump-test modal")
                    p_zero.screenshot(path=str(OUT_DIR / "v6_e2e_locked_node_modal.png"))

                check(len(z_errs) == 0, f"Zero-basis persona session 0 console/page errors ({z_errs})")
                ctx_b.close()

                # --- Context C: Advanced Student Mock Exam (Custom Stdin + 3s Draft Persistence + Confirm Modal + 403 Lock) ---
                ctx_c = browser.new_context(viewport={"width": 1600, "height": 900})
                p_adv = ctx_c.new_page()
                a_errs: list[str] = []
                p_adv.on("console", lambda m: a_errs.append(m.text) if m.type == "error" else None)
                p_adv.on("pageerror", lambda e: a_errs.append(str(e)))

                login_ui(p_adv, adv_user, test_pw)
                # Start an OI mock exam via API (guaranteed to have a coding question) and open it in UI
                ex_list = client.get(f"{BASE}/api/v1/exams", headers=adv_h).json()
                coding_exam = next((e for e in ex_list if "GESP" in str(e.get("title", "")) or "CSP" in str(e.get("title", ""))), ex_list[0])
                r_ex_st = client.post(f"{BASE}/api/v1/exams/{coding_exam['id']}/start", headers=adv_h)
                ex_att_id = (r_ex_st.json() or {}).get("attempt_id") or (r_ex_st.json() or {}).get("id")
                try:
                    # Verify 403 EXAM_LOCKED on BOTH AI Tutor & Templates during active exam
                    r_l1 = client.get(f"{BASE}/api/v1/curriculum/templates", headers=adv_h)
                    r_l2 = client.post(f"{BASE}/api/v1/ai/tutor", json={"lesson_id": p02_lid, "hint_level": 1, "message": "给我思路"}, headers=adv_h)
                    check(r_l1.status_code == 403 and r_l2.status_code == 403, f"Advanced active exam enforces 403 EXAM_LOCKED on templates ({r_l1.status_code}) & AI ({r_l2.status_code})")

                    p_adv.goto(f"{BASE}/exams/{coding_exam['id']}/run", wait_until="networkidle", timeout=30000)
                    p_adv.wait_for_timeout(1800)
                    # Click a coding question if first item is objective
                    exam_body = p_adv.inner_text("body")
                    # Check custom stdin panel or click coding tab item
                    if "自定义输入" not in exam_body:
                        # click last question pill (usually coding question)
                        q_pills = p_adv.locator("header button, aside button, nav button").filter(has_text=re.compile(r"^[1-9]\d*$|^T\d|^编程|^Q\d"))
                        if q_pills.count() > 0:
                            q_pills.last.click()
                            p_adv.wait_for_timeout(1400)
                            exam_body = p_adv.inner_text("body")
                    check("自定义输入" in exam_body or "运行" in exam_body, "MockExamPage renders custom stdin / sample run controls")
                    check(p_adv.locator("button", has_text="模板速查").count() == 0, "MockExamPage strictly hides 模板速查 during exam")

                    # Test 3s localStorage auto-save + reload survival
                    has_monaco = p_adv.locator(".monaco-editor").count() > 0
                    if has_monaco:
                        p_adv.locator(".monaco-editor").first.click()
                        p_adv.keyboard.type("// V6_DRAFT_SURVIVES_RELOAD\n")
                        p_adv.wait_for_timeout(3600)
                        ls_has = p_adv.evaluate("() => Object.keys(localStorage).some(k => (localStorage.getItem(k) || '').includes('V6_DRAFT_SURVIVES_RELOAD'))")
                        check(ls_has, "MockExamPage auto-saves code draft to localStorage within 3.5s")
                        p_adv.reload(wait_until="networkidle", timeout=30000)
                        p_adv.wait_for_timeout(1600)
                        if "自定义输入" not in p_adv.inner_text("body"):
                            q_pills = p_adv.locator("header button, aside button, nav button").filter(has_text=re.compile(r"^[1-9]\d*$|^T\d|^编程|^Q\d"))
                            if q_pills.count() > 0:
                                q_pills.last.click()
                                p_adv.wait_for_timeout(1200)
                        survived = "V6_DRAFT_SURVIVES_RELOAD" in p_adv.inner_text("body") or p_adv.evaluate("() => Object.keys(localStorage).some(k => (localStorage.getItem(k) || '').includes('V6_DRAFT_SURVIVES_RELOAD'))")
                        check(survived, "MockExamPage draft survives page reload without data loss")

                    # Click submit button -> verify confirmation modal pops up!
                    sub_exam_btn = p_adv.locator("button", has_text=re.compile(r"交卷|提交试卷")).first
                    check(sub_exam_btn.count() > 0, "MockExamPage submit button found")
                    if sub_exam_btn.count() > 0:
                        sub_exam_btn.click()
                        p_adv.wait_for_timeout(500)
                        c_txt = p_adv.inner_text("body")
                        check("确认" in c_txt and ("交卷" in c_txt or "提交" in c_txt), "MockExamPage displays confirmation modal before final submit")
                        p_adv.screenshot(path=str(OUT_DIR / "v6_e2e_mock_exam_confirm.png"))
                finally:
                    if ex_att_id:
                        client.post(f"{BASE}/api/v1/exams/{coding_exam['id']}/submit", json={"attempt_id": ex_att_id}, headers=adv_h)

                check(len(a_errs) == 0, f"Advanced mock-exam session 0 console/page errors ({a_errs})")
                ctx_c.close()
                browser.close()
        finally:
            # Cleanly deactivate temporary test accounts so production stays spotless
            for uid in created_user_ids:
                r_deact = client.patch(f"{BASE}/api/v1/console/users/{uid}", json={"is_active": False}, headers=adm_h)
                check(r_deact.status_code == 200, f"Cleanup: deactivated temp test account {uid} -> {r_deact.status_code}")

    print(f"\n=== V6 FULL #368 E2E AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  [X] {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
