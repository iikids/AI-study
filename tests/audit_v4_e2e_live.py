"""Comprehensive V4 Live E2E Audit: Anti-AI-Slop 68 Lessons, Keyboard Dojo,
Learn-by-Doing Interactive Examples + Plain-Chinese Error Translator, and 13/14-Tier Smart Exam Engine.

Targets live http://47.103.86.6 with trust_env=False.
"""
from __future__ import annotations

import io
import os
import statistics
import sys
import time
import uuid
import zipfile
from typing import Any

import httpx

BASE_URL = os.environ.get("AUDIT_BASE_URL", "http://47.103.86.6").rstrip("/")
API = f"{BASE_URL}/api/v1"

BANNED_ALL = [
    "暴力瓶颈",
    "痛点引入",
    "综上所述",
    "总而言之",
    "不难发现",
    "由此可见",
    "范式",
    "赋能",
    "acwing",
]
BANNED_P0_EXTRA = [
    "时间复杂度",
    "空间复杂度",
    "复杂度",
    "渐近",
    "o(n",
    "o(log",
    "o(1)",
]
OFFICIAL_LEVELS = {
    "gesp_1",
    "gesp_2",
    "gesp_3",
    "gesp_4",
    "gesp_5",
    "gesp_6",
    "gesp_7",
    "gesp_8",
    "csp_j_prelim",
    "csp_j_final",
    "csp_s_prelim",
    "csp_s_final",
    "noip",
    "provincial",
}

FAILURES: list[str] = []
LATENCIES: dict[str, dict[str, float]] = {}


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def login(client: httpx.Client, username: str, password: str) -> tuple[str, dict[str, Any]]:
    r = client.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"Login failed for {username}: {r.status_code} {r.text[:240]}"
    d = r.json()
    return d["access_token"], d["user"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bench(client: httpx.Client, name: str, url: str, headers: dict[str, str], runs: int = 7) -> dict[str, Any]:
    r0 = client.get(url, headers=headers)
    check(r0.status_code == 200, f"Warmup {name} -> HTTP {r0.status_code}")
    times_ms: list[float] = []
    last_json: dict[str, Any] = r0.json() if r0.status_code == 200 else {}
    for _ in range(runs):
        t0 = time.perf_counter()
        r = client.get(url, headers=headers)
        times_ms.append((time.perf_counter() - t0) * 1000.0)
        if r.status_code == 200:
            last_json = r.json()
    p50 = round(statistics.median(times_ms), 1)
    p95 = round(sorted(times_ms)[min(len(times_ms) - 1, int(len(times_ms) * 0.95))], 1)
    LATENCIES[name] = {"p50_ms": p50, "p95_ms": p95, "min_ms": round(min(times_ms), 1)}
    print(f"  [LAT] {name}: p50={p50}ms, p95={p95}ms, min={round(min(times_ms), 1)}ms")
    return last_json


def main() -> int:
    print(f"=== V4 Live E2E Audit against {BASE_URL} ===")
    client = httpx.Client(timeout=90.0, trust_env=False)
    tag = uuid.uuid4().hex[:6]
    temp_user_ids: list[str] = []

    try:
        admin_tok, _ = login(client, "admin", "Admin123!")
        coach_tok, _ = login(client, "coach", "Coach123!")
        stu_tok, stu_u = login(client, "student", "Student123!")
        stu2_tok, stu2_u = login(client, "student2", "Student123!")

        # Create a clean fresh student for deterministic try-before-solution & targeted push checks
        fresh_uname = f"v4_stu_{tag}"
        fresh_pw = "FreshPass123!"
        r_cu = client.post(
            f"{API}/console/users",
            headers=auth_headers(admin_tok),
            json={
                "username": fresh_uname,
                "password": fresh_pw,
                "display_name": f"V4测试生-{tag}",
                "role": "student",
                "enabled_competitions": ["oi"],
                "assigned_track_code": "oi_cpp_0",
                "season_years": 1,
            },
        )
        assert r_cu.status_code in (200, 201), f"Create fresh student failed: {r_cu.status_code} {r_cu.text[:200]}"
        fresh_u = r_cu.json()
        temp_user_ids.append(fresh_u["id"])
        fresh_tok, _ = login(client, fresh_uname, fresh_pw)

        # ------------------------------------------------------------------
        # 1. Anti-AI-Slop & Human-Teacher Courseware Audit (ALL 68 Live Lessons)
        # ------------------------------------------------------------------
        print("\n[1] Anti-AI-Slop & Human-Teacher Courseware Audit (ALL 68 Live Nodes)")
        tcurr = bench(client, "GET /teacher/curriculum-68", f"{API}/teacher/curriculum-68", auth_headers(coach_tok))
        all_nodes = [n for p in (tcurr.get("phases") or []) for n in (p.get("nodes") or [])]
        check(len(all_nodes) == 68, f"68 canonical nodes live (got {len(all_nodes)})")

        skip_cw = os.environ.get("SKIP_COURSEWARE_CHECK", "0") == "1"
        cliche_hits: list[str] = []
        p0_too_long: list[str] = []
        p0_jargon: list[str] = []
        p25_too_thin: list[str] = []
        missing_pptx: list[str] = []
        bad_slides: list[str] = []

        sample_lessons_by_phase: dict[int, dict[str, Any]] = {}

        for nd in all_nodes:
            code = nd["code"]
            phase = int(nd["phase"])
            lid = nd.get("lesson_id")
            if skip_cw:
                if phase not in sample_lessons_by_phase and phase in (0, 2, 5):
                    rl = client.get(f"{API}/lessons/{lid}", headers=auth_headers(coach_tok))
                    if rl.status_code == 200:
                        sample_lessons_by_phase[phase] = {"node": nd, "lesson": rl.json()}
                continue
            if not nd.get("has_pptx"):
                missing_pptx.append(code)
            sc = int(nd.get("slides_count") or 0)
            if phase == 0:
                if not (8 <= sc <= 12):
                    bad_slides.append(f"{code}:{sc}")
            else:
                if not (9 <= sc <= 14):
                    bad_slides.append(f"{code}:{sc}")

            rl = client.get(f"{API}/lessons/{lid}", headers=auth_headers(coach_tok))
            if rl.status_code != 200:
                cliche_hits.append(f"{code}:HTTP{rl.status_code}")
                continue
            les = rl.json()
            if phase not in sample_lessons_by_phase:
                sample_lessons_by_phase[phase] = {"node": nd, "lesson": les}
            km = les.get("knowledge_md") or ""
            sm = les.get("slides_md") or ""
            st = les.get("story_md") or ""
            combined_low = (km + "\n" + sm + "\n" + st).lower()

            for w in BANNED_ALL:
                if w in combined_low:
                    cliche_hits.append(f"{code}:{w}")
                    break

            if phase == 0:
                if len(km) > 1500:
                    p0_too_long.append(f"{code}:{len(km)}")
                for w in BANNED_P0_EXTRA:
                    if w in combined_low:
                        p0_jargon.append(f"{code}:{w}")
                        break
            elif phase >= 2:
                if len(km) < 1500:
                    p25_too_thin.append(f"{code}:{len(km)}")

        if not skip_cw:
            check(len(cliche_hits) == 0, f"0 banned AI-slop clichés across all 68 live lessons (hits={cliche_hits[:6]})")
            check(len(p0_too_long) == 0, f"All 12 Phase 0 handouts concise <= 1500 chars (over={p0_too_long[:5]})")
            check(len(p0_jargon) == 0, f"All 12 Phase 0 handouts have ZERO complexity jargon (hits={p0_jargon[:5]})")
            check(len(p25_too_thin) == 0, f"All Phase 2-5 handouts have coach depth >= 1500 chars (thin={p25_too_thin[:5]})")
            check(len(missing_pptx) == 0, f"68/68 nodes have rebuilt .pptx available (missing={missing_pptx[:5]})")
            check(len(bad_slides) == 0, f"68/68 nodes within clean slide count bounds (bad={bad_slides[:5]})")

            # Verify rebuilt .pptx downloads across P0, P2, P5 are valid multi-slide Office OpenXML ZIPs
            for ph in (0, 2, 5):
                entry = sample_lessons_by_phase.get(ph)
                if entry:
                    lid = entry["node"]["lesson_id"]
                    rp = client.get(f"{API}/lessons/{lid}/pptx", headers=auth_headers(stu_tok))
                    ok_zip = False
                    n_xml = 0
                    if rp.status_code == 200 and len(rp.content) > 12000:
                        zf = zipfile.ZipFile(io.BytesIO(rp.content))
                        n_xml = len([x for x in zf.namelist() if x.startswith("ppt/slides/slide") and x.endswith(".xml")])
                        ok_zip = n_xml >= (8 if ph == 0 else 10)
                    check(ok_zip, f"Phase {ph} rebuilt .pptx ({entry['node']['code']}): HTTP {rp.status_code}, {len(rp.content)} B, {n_xml} XML slides")
        else:
            print("  [INFO] SKIP_COURSEWARE_CHECK=1 (running functional V4 checks before courseware_68_human sync)")

        # ------------------------------------------------------------------
        # 2. Phase 0 Keyboard Dojo Progress API
        # ------------------------------------------------------------------
        print("\n[2] Phase 0 Keyboard Dojo Progress API")
        r_kb0 = client.get(f"{API}/student/keyboard-progress", headers=auth_headers(fresh_tok))
        check(r_kb0.status_code == 200 and r_kb0.json().get("completed_count") == 0, f"Fresh student keyboard-progress starts at 0/4 ({r_kb0.status_code})")

        r_kb_fail = client.post(
            f"{API}/student/keyboard-progress",
            headers=auth_headers(fresh_tok),
            json={"stage_code": "stage_1_keywords", "wpm": 25, "accuracy": 82.0},
        )
        check(r_kb_fail.status_code == 200 and r_kb_fail.json().get("stage", r_kb_fail.json()).get("passed") is False, "Accuracy 82% (<90%) does not auto-pass stage")

        r_kb_pass = client.post(
            f"{API}/student/keyboard-progress",
            headers=auth_headers(fresh_tok),
            json={"stage_code": "stage_1_keywords", "wpm": 38, "accuracy": 96.5},
        )
        check(r_kb_pass.status_code == 200 and r_kb_pass.json().get("completed_count") == 1, f"Accuracy 96.5% passes stage_1_keywords (completed={r_kb_pass.json().get('completed_count')})")

        # Subsequent lower score must preserve passed=True and best_wpm/best_accuracy
        client.post(
            f"{API}/student/keyboard-progress",
            headers=auth_headers(fresh_tok),
            json={"stage_code": "stage_1_keywords", "wpm": 18, "accuracy": 75.0},
        )
        r_kb_after = client.get(f"{API}/student/keyboard-progress", headers=auth_headers(fresh_tok)).json()
        st1 = next((s for s in (r_kb_after.get("stages") or []) if s.get("stage_code") == "stage_1_keywords"), {})
        check(
            st1.get("passed") is True and (st1.get("best_wpm") or 0) >= 38 and (st1.get("best_accuracy") or 0) >= 96.0,
            f"Keyboard progress preserves passed=True & best scores: {st1}",
        )

        # ------------------------------------------------------------------
        # 3. Learn-by-Doing Interactive Example Runner + Plain-Chinese C++ Error Translator
        # ------------------------------------------------------------------
        print("\n[3] Learn-by-Doing Interactive Example Runner + Plain-Chinese C++ Error Translator")
        # Pick a Phase 0 or Phase 1 lesson that has an example with verified std_code
        p0_lesson_id = sample_lessons_by_phase[0]["node"]["lesson_id"]
        coach_les = client.get(f"{API}/lessons/{p0_lesson_id}", headers=auth_headers(coach_tok)).json()
        ex_list_coach = coach_les.get("examples") or []
        target_ex_coach = next((e for e in ex_list_coach if any(s.get("std_code") for s in (e.get("solutions") or []))), None)
        if target_ex_coach is None:
            # Fallback to Phase 2 sample
            p0_lesson_id = sample_lessons_by_phase[2]["node"]["lesson_id"]
            coach_les = client.get(f"{API}/lessons/{p0_lesson_id}", headers=auth_headers(coach_tok)).json()
            target_ex_coach = next((e for e in (coach_les.get("examples") or []) if any(s.get("std_code") for s in (e.get("solutions") or []))), None)

        assert target_ex_coach is not None, "Expected at least one lesson example with std_code"
        ex_pid = target_ex_coach["id"]
        std_code = next(s["std_code"] for s in target_ex_coach["solutions"] if s.get("std_code"))

        check(
            target_ex_coach.get("solution_unlocked") is True and bool(std_code),
            f"Teacher ALWAYS sees unlocked std_code on lesson example ({target_ex_coach.get('pid')})",
        )

        # Fresh student BEFORE first attempt -> solution_unlocked == False & std_code/six_part_analysis OMITTED!
        stu_les_before = client.get(f"{API}/lessons/{p0_lesson_id}", headers=auth_headers(fresh_tok)).json()
        ex_before = next((e for e in (stu_les_before.get("examples") or []) if e["id"] == ex_pid), {})
        sols_before = ex_before.get("solutions") or []
        check(
            ex_before.get("solution_unlocked") is False and ex_before.get("attempts_count") == 0,
            f"Fresh student sees solution_unlocked=False, attempts_count=0 before first submit",
        )
        check(
            not any(s.get("std_code") or s.get("six_part_analysis") for s in sols_before),
            "Locked student example strictly OMITS std_code & six_part_analysis",
        )

        # Hint endpoint (non-spoiler)
        r_hint = client.post(
            f"{API}/lessons/{p0_lesson_id}/examples/{ex_pid}/hint",
            headers=auth_headers(fresh_tok),
            json={"code": ""},
        )
        hint_txt = (r_hint.json() if r_hint.status_code == 200 else {}).get("hint") or ""
        check(
            r_hint.status_code == 200 and len(hint_txt) >= 8 and "#include" not in hint_txt,
            f"POST .../hint returns non-spoiler conceptual hint: {hint_txt[:70]}",
        )

        # Dry-run with Chinese semicolon `；` -> friendly_error.category == "chinese_punctuation"
        r_cn_run = client.post(
            f"{API}/lessons/{p0_lesson_id}/examples/{ex_pid}/run",
            headers=auth_headers(fresh_tok),
            json={
                "language": "cpp17",
                "code": "#include <iostream>\nint main() {\n    std::cout << 1；\n    return 0;\n}\n",
                "stdin": "",
            },
        )
        cn_fe = (r_cn_run.json() if r_cn_run.status_code == 200 else {}).get("friendly_error") or {}
        check(
            r_cn_run.status_code == 200 and cn_fe.get("category") == "chinese_punctuation",
            f"Dry-run Chinese punctuation detected cleanly: category={cn_fe.get('category')}, headline={cn_fe.get('headline')}",
        )

        # Submit broken C++ missing `;` -> CE + friendly_error + ai_error_hint + UNLOCKS solutions!
        r_ce_sub = client.post(
            f"{API}/lessons/{p0_lesson_id}/examples/{ex_pid}/submit",
            headers=auth_headers(fresh_tok),
            json={
                "language": "cpp17",
                "code": "#include <iostream>\nint main() {\n    int a = 1\n    std::cout << a;\n    return 0;\n}\n",
            },
        )
        ce_d = r_ce_sub.json() if r_ce_sub.status_code == 200 else {}
        ce_fe = ce_d.get("friendly_error") or {}
        check(
            r_ce_sub.status_code == 200
            and ce_d.get("verdict") == "CE"
            and ce_fe.get("category") == "missing_semicolon"
            and bool(ce_fe.get("headline"))
            and bool(ce_d.get("ai_error_hint")),
            f"Broken C++ submit -> CE + friendly_error ({ce_fe.get('headline')}) + ai_error_hint",
        )
        check(
            ce_d.get("solution_unlocked") is True
            and any(s.get("std_code") for s in (ce_d.get("solutions") or [])),
            "First submit immediately unlocks solution_unlocked=True & returns full std_code/six_part_analysis",
        )

        # Submit real verified std_code -> real Hydro AC 100/100!
        r_ac_sub = client.post(
            f"{API}/lessons/{p0_lesson_id}/examples/{ex_pid}/submit",
            headers=auth_headers(fresh_tok),
            json={"language": "cpp17", "code": std_code},
        )
        ac_d = r_ac_sub.json() if r_ac_sub.status_code == 200 else {}
        check(
            r_ac_sub.status_code == 200
            and ac_d.get("verdict") == "AC"
            and ac_d.get("score") == 100
            and ac_d.get("passed") is True
            and ac_d.get("friendly_error") is None,
            f"Valid C++17 example submit -> real Hydro AC 100/100 (time={ac_d.get('time_ms')}ms, passed={ac_d.get('passed')})",
        )

        # Verify GET /lessons/{id} now persists passed=True & solution_unlocked=True
        stu_les_after = client.get(f"{API}/lessons/{p0_lesson_id}", headers=auth_headers(fresh_tok)).json()
        ex_after = next((e for e in (stu_les_after.get("examples") or []) if e["id"] == ex_pid), {})
        check(
            ex_after.get("solution_unlocked") is True
            and ex_after.get("passed") is True
            and (ex_after.get("attempts_count") or 0) >= 2
            and any(s.get("std_code") for s in (ex_after.get("solutions") or [])),
            f"GET /lessons/{{id}} persists passed=True, solution_unlocked=True, attempts={ex_after.get('attempts_count')}",
        )

        # ------------------------------------------------------------------
        # 4. 13/14-Tier Official Smart Exam Engine (Student + Teacher Live)
        # ------------------------------------------------------------------
        print("\n[4] Official Smart Exam Engine (Student Personal + Teacher Draft/Swap/Push)")
        sc = bench(client, "GET /exams/student-center", f"{API}/exams/student-center", auth_headers(stu_tok))
        preset_levels = {p["exam_level"] for p in (sc.get("presets") or [])}
        check(
            OFFICIAL_LEVELS.issubset(preset_levels),
            f"Student exam center includes all 14 official levels (count={len(preset_levels)})",
        )
        check(
            bool(sc.get("recommended_level")) and isinstance(sc.get("teacher_assigned"), list) and isinstance(sc.get("my_smart_exams"), list),
            f"Student exam center cleanly splits teacher_assigned ({len(sc.get('teacher_assigned') or [])}) vs my_smart_exams ({len(sc.get('my_smart_exams') or [])}), rec={sc.get('recommended_level')}",
        )
        check(LATENCIES["GET /exams/student-center"]["p50_ms"] < 120.0, f"GET /exams/student-center p50 < 120ms ({LATENCIES['GET /exams/student-center']['p50_ms']}ms)")

        # Student smart-generate CSP-J Final (210 min, 400 pts, 4 unique coding problems)
        r_sg_csp = client.post(
            f"{API}/exams/smart-generate",
            headers=auth_headers(fresh_tok),
            json={"exam_level": "csp_j_final"},
        )
        sg_csp = r_sg_csp.json() if r_sg_csp.status_code in (200, 201) else {}
        csp_bp = sg_csp.get("paper_blueprint") or []
        csp_pids = [s["problem_id"] for s in csp_bp]
        check(
            r_sg_csp.status_code in (200, 201)
            and sg_csp.get("source_type") == "smart_personal"
            and sg_csp.get("duration_minutes") == 210
            and sg_csp.get("total_score") == 400
            and len(csp_pids) == 4
            and len(set(csp_pids)) == 4,
            f"Student smart-generate csp_j_final: 210m, 400pts, 4/4 unique coding slots",
        )

        # Student smart-generate GESP 4 (120 min, 100 pts, objective + 2 coding)
        r_sg_g4 = client.post(
            f"{API}/exams/smart-generate",
            headers=auth_headers(fresh_tok),
            json={"exam_level": "gesp_4"},
        )
        sg_g4 = r_sg_g4.json() if r_sg_g4.status_code in (200, 201) else {}
        g4_bp = sg_g4.get("paper_blueprint") or []
        g4_pids = [s["problem_id"] for s in g4_bp]
        check(
            r_sg_g4.status_code in (200, 201)
            and sg_g4.get("duration_minutes") == 120
            and sg_g4.get("total_score") == 100
            and len(g4_pids) == len(set(g4_pids))
            and len(g4_pids) >= 2,
            f"Student smart-generate gesp_4: 120m, 100pts, {len(g4_pids)} unique slots (kinds={[s.get('kind') for s in g4_bp]})",
        )

        # Cross-student IDOR guard on personal smart exam!
        r_idor_ex = client.post(
            f"{API}/exams/{sg_csp['id']}/start",
            headers=auth_headers(stu2_tok),
        )
        check(
            r_idor_ex.status_code in (403, 404),
            f"Cross-student IDOR on personal smart exam strictly blocked ({r_idor_ex.status_code})",
        )

        # Start & submit student's own personal smart exam -> verify report includes official pass/award lines!
        r_ex_start = client.post(f"{API}/exams/{sg_csp['id']}/start", headers=auth_headers(fresh_tok))
        check(r_ex_start.status_code in (200, 201), f"Start personal smart exam -> {r_ex_start.status_code}")
        att_id = r_ex_start.json().get("attempt_id")
        r_ex_sub = client.post(
            f"{API}/exams/{sg_csp['id']}/submit",
            headers=auth_headers(fresh_tok),
            json={"attempt_id": att_id, "answers": {}},
        )
        ex_rep = r_ex_sub.json() if r_ex_sub.status_code == 200 else {}
        check(
            r_ex_sub.status_code == 200
            and ex_rep.get("exam_level") == "csp_j_final"
            and ex_rep.get("pass_line") == 180
            and ex_rep.get("award_line") == 260
            and bool(ex_rep.get("evaluation_badge")),
            f"Smart exam submit report includes official lines & badge: level={ex_rep.get('exam_level')}, pass={ex_rep.get('pass_line')}, award={ex_rep.get('award_line')}, badge={ex_rep.get('evaluation_badge')}",
        )

        # Teacher Smart Exam RBAC + Draft -> Slot Replace -> Patch -> Targeted Push
        check(
            client.get(f"{API}/teacher/exams/presets", headers=auth_headers(fresh_tok)).status_code == 403,
            "Student strictly blocked (403) from /teacher/exams/presets",
        )
        check(
            client.post(f"{API}/teacher/exams/smart-draft", headers=auth_headers(fresh_tok), json={"exam_level": "gesp_4"}).status_code == 403,
            "Student strictly blocked (403) from /teacher/exams/smart-draft",
        )

        r_td = client.post(
            f"{API}/teacher/exams/smart-draft",
            headers=auth_headers(coach_tok),
            json={"exam_level": "csp_j_final", "title": f"V4审计组卷-{tag}"},
        )
        td = r_td.json() if r_td.status_code in (200, 201) else {}
        td_slots = td.get("slots") or []
        check(
            r_td.status_code in (200, 201)
            and td.get("status") == "draft"
            and len(td_slots) == 4
            and all(bool(s.get("content_md")) for s in td_slots),
            f"Teacher smart-draft csp_j_final -> draft with 4 hydrated slots (ratings={[s.get('difficulty_rating') for s in td_slots]})",
        )

        # Verify student CANNOT start unpublished draft!
        r_draft_start = client.post(f"{API}/exams/{td['id']}/start", headers=auth_headers(fresh_tok))
        check(
            r_draft_start.status_code in (403, 404),
            f"Student strictly blocked from starting unpublished teacher draft ({r_draft_start.status_code})",
        )

        # 1-Click Replace Slot (slot_index=0) -> genuine non-duplicate swap!
        old_p0 = td_slots[0]["problem_id"]
        r_rep = client.post(
            f"{API}/teacher/exams/{td['id']}/replace-slot",
            headers=auth_headers(coach_tok),
            json={"slot_index": 0},
        )
        rep_d = r_rep.json() if r_rep.status_code == 200 else {}
        rep_slots = rep_d.get("slots") or []
        new_p0 = rep_slots[0]["problem_id"] if rep_slots else None
        rep_pids = [s["problem_id"] for s in rep_slots]
        check(
            r_rep.status_code == 200
            and new_p0 is not None
            and new_p0 != old_p0
            and len(rep_pids) == len(set(rep_pids)) == 4,
            f"Teacher 1-click replace-slot swapped slot 0 ({old_p0[:8]} -> {str(new_p0)[:8]}) with 0 duplicates",
        )

        # Patch draft title
        r_patch = client.patch(
            f"{API}/teacher/exams/{td['id']}",
            headers=auth_headers(coach_tok),
            json={"title": f"V4审定推卷-{tag}"},
        )
        check(r_patch.status_code == 200 and r_patch.json().get("title") == f"V4审定推卷-{tag}", "PATCH /teacher/exams/{id} updates title cleanly")

        # Publish targeting ONLY fresh_u (NOT stu2_u!)
        r_pub = client.post(
            f"{API}/teacher/exams/{td['id']}/publish",
            headers=auth_headers(coach_tok),
            json={"target_student_ids": [fresh_u["id"]]},
        )
        check(
            r_pub.status_code == 200
            and r_pub.json().get("status") == "published"
            and r_pub.json().get("source_type") == "teacher_assigned",
            f"Teacher publish exam targeting {fresh_uname} -> published / teacher_assigned",
        )

        # Verify exam IMMEDIATELY appears pinned in fresh_u's teacher_assigned, and NOT in stu2_u's!
        sc_fresh = client.get(f"{API}/exams/student-center", headers=auth_headers(fresh_tok)).json()
        sc_stu2 = client.get(f"{API}/exams/student-center", headers=auth_headers(stu2_tok)).json()
        fresh_assigned_ids = {e["id"] for e in (sc_fresh.get("teacher_assigned") or [])}
        stu2_assigned_ids = {e["id"] for e in (sc_stu2.get("teacher_assigned") or [])}
        check(
            td["id"] in fresh_assigned_ids,
            "Published exam immediately appears pinned in targeted student's teacher_assigned list",
        )
        check(
            td["id"] not in stu2_assigned_ids,
            "Targeted teacher exam does NOT leak to untargeted student2",
        )

        # Also test GESP 4 teacher draft
        r_td_g4 = client.post(
            f"{API}/teacher/exams/smart-draft",
            headers=auth_headers(coach_tok),
            json={"exam_level": "gesp_4", "title": f"GESP4审计草稿-{tag}"},
        )
        check(
            r_td_g4.status_code in (200, 201) and r_td_g4.json().get("duration_minutes") == 120 and r_td_g4.json().get("total_score") == 100,
            f"Teacher smart-draft gesp_4 -> 120m / 100pts ({r_td_g4.status_code})",
        )

    finally:
        # Clean up temporary test student
        try:
            adm_tok_c, _ = login(client, "admin", "Admin123!")
            for uid in temp_user_ids:
                client.patch(f"{API}/console/users/{uid}", headers=auth_headers(adm_tok_c), json={"is_active": False})
        except Exception:
            pass
        client.close()

    print("\n=== V4 LATENCY SUMMARY ===")
    for k, v in LATENCIES.items():
        print(f"  {k}: p50={v['p50_ms']}ms, p95={v['p95_ms']}ms, min={v['min_ms']}ms")
    print(f"\n=== V4 E2E AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
