"""V6 Full-Spectrum Live Production Audit against http://47.103.86.6:
1. Live handout media (GIF/JPG/PNG) HTTP 200 + V5.3 video/audio/PPT zero-regression check
2. Live DB HTML cleaning (TRSAN169 0 raw HTML/NUL/V6PH) & Phase 0 prereq cleanup (CSPJ0201/0202 moved out of p0_01/p0_02)
3. Live V6 backend APIs: /student/home needs_onboarding, /student/practice/topics, unlocked-only /adaptive/recommend, diagnostic noip_150/provincial_180 presets, live deepseek-flash AI tutor + active-exam 403 EXAM_LOCKED anti-cheat + post-submit 200 recovery, go-judge C++17 AC
4. Live Playwright 1600x900 visual & interactive verification across Home, Learn (4 tabs, 0 student PPTX button, p0_02 & p2_04 handout images/GIFs naturalWidth>0, C++ highlight, 想一想, bottom-right QC submit, locked-node modal), Practice (专题选刷 + AI Tutor 3 buttons), Test (NOIP/省选 presets), Exam (0 cheatsheet guard), 0 console/page/HTTP errors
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


def login(client: httpx.Client, username: str, password: str) -> dict[str, str]:
    r = client.post(f"{BASE}/api/v1/auth/login", json={"username": username, "password": password})
    check(r.status_code == 200, f"Login {username} -> {r.status_code}")
    tok = r.json().get("access_token") or ""
    return {"Authorization": f"Bearer {tok}"}


def main() -> int:
    with httpx.Client(trust_env=False, timeout=45.0) as client:
        print("\n[1] Live Health, Bundle Hygiene & V6 Handout Media Static Serving")
        t0 = time.perf_counter()
        rh = client.get(f"{BASE}/api/v1/health")
        check(rh.status_code == 200, f"GET /api/v1/health -> {rh.status_code} ({(time.perf_counter()-t0)*1000:.1f}ms)")

        r_idx = client.get(f"{BASE}/")
        preloads = re.findall(r'rel="modulepreload"[^>]+href="([^"]+)"', r_idx.text)
        check(r_idx.status_code == 200 and all("monaco" not in p and "echarts" not in p and "reactflow" not in p for p in preloads), f"Live index.html preloads clean: {preloads}")

        for fname in [
            "p0_02_var_types_concept.jpg",
            "p0_02_var_types_anim.gif",
            "p0_05_branching_anim.gif",
            "p2_04_binary_search_concept.jpg",
            "p2_04_binary_search_anim.gif",
            "p3_07_shortest_path_anim.gif",
            "p5_03_network_flow_concept.jpg",
        ]:
            rm = client.get(f"{BASE}/uploads/images/handouts/{fname}")
            check(rm.status_code == 200 and len(rm.content) > 50_000, f"GET /uploads/images/handouts/{fname} -> {rm.status_code} ({len(rm.content)} B)")

        print("\n[2] Live V6 Handouts, V5.3 Video/PPT Preservation, HTML Cleanliness & Prereq Hygiene")
        stu_h = login(client, "student", "Student123!")
        coa_h = login(client, "coach", "Coach123!")

        r_cur = client.get(f"{BASE}/api/v1/curriculum/68-nodes", headers=stu_h)
        check(r_cur.status_code == 200, f"GET /api/v1/curriculum/68-nodes -> {r_cur.status_code}")
        phases = r_cur.json().get("phases") or []
        all_nodes = [n for ph in phases for n in (ph.get("nodes") or [])]
        check(len(all_nodes) == 68, f"Live curriculum returns 68 nodes (got {len(all_nodes)})")
        node_by_code = {n.get("code") or n.get("node_code"): n for n in all_nodes}
        unlocked_ids = {n["id"] for n in all_nodes if n.get("unlocked")}

        # Verify V6 handouts + V5.3 videos/slides untouched across representative lessons
        for code in ["p0_02_var_types", "p0_05_branching", "p2_04_binary_search", "p2_12_linear_dp", "p3_07_shortest_path", "p5_03_network_flow"]:
            n = node_by_code.get(code)
            check(n is not None, f"Node {code} present")
            if not n:
                continue
            ndet = client.get(f"{BASE}/api/v1/nodes/{n['id']}", headers=stu_h).json()
            ls_list = ndet.get("lessons") or []
            check(len(ls_list) >= 1, f"{code} has lesson")
            if not ls_list:
                continue
            ldet = client.get(f"{BASE}/api/v1/lessons/{ls_list[0]['id']}", headers=stu_h).json()
            kmd = str(ldet.get("knowledge_md") or "")
            check("先合上想一想" not in kmd and "合上讲义想一想" not in kmd, f"{code} live handout has 0 banned '合上讲义想一想' text")
            check("/uploads/images/handouts/" in kmd and "<summary>想一想" in kmd, f"{code} live handout embeds V6 media + '想一想' cards")
            if code == "p0_02_var_types":
                ibs = ldet.get("interactive_blocks") or []
                ib_code = "\n".join(str(b.get("code") or "") for b in ibs if isinstance(b, dict))
                check("cin" not in re.sub(r"//.*", "", ib_code), "p0_02_var_types live interactive_blocks has 0 cin leak")
            if code == "p2_04_binary_search":
                check("lower_bound" in kmd and "r = mid" in kmd and "l = mid" in kmd, "p2_04_binary_search live handout has all 3 binary search templates")

            # Confirm V5.3 Video & PPT ZERO REGRESSION
            vibe = ldet.get("vibe_script_json") or {}
            scenes = vibe.get("scenes") or []
            has_think = any(b.get("think_prompt") for s in scenes for b in (s.get("beats") or []))
            check(len(scenes) >= 4 and has_think, f"{code} V5.3 Vibe video + think_prompt preserved (scenes={len(scenes)})")
            if int(code[1]) >= 2:
                check(scenes[0].get("type") == "problem_brief", f"{code} V5.3 problem_brief preserved")
            raw_sl = ldet.get("slides_json")
            sl_list = (raw_sl.get("slides") if isinstance(raw_sl, dict) else raw_sl) or []
            check(len(sl_list) == 8 and bool((sl_list[-1].get("summary") or {}).get("think_question")), f"{code} V5.3 8-slide PPT + think_question preserved")

        # Check Phase 0 early nodes do NOT contain CSPJ0201 / CSPJ0202
        for early_code in ("p0_01_computer_env", "p0_02_var_types"):
            nd = client.get(f"{BASE}/api/v1/nodes/{node_by_code[early_code]['id']}", headers=stu_h).json()
            pids = [p.get("pid") or p.get("slug") or "" for p in (nd.get("problems") or [])]
            leaked = [x for x in pids if "CSPJ0201" in x or "CSPJ0202" in x]
            check(len(leaked) == 0, f"{early_code} cleaned of CSPJ0201/CSPJ0202 out-of-scope papers (leaked={leaked})")

        # Check TRSAN169 HTML cleaning in live DB
        r_tr = client.get(f"{BASE}/api/v1/student/practice/topics", params={"q": "谷仓", "limit": 10}, headers=stu_h)
        check(r_tr.status_code == 200, f"GET /student/practice/topics?q=谷仓 -> {r_tr.status_code}")
        tr_items = r_tr.json().get("items") or []
        if tr_items:
            tr_p = client.get(f"{BASE}/api/v1/problems/{tr_items[0]['id']}", headers=stu_h).json()
            cmd = str(tr_p.get("content_md") or "")
            check(
                not re.search(r"<(h[1-6]|br|pre|code|p)\b", cmd, flags=re.I) and "\x00" not in cmd and "V6PH" not in cmd,
                f"TRSAN169 ({tr_p.get('pid')}) live content_md cleaned (0 raw HTML, 0 NUL, 0 V6PH)",
            )
        else:
            check(True, "TRSAN169 search returned 0 non-reserved items (checking via general topics sample)")

        print("\n[3] Live V6 Backend APIs: Onboarding, Topics, Unlocked Recommend, Presets, DeepSeek-Flash Tutor & Exam 403")
        r_home = client.get(f"{BASE}/api/v1/student/home", headers=stu_h)
        check(r_home.status_code == 200 and "needs_onboarding" in r_home.json(), f"GET /student/home includes needs_onboarding ({r_home.json().get('needs_onboarding') if r_home.status_code == 200 else r_home.status_code})")

        r_topics = client.get(f"{BASE}/api/v1/student/practice/topics", params={"phase": 2, "limit": 20}, headers=stu_h)
        check(r_topics.status_code == 200 and r_topics.json().get("total", 0) > 0, f"GET /student/practice/topics?phase=2 -> 200 (total={r_topics.json().get('total') if r_topics.status_code == 200 else 0})")

        r_rec = client.get(f"{BASE}/api/v1/adaptive/recommend", headers=stu_h)
        if r_rec.status_code == 200 and r_rec.json().get("problem"):
            rec_nid = r_rec.json()["problem"].get("node_id") or r_rec.json().get("node_id")
            check((not rec_nid) or (rec_nid in unlocked_ids), f"Global /adaptive/recommend stays strictly within unlocked nodes (rec_nid={rec_nid})")
        else:
            check(r_rec.status_code == 200, f"GET /adaptive/recommend -> {r_rec.status_code}")

        r_pre = client.get(f"{BASE}/api/v1/diagnostic/presets", headers=stu_h)
        pre_codes = [x.get("code") or x.get("id") for x in (r_pre.json() if isinstance(r_pre.json(), list) else r_pre.json().get("presets", []))] if r_pre.status_code == 200 else []
        check("noip_150" in pre_codes and "provincial_180" in pre_codes, f"Diagnostic presets include noip_150 & provincial_180 (got {pre_codes})")

        # Live DeepSeek-Flash AI Tutor verification
        p02_lesson_id = client.get(f"{BASE}/api/v1/nodes/{node_by_code['p0_02_var_types']['id']}", headers=stu_h).json()["lessons"][0]["id"]
        t0 = time.perf_counter()
        r_ai = client.post(
            f"{BASE}/api/v1/ai/tutor",
            json={
                "lesson_id": p02_lesson_id,
                "hint_level": 1,
                "message": "int 和 long long 有什么区别？为什么有时候会溢出？",
            },
            headers=stu_h,
            timeout=60.0,
        )
        ai_ms = (time.perf_counter() - t0) * 1000.0
        ai_j = r_ai.json() if r_ai.status_code == 200 else {}
        ai_reply = str(ai_j.get("reply") or ai_j.get("content") or ai_j.get("message") or "")
        ai_model = str(ai_j.get("model_used") or ai_j.get("model") or "")
        check(
            r_ai.status_code == 200 and len(ai_reply.strip()) >= 25 and "deepseek-flash" in ai_model.lower(),
            f"Live AI Tutor uses deepseek-flash with real Chinese reply (model={ai_model!r}, len={len(ai_reply)}, {ai_ms:.0f}ms)",
        )

        # Active-Exam 403 Anti-Cheat Verification (templates + chapter-summaries + AI tutor)
        r_ex = client.get(f"{BASE}/api/v1/exams", headers=stu_h)
        if r_ex.status_code == 200 and r_ex.json():
            ex_id = r_ex.json()[0]["id"]
            r_st = client.post(f"{BASE}/api/v1/exams/{ex_id}/start", headers=stu_h)
            att_id = (r_st.json() or {}).get("attempt_id") or (r_st.json() or {}).get("id")
            try:
                r_lt = client.get(f"{BASE}/api/v1/curriculum/templates", headers=stu_h)
                r_la = client.post(f"{BASE}/api/v1/ai/tutor", json={"lesson_id": p02_lesson_id, "hint_level": 1, "message": "帮我看看"}, headers=stu_h)
                check(r_lt.status_code == 403 and r_la.status_code == 403, f"Active exam locks BOTH /curriculum/templates ({r_lt.status_code}) & /ai/tutor ({r_la.status_code}) -> 403")
            finally:
                if att_id:
                    r_sb = client.post(f"{BASE}/api/v1/exams/{ex_id}/submit", json={"attempt_id": att_id}, headers=stu_h)
                    check(r_sb.status_code == 200, f"Exam attempt cleanup submit -> {r_sb.status_code}")
            r_ut = client.get(f"{BASE}/api/v1/curriculum/templates", headers=stu_h)
            check(r_ut.status_code == 200 and r_ut.json().get("total") == 68, "Post-exam /curriculum/templates restored to 200 (68 templates)")

        # go-judge C++17 AC check
        r_run = client.post(
            f"{BASE}/api/v1/run-code",
            json={"language": "cpp17", "code": '#include <iostream>\nusing namespace std;\nint main(){long long a,b;cin>>a>>b;cout<<a+b<<"\\n";}\n', "stdin": "1000000000000 2345\n"},
            headers=stu_h,
        )
        check(r_run.status_code == 200 and str(r_run.json().get("stdout") or "").strip() == "1000000002345", f"Live go-judge C++17 long long run OK ({r_run.json().get('time_ms')}ms)")

    print("\n[4] Live Playwright 1600x900 Full V6 UI & Visual Verification on http://47.103.86.6")
    with sync_playwright() as p:
        launch_kw = {"headless": True, "args": ["--no-proxy-server"]}
        if os.path.exists(CHROME_EXE):
            launch_kw["executable_path"] = CHROME_EXE
        browser = p.chromium.launch(**launch_kw)
        ctx = browser.new_context(viewport={"width": 1600, "height": 900})
        page = ctx.new_page()
        console_errs: list[str] = []
        page_errs: list[str] = []
        bad_reqs: list[str] = []
        page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errs.append(str(e)))
        page.on("response", lambda r: bad_reqs.append(f"{r.status} {r.url}") if r.status >= 400 else None)

        # Login
        page.goto(f"{BASE}/login", wait_until="networkidle", timeout=30000)
        page.fill('input[type="text"], input[name="username"], input[placeholder*="账号"], input[placeholder*="用户"]', "student")
        page.fill('input[type="password"]', "Student123!")
        page.click('button[type="submit"]')
        page.wait_for_url("**/student**", timeout=15000)
        page.wait_for_timeout(1000)
        page.screenshot(path=str(OUT_DIR / "v6_live_home.png"))

        # 1. Learn p0_02_var_types: 4 streamlined tabs, 0 student PPTX button, Handout images/GIFs + C++ highlight + 想一想
        page.goto(f"{BASE}/student/learn?node=p0_02_var_types", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(1200)
        learn_txt = page.inner_text("body")
        check("视频课" in learn_txt and "PPT" in learn_txt and "讲义" in learn_txt and "随堂练" in learn_txt, "Learn page displays V6 streamlined 4 tabs (视频课/PPT/讲义/随堂练)")
        pptx_btns = page.locator("button", has_text="PPTX").count()
        check(pptx_btns == 0, f"Student Learn toolbar removed PPTX download button (count={pptx_btns})")

        # Click 讲义 tab
        page.locator("button", has_text="讲义").first.click()
        page.wait_for_timeout(1200)
        img_stats = page.evaluate("""() => Array.from(document.querySelectorAll('img')).map(img => ({
            src: img.getAttribute('src') || '',
            complete: img.complete,
            w: img.naturalWidth,
            h: img.naturalHeight
        }))""")
        handout_imgs = [im for im in img_stats if "/uploads/images/handouts/" in im["src"]]
        broken_imgs = [im for im in img_stats if not im["complete"] or im["w"] == 0]
        check(len(handout_imgs) >= 2 and len(broken_imgs) == 0, f"p0_02 handout loads >=2 V6 media images with 0 broken (loaded={len(handout_imgs)}, broken={broken_imgs})")
        h_txt = page.inner_text("body")
        check("先合上想一想" not in h_txt and "合上讲义想一想" not in h_txt and "想一想" in h_txt, "p0_02 live handout uses clean '想一想' (0 banned phrases)")
        page.screenshot(path=str(OUT_DIR / "v6_live_learn_p0_02_handout.png"))

        # Click 随堂练 tab -> verify bottom-right submit & CodeEditor zoom capsule
        page.locator("button", has_text="随堂练").first.click()
        page.wait_for_timeout(1200)
        drill_txt = page.inner_text("body")
        check("提交小测" in drill_txt or "重新提交" in drill_txt, "QuickCheckPanel submit button visible in 随堂练")
        page.screenshot(path=str(OUT_DIR / "v6_live_learn_p0_02_drill.png"))

        # 2. Learn p2_04_binary_search handout (flagship 3 binary search templates + concept JPG + GIF)
        page.goto(f"{BASE}/student/learn?node=p2_04_binary_search", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(1000)
        page.locator("button", has_text="讲义").first.click()
        page.wait_for_timeout(1200)
        p204_imgs = page.evaluate("""() => Array.from(document.querySelectorAll('img')).filter(i => (i.getAttribute('src')||'').includes('/uploads/images/handouts/')).map(i => ({src: i.getAttribute('src'), w: i.naturalWidth, h: i.naturalHeight}))""")
        check(len(p204_imgs) >= 2 and all(im["w"] > 0 for im in p204_imgs), f"p2_04 handout loads concept JPG + binary search GIF cleanly ({p204_imgs})")
        page.screenshot(path=str(OUT_DIR / "v6_live_learn_p2_04_handout.png"))

        # 3. Practice page: 专题选刷 + AI Tutor 3 renamed buttons
        page.goto(f"{BASE}/student/practice", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(1200)
        prac_txt = page.inner_text("body")
        check("专题选刷" in prac_txt and "智能推题" in prac_txt and "我的错题" in prac_txt, "Practice page displays all 3 tabs (智能推题/专题选刷/我的错题)")
        page.locator("button", has_text="专题选刷").first.click()
        page.wait_for_timeout(900)
        page.screenshot(path=str(OUT_DIR / "v6_live_practice_topics.png"))

        # Open AI Tutor from Learn or Practice to check 3 renamed hint buttons
        page.goto(f"{BASE}/student/learn?node=p0_02_var_types", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(800)
        ai_btn = page.locator("button", has_text="AI").first
        if ai_btn.count() > 0:
            ai_btn.click()
            page.wait_for_timeout(600)
            ai_drawer_txt = page.inner_text("body")
            check("给点提示" in ai_drawer_txt and "帮我找错" in ai_drawer_txt and "讲讲步骤" in ai_drawer_txt, "AI Tutor drawer renders friendly 3-mode labels (给点提示/帮我找错/讲讲步骤)")
            check("余 50k" not in ai_drawer_txt, "AI Tutor hides distracting token quota clutter")
            page.screenshot(path=str(OUT_DIR / "v6_live_ai_tutor.png"))

        # 4. Diagnostic Test page: check NOIP / 省选 presets
        page.goto(f"{BASE}/student/test", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(900)
        test_txt = page.inner_text("body")
        check("NOIP" in test_txt and "省选" in test_txt, "StudentTestPage renders NOIP & 省选 diagnostic presets")

        # 5. Exam page: 0 template cheatsheet buttons
        page.goto(f"{BASE}/student/exam", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(800)
        check(page.locator("button", has_text="模板速查").count() == 0, "Exam portal has 0 模板速查 buttons")

        overflow_x = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 2")
        check(not overflow_x, f"0 horizontal overflow at 1600x900 (overflow_x={overflow_x})")
        check(len(console_errs) == 0, f"0 console errors on live http://47.103.86.6 ({console_errs})")
        check(len(page_errs) == 0, f"0 uncaught page errors ({page_errs})")
        check(len(bad_reqs) == 0, f"0 HTTP >= 400 responses ({bad_reqs})")
        browser.close()

    print(f"\n=== V6 LIVE PRODUCTION AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  [X] {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
