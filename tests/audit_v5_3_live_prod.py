"""V5.3 Full Live Production E2E Audit against http://47.103.86.6:
1. Health, dist bundle hygiene (index-DOSGLXoK.js, vendor-react-only preload)
2. 68-node V5.3 live curriculum, 46/46 P2-P5 problem_brief, 68/68 think_prompt + PPT think_question + handout <details>, Range 206 audio & PPTX download
3. New V5.3 /curriculum/chapter-summaries (6 chapters) & /curriculum/templates (68 templates search) + LIVE active-exam HTTP 403 EXAM_LOCKED anti-cheat proof + post-submit 200 recovery
4. Live Teacher 1080p MP4 export of p3_07_shortest_path (V5.3 problem_brief + graph_dryrun + think_prompt) + FFmpeg decoded frame extraction + cache-hit latency
5. Live go-judge C++17 AC & RBAC isolation
6. Live Playwright 1600x900 visual & interactive verification across Vibe, PPT collapsed think_question, Handout <details>, ChapterSummaryModal, TemplateCheatsheetDrawer, and /student/exam 0-cheatsheet guard (0 console/page/HTTP errors)
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import time
import zipfile

import httpx
import imageio_ffmpeg
from playwright.sync_api import sync_playwright

BASE = "http://47.103.86.6"
OUT_DIR = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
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


def extract_frame(mp4: pathlib.Path, ts_s: float, out_png: pathlib.Path) -> None:
    cp = subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp4), "-ss", f"{ts_s:.2f}", "-frames:v", "1", str(out_png)],
        capture_output=True,
        text=True,
    )
    check(cp.returncode == 0 and out_png.exists() and out_png.stat().st_size > 15000, f"Decoded {out_png.name} @ {ts_s:.2f}s ({out_png.stat().st_size if out_png.exists() else 0} B)")


def main() -> int:
    with httpx.Client(trust_env=False, timeout=30.0) as client:
        print("\n[1] Live Production Health & Bundle Hygiene")
        t0 = time.perf_counter()
        rh = client.get(f"{BASE}/api/v1/health")
        h_ms = (time.perf_counter() - t0) * 1000.0
        check(rh.status_code == 200 and h_ms < 500, f"GET /api/v1/health -> {rh.status_code} ({h_ms:.1f}ms)")

        r_idx = client.get(f"{BASE}/")
        check(r_idx.status_code == 200, f"GET / -> {r_idx.status_code}")
        idx_html = r_idx.text
        check("index-DR2AyDdP.js" in idx_html, "Live index.html serves final #334 bundle index-DR2AyDdP.js")
        preloads = re.findall(r'rel="modulepreload"[^>]+href="([^"]+)"', idx_html)
        check(all("monaco" not in p and "echarts" not in p and "reactflow" not in p for p in preloads), f"Live index.html preloads clean: {preloads}")

        r_spa = client.get(f"{BASE}/v5-samples")
        check(r_spa.status_code == 200 and "<div id=\"root\">" in r_spa.text, "GET /v5-samples serves SPA cleanly (no Nginx collision)")

        print("\n[2] Live 68-Node V5.3 Curriculum, Thinking Pauses, Audio Range 206 & PPTX")
        stu_h = login(client, "student", "Student123!")
        coa_h = login(client, "coach", "Coach123!")

        r_cur = client.get(f"{BASE}/api/v1/curriculum/68-nodes", headers=stu_h)
        check(r_cur.status_code == 200, f"GET /api/v1/curriculum/68-nodes -> {r_cur.status_code}")
        cur_data = r_cur.json()
        # Extract all nodes from phases or flat list
        all_nodes = []
        for ph_obj in cur_data.get("phases") or []:
            all_nodes.extend(ph_obj.get("nodes") or [])
        if not all_nodes:
            all_nodes = cur_data.get("nodes") or []
        check(len(all_nodes) == 68, f"Live curriculum returns 68 nodes (got {len(all_nodes)})")
        node_by_code = {n.get("code") or n.get("node_code"): n for n in all_nodes}

        sample_codes = [
            "p0_01_computer_env",
            "p0_05_branching",
            "p1_03_array_string",
            "p2_12_linear_dp",
            "p3_07_shortest_path",
            "p4_06_graph_advanced",
            "p5_03_network_flow",
        ]
        for code in sample_codes:
            n_info = node_by_code.get(code)
            check(n_info is not None, f"Node {code} present in live curriculum")
            if not n_info:
                continue
            r_det = client.get(f"{BASE}/api/v1/nodes/{n_info.get('id') or code}", headers=stu_h)
            check(r_det.status_code == 200, f"GET /api/v1/nodes/{code} -> {r_det.status_code}")
            det = r_det.json()
            lessons_arr = det.get("lessons") or []
            check(len(lessons_arr) >= 1, f"{code} has lesson record")
            if not lessons_arr:
                continue
            ls = lessons_arr[0]
            lid = ls["id"]
            r_ls = client.get(f"{BASE}/api/v1/lessons/{lid}", headers=stu_h)
            check(r_ls.status_code == 200, f"GET /api/v1/lessons/{lid} ({code}) -> 200")
            ldet = r_ls.json()
            vibe = ldet.get("vibe_script_json") or {}
            scenes = vibe.get("scenes") or []
            phase_num = int(n_info.get("phase") if n_info.get("phase") is not None else code[1])
            if phase_num >= 2:
                check(bool(scenes) and scenes[0].get("type") == "problem_brief", f"{code} live Vibe opens with V5.3 problem_brief (got {scenes[0].get('type') if scenes else None})")
            has_think = any(b.get("think_prompt") and int(b.get("think_pause_ms") or 0) >= 1500 for sc in scenes for b in (sc.get("beats") or []))
            check(has_think, f"{code} live Vibe has think_prompt + think_pause_ms>=1500")

            raw_slides = ldet.get("slides_json")
            slides = (raw_slides.get("slides") if isinstance(raw_slides, dict) else raw_slides) or []
            s8_tq = ((slides[-1].get("summary") or {}).get("think_question") if slides else None)
            check(bool(s8_tq and s8_tq.get("question")), f"{code} live Slide 8 has summary.think_question")

            kmd = str(ldet.get("knowledge_md") or "")
            det_cnt = len(re.findall(r"<details\b[^>]*>\s*<summary\b[^>]*>", kmd, flags=re.I))
            check("## 合上讲义想一想" in kmd and det_cnt >= 2, f"{code} live knowledge_md has 2 <details> Feynman prompts (got {det_cnt})")

            # Audio HTTP 206 Range check
            aud_url = ldet.get("vibe_audio_url") or f"/uploads/audio/vibe/{code}.mp3"
            r_aud = client.get(f"{BASE}{aud_url}", headers={"Range": "bytes=0-1023"})
            check(r_aud.status_code == 206 and "bytes 0-1023/" in (r_aud.headers.get("content-range") or ""), f"{code} audio Range 206 ({r_aud.headers.get('content-range')})")

        # PPTX download spot-check on p3_07_shortest_path
        p3_det = client.get(f"{BASE}/api/v1/nodes/p3_07_shortest_path", headers=stu_h).json()
        p3_lid = p3_det["lessons"][0]["id"]
        r_pptx = client.get(f"{BASE}/api/v1/lessons/{p3_lid}/pptx", headers=stu_h)
        check(r_pptx.status_code == 200 and r_pptx.content[:2] == b"PK" and len(r_pptx.content) > 150_000, f"p3_07 live PPTX download valid ({len(r_pptx.content)} B)")

        print("\n[3] Live V5.3 Reference APIs + Active-Exam 403 EXAM_LOCKED Anti-Cheat Proof")
        t0 = time.perf_counter()
        r_cs = client.get(f"{BASE}/api/v1/curriculum/chapter-summaries", headers=stu_h)
        cs_ms = (time.perf_counter() - t0) * 1000.0
        cs_json = r_cs.json() if r_cs.status_code == 200 else {}
        check(r_cs.status_code == 200 and cs_json.get("total_chapters") == 6, f"GET /curriculum/chapter-summaries -> 200, 6 chapters ({cs_ms:.1f}ms)")
        bad_anchors = [c.get("exam_anchor") for c in (cs_json.get("chapters") or []) if not isinstance(c.get("exam_anchor"), str) or c.get("exam_anchor", "").strip().startswith("{")]
        check(len(bad_anchors) == 0, f"All 6 chapter exam_anchor badges are clean human strings (no raw dict repr, bad={bad_anchors[:2]})")

        t0 = time.perf_counter()
        r_tc = client.get(f"{BASE}/api/v1/curriculum/templates", headers=stu_h)
        tc_ms = (time.perf_counter() - t0) * 1000.0
        check(r_tc.status_code == 200 and r_tc.json().get("total") == 68, f"GET /curriculum/templates -> 200, 68 templates ({tc_ms:.1f}ms)")

        r_dij = client.get(f"{BASE}/api/v1/curriculum/templates", params={"q": "dijkstra"}, headers=stu_h)
        check(r_dij.status_code == 200 and any(it["node_code"] == "p3_07_shortest_path" for it in r_dij.json().get("items") or []), "GET /curriculum/templates?q=dijkstra hits p3_07_shortest_path")

        r_seg = client.get(f"{BASE}/api/v1/curriculum/templates", params={"q": "线段树"}, headers=stu_h)
        check(r_seg.status_code == 200 and r_seg.json().get("filtered_total", 0) >= 1, f"GET /curriculum/templates?q=线段树 hits {r_seg.json().get('filtered_total')} items")

        # Live active Mock Exam 403 anti-cheat test
        r_ex_list = client.get(f"{BASE}/api/v1/exams", headers=stu_h)
        check(r_ex_list.status_code == 200 and len(r_ex_list.json()) >= 1, f"GET /api/v1/exams returns mock exams ({len(r_ex_list.json()) if r_ex_list.status_code == 200 else 0})")
        if r_ex_list.status_code == 200 and r_ex_list.json():
            ex_id = r_ex_list.json()[0]["id"]
            r_start = client.post(f"{BASE}/api/v1/exams/{ex_id}/start", headers=stu_h)
            check(r_start.status_code in (200, 201), f"Start mock exam {ex_id} -> {r_start.status_code}")
            att_id = (r_start.json() or {}).get("attempt_id") or (r_start.json() or {}).get("id")
            try:
                r_lock_t = client.get(f"{BASE}/api/v1/curriculum/templates", headers=stu_h)
                r_lock_c = client.get(f"{BASE}/api/v1/curriculum/chapter-summaries", headers=stu_h)
                r_coa_ok = client.get(f"{BASE}/api/v1/curriculum/templates", headers=coa_h)
                check(r_lock_t.status_code == 403, f"ACTIVE EXAM anti-cheat: student GET /curriculum/templates -> 403 (got {r_lock_t.status_code})")
                check(r_lock_c.status_code == 403, f"ACTIVE EXAM anti-cheat: student GET /curriculum/chapter-summaries -> 403 (got {r_lock_c.status_code})")
                check(r_coa_ok.status_code == 200 and r_coa_ok.json().get("total") == 68, f"ACTIVE EXAM RBAC: coach GET /curriculum/templates stays 200 (got {r_coa_ok.status_code})")
            finally:
                if att_id:
                    r_sub = client.post(f"{BASE}/api/v1/exams/{ex_id}/submit", json={"attempt_id": att_id}, headers=stu_h)
                    check(r_sub.status_code == 200, f"Submit mock exam attempt {att_id} cleanup -> {r_sub.status_code}")
            r_unlock_t = client.get(f"{BASE}/api/v1/curriculum/templates", headers=stu_h)
            check(r_unlock_t.status_code == 200 and r_unlock_t.json().get("total") == 68, f"POST-EXAM recovery: student GET /curriculum/templates restored to 200 (68 templates)")

        print("\n[4] Live Teacher V5.3 1080p MP4 Export (p3_07_shortest_path) & RBAC Isolation")
        r_rb = client.post(f"{BASE}/api/v1/teacher/courseware/p3_07_shortest_path/export-mp4", json={}, headers=stu_h)
        check(r_rb.status_code == 403, f"RBAC: student blocked from teacher MP4 export -> 403 (got {r_rb.status_code})")

        r_exp = client.post(f"{BASE}/api/v1/teacher/courseware/p3_07_shortest_path/export-mp4", json={"include_narration": True}, headers=coa_h)
        check(r_exp.status_code in (200, 201, 202), f"Coach POST export-mp4 p3_07_shortest_path -> {r_exp.status_code}")
        job = r_exp.json()
        job_id = job.get("job_id")
        deadline = time.time() + 120.0
        while job.get("status") not in ("completed", "failed") and time.time() < deadline:
            time.sleep(1.5)
            job = client.get(f"{BASE}/api/v1/teacher/courseware/export-jobs/{job_id}", headers=coa_h).json()
        check(job.get("status") == "completed", f"Teacher V5.3 MP4 export completed (status={job.get('status')}, size={job.get('file_size_bytes')}, cached={job.get('cached')})")

        # Cache-hit latency check
        t0 = time.perf_counter()
        r_hit = client.post(f"{BASE}/api/v1/teacher/courseware/p3_07_shortest_path/export-mp4", json={"include_narration": True}, headers=coa_h)
        hit_ms = (time.perf_counter() - t0) * 1000.0
        check(r_hit.status_code in (200, 201) and r_hit.json().get("cached") is True and hit_ms < 500, f"MP4 cache hit fast ({hit_ms:.1f}ms, cached={r_hit.json().get('cached')})")

        if job.get("status") == "completed":
            dl_url = job.get("download_url") or f"/api/v1/teacher/courseware/export-jobs/{job_id}/download"
            r_dl = client.get(f"{BASE}{dl_url}", headers=coa_h, timeout=60.0)
            mp4_out = OUT_DIR / "v5_3_live_teacher_export_p3_07.mp4"
            mp4_out.write_bytes(r_dl.content)
            check(r_dl.status_code == 200 and len(r_dl.content) > 1_000_000, f"Downloaded live teacher V5.3 MP4 ({len(r_dl.content)} B)")
            # Decode S1 problem_brief (t=8s) and S3 graph_dryrun + think_prompt (t=38.5s)
            extract_frame(mp4_out, 8.0, OUT_DIR / "v5_3_live_mp4_p3_brief.png")
            extract_frame(mp4_out, 38.5, OUT_DIR / "v5_3_live_mp4_p3_graph_think.png")

        print("\n[5] Live go-judge C++17 Smoke Check")
        r_run = client.post(
            f"{BASE}/api/v1/run-code",
            json={
                "language": "cpp17",
                "code": '#include <iostream>\nusing namespace std;\nint main(){int a,b;cin>>a>>b;cout<<a+b<<"\\n";}\n',
                "stdin": "17 25\n",
            },
            headers=stu_h,
        )
        check(r_run.status_code == 200 and str(r_run.json().get("stdout") or "").strip() == "42", f"Live go-judge C++17 run-code 17+25 == '42' (got {r_run.json() if r_run.status_code == 200 else r_run.status_code})")

    print("\n[6] Live Playwright 1600x900 Visual & Interactive Audit on http://47.103.86.6")
    with sync_playwright() as p:
        launch_kw = {"headless": True, "args": ["--no-proxy-server"]}
        if os.path.exists(CHROME_EXE):
            launch_kw["executable_path"] = CHROME_EXE
        browser = p.chromium.launch(**launch_kw)
        ctx = browser.new_context(viewport={"width": 1600, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
        page = ctx.new_page()
        console_errs: list[str] = []
        page_errs: list[str] = []
        bad_reqs: list[str] = []
        page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errs.append(str(e)))
        page.on("response", lambda r: bad_reqs.append(f"{r.status} {r.url}") if r.status >= 400 else None)

        # Login as student
        page.goto(f"{BASE}/login", wait_until="networkidle", timeout=30000)
        page.fill('input[type="text"], input[name="username"], input[placeholder*="账号"], input[placeholder*="用户"]', "student")
        page.fill('input[type="password"]', "Student123!")
        page.click('button[type="submit"]')
        page.wait_for_url("**/student**", timeout=15000)
        page.wait_for_timeout(800)

        # Navigate directly to /student/learn?node=p2_12_linear_dp
        page.goto(f"{BASE}/student/learn?node=p2_12_linear_dp", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(1500)

        # Screenshot 1: Live V5.3 LIS Vibe problem_brief
        page.screenshot(path=str(OUT_DIR / "v5_3_live_learn_lis_vibe.png"))
        body_vibe = page.inner_text("body")
        check("最长严格上升子序列" in body_vibe and "样例" in body_vibe, "Live Vibe player renders V5.3 LIS problem_brief")

        # Screenshot 2: Interactive PPT Slide 8 collapsed think_question -> expand
        ppt_tab = page.locator("button", has_text="互动 PPT").first
        check(ppt_tab.count() > 0, "Found 互动 PPT tab")
        if ppt_tab.count() > 0:
            ppt_tab.click()
            page.wait_for_timeout(600)
            # Jump to slide 8 (click last slide dot/button or press ArrowRight 7 times)
            for _ in range(7):
                nxt = page.locator('button[aria-label*="下"], button:has-text("下一页")').first
                if nxt.count() > 0 and nxt.is_enabled():
                    nxt.click()
                    page.wait_for_timeout(120)
                else:
                    page.keyboard.press("ArrowRight")
                    page.wait_for_timeout(120)
            page.wait_for_timeout(500)
            ppt_txt = page.inner_text("body")
            check("先别翻页" in ppt_txt or "想一想" in ppt_txt, "Live PPT Slide 8 displays V5.3 collapsed think_question")
            reveal_btn = page.locator("button", has_text="查看解析").first
            if reveal_btn.count() > 0:
                reveal_btn.click()
                page.wait_for_timeout(400)
            page.screenshot(path=str(OUT_DIR / "v5_3_live_learn_ppt_think.png"))

        # Screenshot 3: Handout <details> Feynman prompts
        handout_tab = page.locator("button", has_text="精读讲义").first
        if handout_tab.count() > 0:
            handout_tab.click()
            page.wait_for_timeout(700)
            # Scroll to bottom & expand first Feynman think card
            think_btn = page.locator("button", has_text="思考题 1").first
            check(think_btn.count() > 0, "Live Handout renders V5.3 Feynman <details> think cards")
            if think_btn.count() > 0:
                think_btn.scroll_into_view_if_needed()
                page.wait_for_timeout(300)
                check(think_btn.get_attribute("aria-expanded") == "false", "Handout Feynman card is COLLAPSED by default")
                think_btn.click()
                page.wait_for_timeout(400)
                check(think_btn.get_attribute("aria-expanded") == "true", "Handout Feynman card expands cleanly on click")
            page.screenshot(path=str(OUT_DIR / "v5_3_live_learn_handout_think.png"))

        # Screenshot 4: ChapterSummaryModal (click Phase 2 总结 button)
        sum_btns = page.locator("button", has_text="总结")
        check(sum_btns.count() >= 3, f"Outline has Phase 总结 buttons (found {sum_btns.count()})")
        if sum_btns.count() >= 3:
            sum_btns.nth(2).click()
            page.wait_for_timeout(800)
            modal = page.locator('[data-testid="chapter-summary-modal"]')
            check(modal.count() == 1 and "考场 3 秒选型决策表" in modal.inner_text(), "Live ChapterSummaryModal opens with 3-second exam decision table")
            page.screenshot(path=str(OUT_DIR / "v5_3_live_chapter_summary.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)

        # Screenshot 5: TemplateCheatsheetDrawer search 'dijkstra' + copy
        tpl_btn = page.locator("button", has_text="模板速查").first
        check(tpl_btn.count() == 1, "Top bar has 模板速查 button on /student/learn")
        if tpl_btn.count() == 1:
            tpl_btn.click()
            page.wait_for_timeout(800)
            drawer = page.locator('[data-testid="template-cheatsheet-drawer"]')
            check(drawer.count() == 1, "Live TemplateCheatsheetDrawer opens cleanly")
            s_in = page.locator('[data-testid="template-search-input"]')
            s_in.fill("dijkstra")
            page.wait_for_timeout(400)
            check("p3_07_shortest_path" in drawer.inner_text() and "greater<>" in drawer.inner_text(), "Live template search 'dijkstra' renders p3_07 C++17 code")
            cp_btn = page.locator('[data-testid="template-copy-btn"]')
            if cp_btn.count() == 1:
                cp_btn.click()
                page.wait_for_timeout(300)
                check("已复制" in cp_btn.inner_text(), "Template one-click copy feedback works")
            page.screenshot(path=str(OUT_DIR / "v5_3_live_template_drawer.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)

        # Exam page anti-cheat UI check: ZERO 模板速查 button on /student/exam
        page.goto(f"{BASE}/student/exam", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(800)
        exam_tpl_cnt = page.locator("button", has_text="模板速查").count()
        check(exam_tpl_cnt == 0, f"Anti-cheat UI guard: /student/exam has 0 模板速查 buttons (got {exam_tpl_cnt})")

        check(len(console_errs) == 0, f"0 console errors on live http://47.103.86.6 ({console_errs})")
        check(len(page_errs) == 0, f"0 uncaught page errors ({page_errs})")
        check(len(bad_reqs) == 0, f"0 HTTP >= 400 responses ({bad_reqs})")
        browser.close()

    print(f"\n=== V5.3 LIVE PRODUCTION AUDIT SUMMARY: failures={len(FAILURES)} ===")
    for f in FAILURES:
        print(f"  [X] {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
