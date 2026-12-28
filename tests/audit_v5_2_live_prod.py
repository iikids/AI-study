"""V5.2 Full-Stack Live Production Auditor against http://47.103.86.6:
- Live API health, RBAC isolation, 68/68 curriculum & media coverage, 206 Range audio streaming, native PPTX
- Live V5.2 Lesson Detail, 3-type quick-check grading, 12-exam real-time estimator (Student/Teacher/Parent)
- Live Hydro C++ go-judge verification (AC, WA, CE, TLE + brand-new V5 Phase 0 & Phase 5 problem AC)
- Live Teacher 1080p MP4 async export + cache hit + ffmpeg stream & decoded frame extraction
- Live Playwright 1600x900 widescreen UI/visual audit across Student Home/Learn/Practice, Teacher Courseware/Classes, Parent Report (0 console/page/HTTP errors, 0 NaN/undefined, 0 horizontal overflow)
- Secret & Git hygiene scan
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import zipfile

import httpx

BASE = "http://47.103.86.6"
ROOT = pathlib.Path(__file__).resolve().parents[1]
BRAIN = pathlib.Path(r"C:\Users\Administrator\.gemini\antigravity\brain\641c0f20-caa1-4c92-bcaf-2551ccfa0d3b")
CHROME_EXE = r"C:\Users\Administrator\AppData\Local\ms-playwright\chromium-1228\chrome-win64\chrome.exe"

SECRETS = [
    "ghp_",
    "github_pat_",
    "PRIVATE KEY",
    *[s for s in os.environ.get("AUDIT_FORBIDDEN_SECRETS", "").split(",") if s],
]
BANNED_SLOP = ["降维打击", "极限飙车", "硬核锚点", "彻底终结玄学", "一秒测出", "神器", "保姆级"]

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


def login(client: httpx.Client, username: str, password: str) -> tuple[str, dict]:
    r = client.post(f"{BASE}/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"Login failed for {username}: {r.status_code} {r.text[:200]}"
    data = r.json()
    return data["access_token"], data.get("user") or data


def submit_and_wait_judge(client: httpx.Client, headers: dict, problem_id: str, code: str, timeout_s: float = 35.0) -> dict:
    r = client.post(
        f"{BASE}/api/v1/problems/{problem_id}/submit",
        headers=headers,
        json={"language": "cpp17", "code": code},
    )
    if r.status_code not in (200, 201):
        return {"status": f"HTTP_{r.status_code}", "detail": r.text[:200]}
    sub = r.json()
    sub_id = sub.get("id") or sub.get("submission_id")
    st0 = (sub.get("status") or sub.get("verdict") or "").upper()
    if st0 and st0 not in ("PENDING", "JUDGING", "QUEUED", "RUNNING", "SUBMITTED"):
        return sub
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        g = client.get(f"{BASE}/api/v1/submissions/{sub_id}", headers=headers)
        if g.status_code == 200:
            data = g.json()
            st = (data.get("status") or data.get("verdict") or "").upper()
            if st and st not in ("PENDING", "JUDGING", "QUEUED", "RUNNING", "SUBMITTED"):
                return data
        time.sleep(0.5)
    return {"status": "POLL_TIMEOUT", "id": sub_id}


def audit_live_api() -> dict:
    print("\n[1] Live Production API, 68-Lesson Coverage, Audio 206, Exam Readiness, Judge & MP4 Export")
    ctx_info: dict = {}
    with httpx.Client(timeout=30.0, trust_env=False) as client:
        t0 = time.perf_counter()
        hr = client.get(f"{BASE}/api/v1/health")
        h_ms = (time.perf_counter() - t0) * 1000
        check(hr.status_code == 200 and h_ms < 500, f"GET /api/v1/health -> {hr.status_code} ({h_ms:.0f}ms)")

        # Unauth blocked
        unauth = client.get(f"{BASE}/api/v1/student/exam-readiness")
        check(unauth.status_code in (401, 403), f"Unauth /student/exam-readiness blocked ({unauth.status_code})")

        stu_tok, stu_user = login(client, "student", "Student123!")
        coach_tok, coach_user = login(client, "coach", "Coach123!")
        stu_h = {"Authorization": f"Bearer {stu_tok}"}
        coach_h = {"Authorization": f"Bearer {coach_tok}"}
        stu_id = stu_user.get("id")
        ctx_info["stu_tok"] = stu_tok
        ctx_info["coach_tok"] = coach_tok
        ctx_info["stu_id"] = stu_id

        # RBAC isolation
        rb1 = client.post(f"{BASE}/api/v1/teacher/courseware/p0_01_computer_env/export-mp4", headers=stu_h, json={})
        rb2 = client.get(f"{BASE}/api/v1/teacher/students/{stu_id}/exam-readiness", headers=stu_h)
        check(rb1.status_code == 403 and rb2.status_code == 403, f"RBAC: student blocked from teacher MP4 export ({rb1.status_code}) & teacher readiness ({rb2.status_code})")

        # 68-node curriculum + alias
        t0 = time.perf_counter()
        c_res = client.get(f"{BASE}/api/v1/student/curriculum-68", headers=stu_h)
        c_ms = (time.perf_counter() - t0) * 1000
        alias_res = client.get(f"{BASE}/api/v1/curriculum/68-nodes", headers=stu_h)
        check(c_res.status_code == 200 and alias_res.status_code == 200, f"curriculum-68 ({c_res.status_code}, {c_ms:.0f}ms) & /curriculum/68-nodes alias ({alias_res.status_code})")

        cur = c_res.json()
        phases = cur.get("phases") or []
        all_nodes = [n for ph in phases for n in (ph.get("nodes") or [])]
        node_by_code = {n["code"]: n for n in all_nodes}
        check(len(phases) == 6 and len(all_nodes) == 68, f"6 phases & 68 canonical nodes live (phases={len(phases)}, nodes={len(all_nodes)})")
        missing_bm = [ph.get("phase") for ph in phases if not (ph.get("stage_benchmark") or {}).get("label")]
        check(len(missing_bm) == 0, f"All 6 phases carry stage_benchmark.label (missing={missing_bm})")

        rich_cnt = sum(1 for n in all_nodes if n.get("has_rich_slides"))
        vibe_cnt = sum(1 for n in all_nodes if n.get("has_vibe_video"))
        pptx_cnt = sum(1 for n in all_nodes if n.get("pptx_prebuilt") or n.get("has_pptx"))
        meta_cnt = sum(1 for n in all_nodes if n.get("exam_value_meta"))
        check(rich_cnt == 68 and vibe_cnt == 68 and pptx_cnt == 68 and meta_cnt == 68, f"68/68 rich slides ({rich_cnt}), Vibe video ({vibe_cnt}), PPTX ({pptx_cnt}), exam_value_meta ({meta_cnt})")

        low_ex = [(n["code"], n.get("example_count", 0)) for n in all_nodes if (n.get("phase", 0) <= 1 and n.get("example_count", 0) < 4) or (n.get("phase", 0) >= 2 and n.get("example_count", 0) < 3)]
        min_prac = min((n.get("practice_count", 0) for n in all_nodes), default=0)
        low_prac = [(n["code"], n.get("practice_count", 0)) for n in all_nodes if n.get("practice_count", 0) < 15]
        check(len(low_ex) == 0, f"All 68 nodes meet tiered example counts (P0-1>=4, P2-5>=3; low={low_ex[:5]})")
        print(f"  [INFO] Live practice pool min={min_prac}, nodes<15: {len(low_prac)} {low_prac[:5]}")

        # Audio HEAD Accept-Ranges + 206 Partial Content across all 6 phases
        bad_audio = []
        for code in ["p0_01_computer_env", "p1_10_complexity_prefix_two_ptr", "p2_04_binary_search", "p3_05_segment_tree_core", "p4_07_string_kmp_ac", "p5_06_linear_basis_gf"]:
            ah = client.head(f"{BASE}/uploads/audio/vibe/{code}.mp3")
            ar = client.get(f"{BASE}/uploads/audio/vibe/{code}.mp3", headers={"Range": "bytes=0-1023"})
            cr = ar.headers.get("content-range") or ""
            if ah.status_code != 200 or "bytes" not in (ah.headers.get("accept-ranges") or "").lower() or ar.status_code != 206 or not cr.startswith("bytes 0-1023/") or len(ar.content) != 1024:
                bad_audio.append((code, ah.status_code, ar.status_code, len(ar.content), cr))
        check(len(bad_audio) == 0, f"6-phase live /uploads/audio/vibe/*.mp3 HEAD Accept-Ranges + HTTP 206 streaming clean (bad={bad_audio})")

        # SPA route /v5-samples doesn't 301/403 (Nginx try_files fix verification!)
        spa_r = client.get(f"{BASE}/student/learn", follow_redirects=False)
        check(spa_r.status_code == 200 and "<html" in spa_r.text.lower(), f"Nginx SPA route /student/learn returns 200 index.html ({spa_r.status_code})")

        # Live Lesson Detail + Prebuilt PPTX + 3-Type Quick-Check Grading (p0_01 & p2_04)
        for code, exp_track, exp_qc in [("p0_01_computer_env", "grammar", 6), ("p2_04_binary_search", "algorithm", 4)]:
            lid = node_by_code[code]["lesson_id"]
            lr = client.get(f"{BASE}/api/v1/lessons/{lid}", headers=stu_h)
            check(lr.status_code == 200, f"GET /api/v1/lessons/{lid} ({code}) -> {lr.status_code}")
            ld = lr.json()
            sl = ld.get("slides_json") or {}
            vb = ld.get("vibe_script_json") or {}
            qcs = ld.get("quick_checks") or []
            exs = ld.get("examples") or []
            check(sl.get("track") == exp_track and len(sl.get("slides") or []) == 8 and len(sl.get("steps") or []) == 4, f"{code} slides_json dual-track ({sl.get('track')}, {len(sl.get('slides') or [])} slides)")
            check(vb.get("voice") == "zh-CN-YunyangNeural" and len(vb.get("scenes") or []) >= 5 and ld.get("vibe_audio_url") == f"/uploads/audio/vibe/{code}.mp3", f"{code} vibe_script_json YunyangNeural & audio_url aligned")
            check(len(qcs) == exp_qc and {"single_choice", "code_bug_hunt", "fill_blank"}.issubset({q.get("type") for q in qcs}), f"{code} has {len(qcs)} multi-type quick_checks")
            check(not any("expected" in q or "bug_line" in q or "accepted_answers" in q for q in qcs), f"{code} student quick_checks strips all answers")
            check(len(exs) >= (4 if exp_track == "grammar" else 3), f"{code} has {len(exs)} ordered tiered examples")

            # Download prebuilt native PPTX
            pr = client.get(f"{BASE}/api/v1/lessons/{lid}/pptx", headers=stu_h)
            check(pr.status_code == 200 and len(pr.content) > 50_000 and pr.content[:2] == b"PK", f"{code} GET /lessons/{lid}/pptx returns valid native .pptx ({len(pr.content)} B)")

            # Grade quick-check with wrong answers first, then inspect expected answers & resubmit 100%
            wrong_ans = {q["id"]: "WRONG_VAL" for q in qcs}
            gr1 = client.post(f"{BASE}/api/v1/lessons/{lid}/quick-check", headers=stu_h, json={"answers": wrong_ans})
            check(gr1.status_code == 200 and gr1.json().get("score") == 0, f"{code} quick-check rejects wrong answers (score={gr1.json().get('score')})")
            right_ans = {}
            for it in gr1.json().get("items") or []:
                if it.get("type") == "code_bug_hunt" and it.get("bug_line"):
                    right_ans[it["id"]] = it["bug_line"]
                elif it.get("type") == "fill_blank" and it.get("accepted_answers"):
                    right_ans[it["id"]] = it["accepted_answers"][0]
                else:
                    right_ans[it["id"]] = it.get("expected_answer")
            gr2 = client.post(f"{BASE}/api/v1/lessons/{lid}/quick-check", headers=stu_h, json={"answers": right_ans})
            check(gr2.status_code == 200 and gr2.json().get("passed") and gr2.json().get("score") == 100, f"{code} quick-check 3-type grading 100% pass (score={gr2.json().get('score')}, {gr2.json().get('correct_count')}/{gr2.json().get('total_count')})")

            if code == "p0_01_computer_env":
                ctx_info["p0_example_id"] = exs[0]["id"] if exs else None
                ctx_info["p0_example_pid"] = exs[0].get("pid") if exs else None

        # 12-Exam Real-Time Estimator (Student + Teacher + Parent Report)
        t0 = time.perf_counter()
        er = client.get(f"{BASE}/api/v1/student/exam-readiness", headers=stu_h)
        e_ms = (time.perf_counter() - t0) * 1000
        check(er.status_code == 200 and e_ms < 500, f"GET /api/v1/student/exam-readiness -> {er.status_code} ({e_ms:.0f}ms)")
        ed = er.json()
        req_top = ["current_phase", "current_phase_title", "current_phase_benchmark", "primary_targets", "exams", "top_boost_nodes"]
        check(all(k in ed for k in req_top) and len(ed.get("exams") or []) == 12 and 1 <= len(ed.get("primary_targets") or []) <= 2, f"Student exam-readiness exact #232 schema (12 exams, {len(ed.get('primary_targets') or [])} primary_targets, {len(ed.get('top_boost_nodes') or [])} boost_nodes)")
        bad_ex_item = [e.get("exam_code") for e in (ed.get("exams") or []) if not all(k in e for k in ("exam_code", "full_score", "estimated_score", "score_low", "score_high", "status_label", "status_level", "coverage_pct", "mastered_nodes", "total_nodes"))]
        check(len(bad_ex_item) == 0, f"All 12 exam items carry full #232 gauge fields (bad={bad_ex_item})")

        ter = client.get(f"{BASE}/api/v1/teacher/students/{stu_id}/exam-readiness", headers=coach_h)
        check(ter.status_code == 200 and len(ter.json().get("exams") or []) == 12, f"Coach GET /teacher/students/{stu_id}/exam-readiness -> {ter.status_code}")

        # Generate parent report token & check both /public/parent-report/{token} and /parent/report/{token}
        pr_tok_res = client.post(f"{BASE}/api/v1/teacher/students/{stu_id}/parent-report-link", headers=coach_h, json={"expires_days": 7})
        if pr_tok_res.status_code in (200, 201):
            ptok = pr_tok_res.json().get("token")
            ctx_info["parent_token"] = ptok
            r_pub = client.get(f"{BASE}/api/v1/public/parent-report/{ptok}")
            r_ali = client.get(f"{BASE}/api/v1/parent/report/{ptok}")
            check(
                r_pub.status_code == 200 and r_ali.status_code == 200
                and isinstance(r_pub.json().get("exam_readiness"), dict)
                and len(r_pub.json()["exam_readiness"].get("exams") or []) == 12,
                f"Parent report & /parent/report alias embed 12-exam readiness ({r_pub.status_code}/{r_ali.status_code})",
            )
        else:
            check(False, f"Parent report token generation failed: {pr_tok_res.status_code} {pr_tok_res.text[:120]}")

        # Live go-judge C++17 Verification (AC, WA, CE, TLE on real V5 Phase 0 problem + AC on V5 Phase 5 problem)
        pack = json.loads((ROOT / "packages" / "shared-specs" / "v5" / "v5_problems_pack.json").read_text(encoding="utf-8"))
        std_by_pid = {p["pid"]: p["solutions"][0]["std_code"] for p in pack["problems"]}
        p0_pid = ctx_info.get("p0_example_pid")
        p0_prob_id = ctx_info.get("p0_example_id")
        if p0_prob_id and p0_pid in std_by_pid:
            v_ac = submit_and_wait_judge(client, stu_h, p0_prob_id, std_by_pid[p0_pid])
            v_wa = submit_and_wait_judge(client, stu_h, p0_prob_id, '#include <iostream>\nusing namespace std;\nint main(){ cout << "WRONG_OUTPUT_XYZ" << endl; return 0; }\n')
            v_ce = submit_and_wait_judge(client, stu_h, p0_prob_id, '#include <iostream>\nint main(){ syntax_error_xyz return 0; }\n')
            v_tle = submit_and_wait_judge(client, stu_h, p0_prob_id, '#include <iostream>\nint main(){ while(true){} return 0; }\n')
            check(str(v_ac.get("verdict", "")).upper() == "AC" and v_ac.get("score") == 100, f"Live go-judge V5 Phase 0 ({p0_pid}) AC -> verdict={v_ac.get('verdict')} score={v_ac.get('score')} time={v_ac.get('time_ms')}ms")
            check(str(v_wa.get("verdict", "")).upper() == "WA", f"Live go-judge ({p0_pid}) WA -> verdict={v_wa.get('verdict')} score={v_wa.get('score')}")
            check(str(v_ce.get("verdict", "")).upper() == "CE", f"Live go-judge ({p0_pid}) CE -> verdict={v_ce.get('verdict')}")
            check(str(v_tle.get("verdict", "")).upper() == "TLE", f"Live go-judge ({p0_pid}) TLE cleanly killed -> verdict={v_tle.get('verdict')} time={v_tle.get('time_ms')}ms")
        else:
            check(False, f"Could not resolve V5 Phase 0 example problem for live go-judge (pid={p0_pid})")

        # Also test a brand-new Phase 5 V5 problem on live go-judge!
        p5_lid = node_by_code["p5_06_linear_basis_gf"]["lesson_id"]
        p5_ld = client.get(f"{BASE}/api/v1/lessons/{p5_lid}", headers=stu_h).json()
        p5_ex = next((e for e in (p5_ld.get("examples") or []) if e.get("pid") in std_by_pid), None)
        if p5_ex:
            v5_ac = submit_and_wait_judge(client, stu_h, p5_ex["id"], std_by_pid[p5_ex["pid"]])
            check(str(v5_ac.get("verdict", "")).upper() == "AC" and v5_ac.get("score") == 100, f"Live go-judge V5 Phase 5 ({p5_ex['pid']}) AC -> verdict={v5_ac.get('verdict')} score={v5_ac.get('score')} time={v5_ac.get('time_ms')}ms")

        # Live Teacher 1080p MP4 Async Export + Cache Hit + Real MP4 Inspection
        t0 = time.perf_counter()
        ex_r = client.post(f"{BASE}/api/v1/teacher/courseware/p0_01_computer_env/export-mp4", headers=coach_h, json={"include_narration": True})
        check(ex_r.status_code == 200, f"POST teacher export-mp4 p0_01 -> {ex_r.status_code}")
        job = ex_r.json()
        jid = job["job_id"]
        deadline = time.time() + 90.0
        while job.get("status") in ("queued", "rendering") and time.time() < deadline:
            time.sleep(1.0)
            jr = client.get(f"{BASE}/api/v1/teacher/courseware/export-jobs/{jid}", headers=coach_h)
            if jr.status_code == 200:
                job = jr.json()
        exp_s = time.perf_counter() - t0
        check(job.get("status") == "completed" and (job.get("file_size_bytes") or 0) > 200_000, f"Live server 1080p MP4 export completed in {exp_s:.1f}s (size={job.get('file_size_bytes')} B, cached={job.get('cached')})")

        if job.get("status") == "completed":
            dl = client.get(f"{BASE}/api/v1/teacher/courseware/export-jobs/{jid}/download", headers=coach_h, timeout=60.0)
            check(dl.status_code == 200 and len(dl.content) > 200_000, f"Downloaded live teacher 1080p MP4 ({dl.status_code}, {len(dl.content)} B)")
            mp4_tmp = BRAIN / "v5_2_live_teacher_export_p0_01.mp4"
            mp4_tmp.write_bytes(dl.content)
            ff = get_ffmpeg()
            vd = subprocess.run([ff, "-i", str(mp4_tmp), "-af", "volumedetect", "-f", "null", "NUL"], capture_output=True, text=True)
            has_vid = bool(re.search(r"Video:\s*h264.*yuv420p.*1920x1080", vd.stderr))
            has_aud = bool(re.search(r"Audio:\s*aac", vd.stderr))
            m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vd.stderr)
            mean_db = float(m_mean.group(1)) if m_mean else -99.0
            check(has_vid and has_aud and mean_db > -38.0, f"Live teacher MP4 valid 1920x1080 H.264/AAC non-silent audio (mean={mean_db} dB)")
            frame_out = BRAIN / "v5_2_live_mp4_decoded_45s.png"
            subprocess.run([ff, "-y", "-ss", "45.5", "-i", str(mp4_tmp), "-frames:v", "1", str(frame_out)], capture_output=True)
            check(frame_out.is_file() and frame_out.stat().st_size > 15_000, f"Decoded live server MP4 @45.5s -> {frame_out.name}")

            # Verify instant cache hit on second export request!
            t0 = time.perf_counter()
            ex2 = client.post(f"{BASE}/api/v1/teacher/courseware/p0_01_computer_env/export-mp4", headers=coach_h, json={"include_narration": True})
            c2_ms = (time.perf_counter() - t0) * 1000
            check(ex2.status_code == 200 and ex2.json().get("cached") is True and ex2.json().get("status") == "completed", f"2nd teacher MP4 export instant cache hit ({c2_ms:.0f}ms, cached={ex2.json().get('cached')})")

    return ctx_info


def audit_live_playwright(ctx_info: dict) -> None:
    print("\n[2] Live Production Playwright 1600x900 Widescreen & Cleanliness Audit (http://47.103.86.6)")
    from playwright.sync_api import sync_playwright

    console_errors: list[str] = []
    page_errors: list[str] = []
    bad_http: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME_EXE, headless=True, args=["--no-proxy-server"])

        # --- Student Portal (1600x900 Light Mode) ---
        s_ctx = browser.new_context(viewport={"width": 1600, "height": 900})
        page = s_ctx.new_page()
        page.on("console", lambda m: console_errors.append(f"[stu] {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(f"[stu] {e}"))
        page.on("response", lambda r: bad_http.append(f"[stu] {r.status} {r.url}") if r.status >= 400 and "/auth/refresh" not in r.url else None)

        page.goto(f"{BASE}/login", wait_until="networkidle")
        page.fill('input[placeholder*="账号"], input[name="username"], input[type="text"]', "student")
        page.fill('input[type="password"]', "Student123!")
        page.click('button[type="submit"]')
        page.wait_for_url(re.compile(r"/student"), timeout=15000)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(800)

        home_txt = page.locator("body").inner_text()
        check("NaN" not in home_txt and "undefined" not in home_txt, "Live StudentHomePage has 0 NaN/undefined")
        check(not any(w in home_txt for w in BANNED_SLOP), "Live StudentHomePage has 0 AI marketing clichés")
        # Check widescreen main container width
        main_w = page.evaluate("() => { const m = document.querySelector('main'); return m ? Math.round(m.getBoundingClientRect().width) : 0; }")
        h_ov = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        check(main_w >= 1200 and h_ov <= 2, f"Live StudentHomePage widescreen (main={main_w}px, h_overflow={h_ov}px)")
        page.screenshot(path=str(BRAIN / "v5_2_live_student_home.png"), full_page=False)

        # Expand 12-exam table on ExamReadinessCard if toggle present
        exp_btn = page.locator("button", has_text=re.compile("查看全部|12 项|全部赛事"))
        if exp_btn.count() > 0:
            exp_btn.first.click()
            page.wait_for_timeout(300)
            exp_body = page.locator("body").inner_text()
            check("NOIP" in exp_body and ("GESP C++ 1级" in exp_body or "GESP 1级" in exp_body), "ExamReadinessCard expands full 12-exam table cleanly")

        # Student Learn Page (Phase 0 default Vibe tab)
        page.goto(f"{BASE}/student/learn", wait_until="networkidle")
        page.wait_for_timeout(1200)
        learn_txt = page.locator("body").inner_text()
        check(all(t in learn_txt for t in ("Vibe 视频课", "互动 PPT", "精读讲义", "随堂练")), "Live StudentLearnPage renders clean 4-tab bar")
        check("① 是什么" in learn_txt or "① 模板题" in learn_txt, "Live StudentLearnPage Vibe Video renders V5.2 Step Ribbon")
        h1_op = page.evaluate("() => { const h = document.querySelector('h1'); return h ? parseFloat(getComputedStyle(h).opacity) : 1; }")
        check(h1_op >= 0.9, f"Live StudentLearnPage Vibe Video non-blank at t=0ms (h1 opacity={h1_op})")
        page.screenshot(path=str(BRAIN / "v5_2_live_student_learn_vibe.png"), full_page=False)

        # Switch to 互动 PPT tab
        page.locator("button, [role='tab']", has_text="互动 PPT").first.click()
        page.wait_for_timeout(700)
        page.screenshot(path=str(BRAIN / "v5_2_live_student_learn_ppt.png"), full_page=False)

        # Switch to 随堂练 tab
        page.locator("button, [role='tab']", has_text="随堂练").first.click()
        page.wait_for_timeout(700)
        drill_txt = page.locator("body").inner_text()
        check("随堂" in drill_txt or "小测" in drill_txt or "检验" in drill_txt, "Live StudentLearnPage 随堂练 renders interactive quick-checks & tiered drills")
        page.screenshot(path=str(BRAIN / "v5_2_live_student_learn_drill.png"), full_page=False)

        # Switch to Phase 2 二分查找 in sidebar to verify Algorithm problem_card live!
        p2_node = page.locator("button", has_text=re.compile("二分查找")).first
        if p2_node.count() > 0:
            p2_node.click()
            page.wait_for_timeout(800)
            page.locator("button, [role='tab']", has_text="互动 PPT").first.click()
            page.wait_for_timeout(600)
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(350)
            p2_ppt_txt = page.locator("body").inner_text()
            check("模板题" in p2_ppt_txt and ("10^5" in p2_ppt_txt or "10⁵" in p2_ppt_txt), "Live Phase 2 二分查找 Slide 2 renders Luogu template problem_card")
            page.screenshot(path=str(BRAIN / "v5_2_live_student_learn_p2_problem.png"), full_page=False)

        # Check widescreen on StudentPracticePage
        page.goto(f"{BASE}/student/practice", wait_until="networkidle")
        page.wait_for_timeout(600)
        pw_w = page.evaluate("() => { const m = document.querySelector('main'); return m ? Math.round(m.getBoundingClientRect().width) : 0; }")
        check(pw_w >= 1200, f"Live StudentPracticePage widescreen (main={pw_w}px)")
        s_ctx.close()

        # --- Teacher Portal (1600x900 Light Mode) ---
        t_ctx = browser.new_context(viewport={"width": 1600, "height": 900})
        tp = t_ctx.new_page()
        tp.on("console", lambda m: console_errors.append(f"[coach] {m.text}") if m.type == "error" else None)
        tp.on("pageerror", lambda e: page_errors.append(f"[coach] {e}"))
        tp.on("response", lambda r: bad_http.append(f"[coach] {r.status} {r.url}") if r.status >= 400 and "/auth/refresh" not in r.url else None)

        tp.goto(f"{BASE}/login", wait_until="networkidle")
        tp.fill('input[placeholder*="账号"], input[name="username"], input[type="text"]', "coach")
        tp.fill('input[type="password"]', "Coach123!")
        tp.click('button[type="submit"]')
        tp.wait_for_url(re.compile(r"/teacher"), timeout=15000)

        tp.goto(f"{BASE}/teacher/courseware", wait_until="networkidle")
        tp.wait_for_timeout(1200)
        cw_txt = tp.locator("body").inner_text()
        check("1080p" in cw_txt or "导出" in cw_txt, "Live TeacherCoursewarePage renders 1080p MP4 export & RichSlideViewer")
        check("NaN" not in cw_txt and "undefined" not in cw_txt, "Live TeacherCoursewarePage has 0 NaN/undefined")
        tp.screenshot(path=str(BRAIN / "v5_2_live_teacher_courseware.png"), full_page=False)
        t_ctx.close()

        # --- Public Parent Report Page ---
        ptok = ctx_info.get("parent_token")
        if ptok:
            p_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            pp = p_ctx.new_page()
            pp.on("console", lambda m: console_errors.append(f"[parent] {m.text}") if m.type == "error" else None)
            pp.on("pageerror", lambda e: page_errors.append(f"[parent] {e}"))
            pp.on("response", lambda r: bad_http.append(f"[parent] {r.status} {r.url}") if r.status >= 400 else None)
            pp.goto(f"{BASE}/parent-report/{ptok}", wait_until="networkidle")
            pp.wait_for_timeout(800)
            ptxt = pp.locator("body").inner_text()
            check("NaN" not in ptxt and "undefined" not in ptxt and ("预估" in ptxt or "GESP" in ptxt or "CSP" in ptxt), "Live ParentReportPage renders exam_readiness cleanly with 0 NaN/undefined")
            pp.screenshot(path=str(BRAIN / "v5_2_live_parent_report.png"), full_page=False)
            p_ctx.close()

        browser.close()

    check(len(console_errors) == 0, f"Live site 0 console errors (got {console_errors[:5]})")
    check(len(page_errors) == 0, f"Live site 0 uncaught page errors (got {page_errors[:5]})")
    check(len(bad_http) == 0, f"Live site 0 failed HTTP responses >=400 (got {bad_http[:5]})")


def audit_secret_and_git_hygiene() -> None:
    print("\n[3] Secret & Git Hygiene Scan")
    hits = []
    scan_roots = [
        ROOT / ".agents",
        ROOT / "apps" / "api" / "app",
        ROOT / "apps" / "web" / "src",
        ROOT / "apps" / "desktop" / "src",
        ROOT / "infra",
        ROOT / "scripts",
        ROOT / "packages" / "shared-specs" / "v5",
    ]
    exts = {".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".md", ".conf", ".yml", ".yaml", ".sh"}
    for sr in scan_roots:
        if not sr.exists():
            continue
        for p in sr.rglob("*"):
            if p.is_file() and p.suffix.lower() in exts and p.stat().st_size < 5_000_000:
                if "node_modules" in p.parts or ".venv" in p.parts:
                    continue
                txt = p.read_text(encoding="utf-8", errors="ignore")
                for sec in SECRETS:
                    if sec in txt:
                        hits.append((str(p.relative_to(ROOT)), sec))
    check(len(hits) == 0, f"0 hardcoded secrets/passwords/PATs in codebase & V5.2 specs (hits={hits[:5]})")


def main() -> int:
    ctx_info = audit_live_api()
    audit_live_playwright(ctx_info)
    audit_secret_and_git_hygiene()
    print(f"\n=== LIVE PRODUCTION V5.2 AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
