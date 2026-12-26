from __future__ import annotations

import httpx
import pytest

from app.services.cpp_error_translator import translate_cpp_error
from app.services.judge_client import judge_client
from tests.conftest import login_as


def test_v4_cpp_error_translator_unit() -> None:
    assert translate_cpp_error(verdict="AC") is None
    assert translate_cpp_error(verdict="OK") is None

    e_semi = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:5:5: error: expected ';' before 'return'",
        code="int main() {\n    int a = 1\n    return 0;\n}",
    )
    assert e_semi is not None
    assert e_semi["category"] == "missing_semicolon"
    assert e_semi["line_no"] == 5
    assert "分号" in e_semi["headline"]

    e_zh = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:3:12: error: stray '\\357' in program",
        code="int main() {\n    int a = 1；\n    return 0;\n}",
    )
    assert e_zh is not None
    assert e_zh["category"] == "chinese_punctuation"
    assert "中文标点" in e_zh["headline"]

    e_arrow = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:4:10: error: no match for 'operator>>' (operand types are 'std::ostream' and 'int')",
    )
    assert e_arrow is not None
    assert e_arrow["category"] == "stream_direction"

    e_undec = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:4:5: error: 'cnt' was not declared in this scope",
    )
    assert e_undec is not None
    assert e_undec["category"] == "undeclared_identifier"
    assert "cnt" in e_undec["headline"]

    e_brace = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:8:1: error: expected '}' at end of input",
    )
    assert e_brace is not None
    assert e_brace["category"] == "brace_mismatch"

    e_oob = translate_cpp_error(verdict="RE", stderr="SIGSEGV Segmentation fault")
    assert e_oob is not None and e_oob["category"] == "segfault_oob"

    e_fpe = translate_cpp_error(verdict="RE", stderr="SIGFPE Floating point exception")
    assert e_fpe is not None and e_fpe["category"] == "div_by_zero"

    e_tle = translate_cpp_error(verdict="TLE")
    assert e_tle is not None and e_tle["category"] == "tle"

    e_wa = translate_cpp_error(verdict="WA")
    assert e_wa is not None and e_wa["category"] == "wa"

    # Real Linux UTF-8 GCC curly-quote diagnostics (‘’ “”) must match accurately!
    e_gcc_semi = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:4:5: error: expected \u2018,\u2019 or \u2018;\u2019 before \u2018std\u2019",
    )
    assert e_gcc_semi is not None and e_gcc_semi["category"] == "missing_semicolon"

    e_gcc_undec = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:6:9: error: \u2018ans\u2019 was not declared in this scope",
    )
    assert e_gcc_undec is not None and e_gcc_undec["category"] == "undeclared_identifier"
    assert "ans" in e_gcc_undec["headline"]

    e_gcc_stream = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:5:10: error: no match for \u2018operator<<\u2019 (operand types are \u2018std::istream\u2019 and \u2018int\u2019)",
    )
    assert e_gcc_stream is not None and e_gcc_stream["category"] == "stream_direction"

    e_gcc_zh = translate_cpp_error(
        verdict="CE",
        compile_output="main.cpp:3:12: error: stray \u2018\\357\u2019 in program",
        code="int main() {\n    int a = 1；\n}",
    )
    assert e_gcc_zh is not None and e_gcc_zh["category"] == "chinese_punctuation"


@pytest.mark.asyncio
async def test_v4_keyboard_progress_persistence(client: httpx.AsyncClient) -> None:
    student_h = await login_as(client, "student", "Student123!")

    init = (await client.get("/api/v1/student/keyboard-progress", headers=student_h)).json()
    assert init["total_stages"] == 4
    assert init["completed_count"] == 0
    assert init["all_passed"] is False

    # First attempt below 90% -> not passed
    r1 = await client.post(
        "/api/v1/student/keyboard-progress",
        headers=student_h,
        json={"stage_code": "stage_1_keywords", "wpm": 25, "accuracy": 84.5},
    )
    assert r1.status_code == 200
    assert r1.json()["passed"] is False
    assert r1.json()["completed_count"] == 0

    # Second attempt >= 90% -> passed!
    r2 = await client.post(
        "/api/v1/student/keyboard-progress",
        headers=student_h,
        json={"stage_code": "stage_1_keywords", "wpm": 38, "accuracy": 95.0},
    )
    assert r2.status_code == 200
    assert r2.json()["passed"] is True
    assert r2.json()["best_wpm"] == 38
    assert r2.json()["best_accuracy"] == 95.0
    assert r2.json()["completed_count"] == 1

    # Lower attempt keeps passed=True and best metrics
    r3 = await client.post(
        "/api/v1/student/keyboard-progress",
        headers=student_h,
        json={"stage_code": "stage_1_keywords", "wpm": 20, "accuracy": 70.0},
    )
    assert r3.status_code == 200
    assert r3.json()["passed"] is True
    assert r3.json()["best_wpm"] == 38
    assert r3.json()["best_accuracy"] == 95.0


@pytest.mark.asyncio
async def test_v4_learn_by_doing_try_before_solution_and_unlock(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    student_h = await login_as(client, "student", "Student123!")
    coach_h = await login_as(client, "coach", "Coach123!")

    # Locate binary search node lesson with verified examples
    curr = (await client.get("/api/v1/student/curriculum-68", headers=student_h)).json()
    all_nodes = [n for ph in curr["phases"] for n in ph["nodes"]]
    bs_node = next(n for n in all_nodes if n["code"] == "p2_04_binary_search")
    lid = bs_node["lesson_id"]

    # 1. Teacher ALWAYS sees unlocked solutions + std_code
    t_lesson = (await client.get(f"/api/v1/lessons/{lid}", headers=coach_h)).json()
    assert len(t_lesson["examples"]) >= 1
    assert t_lesson["examples"][0]["solution_unlocked"] is True
    assert t_lesson["examples"][0]["solutions"][0]["std_code"]
    assert "six_part_analysis" in t_lesson["examples"][0]["solutions"][0]

    # 2. Student BEFORE first submit: solution_unlocked == False, std_code & six_part_analysis omitted!
    s_lesson = (await client.get(f"/api/v1/lessons/{lid}", headers=student_h)).json()
    ex0 = s_lesson["examples"][0]
    ex_pid = ex0["id"]
    assert ex0["solution_unlocked"] is False
    assert ex0["attempts_count"] == 0
    for sol in ex0["solutions"]:
        assert "std_code" not in sol
        assert "six_part_analysis" not in sol

    # 3. Non-spoiler conceptual hint before first submit
    hint_r = await client.post(
        f"/api/v1/lessons/{lid}/examples/{ex_pid}/hint",
        headers=student_h,
        json={"code": ""},
    )
    assert hint_r.status_code == 200
    assert len(hint_r.json()["hint"]) >= 8
    assert "#include" not in hint_r.json()["hint"]

    # 4. Dry-run with CE missing semicolon -> returns plain-Chinese friendly_error
    async def _fake_run_ce(**kwargs):
        return {
            "status": "CE",
            "stdout": "",
            "stderr": "",
            "compile_output": "main.cpp:4:5: error: expected ';' before 'return'",
            "time_ms": 0,
            "memory_kb": 0,
        }

    monkeypatch.setattr(judge_client, "run_code", _fake_run_ce)
    run_r = await client.post(
        f"/api/v1/lessons/{lid}/examples/{ex_pid}/run",
        headers=student_h,
        json={"language": "cpp17", "code": "int main(){\nint a=1\nreturn 0;\n}", "stdin": ""},
    )
    assert run_r.status_code == 200
    assert run_r.json()["friendly_error"]["category"] == "missing_semicolon"

    # 5. First submit (CE) -> returns friendly_error + ai_error_hint AND unlocks full solutions!
    async def _fake_judge_ce(**kwargs):
        return {
            "verdict": "CE",
            "score": 0,
            "max_score": 100,
            "time_ms": 0,
            "memory_kb": 0,
            "compile_output": "main.cpp:4:5: error: expected ';' before 'return'",
            "cases": [],
            "subtasks": [],
        }

    monkeypatch.setattr(judge_client, "judge_submission", _fake_judge_ce)
    sub1 = await client.post(
        f"/api/v1/lessons/{lid}/examples/{ex_pid}/submit",
        headers=student_h,
        json={"language": "cpp17", "code": "int main(){\nint a=1\nreturn 0;\n}"},
    )
    assert sub1.status_code == 200, sub1.text
    b1 = sub1.json()
    assert b1["verdict"] == "CE"
    assert b1["friendly_error"]["category"] == "missing_semicolon"
    assert b1["ai_error_hint"]
    assert b1["solution_unlocked"] is True
    assert b1["attempts_count"] == 1
    assert b1["solutions"][0]["std_code"]
    assert "six_part_analysis" in b1["solutions"][0]

    # 6. Re-fetching lesson now shows unlocked = True & latest_attempt persisted!
    s_lesson_after = (await client.get(f"/api/v1/lessons/{lid}", headers=student_h)).json()
    ex0_after = next(e for e in s_lesson_after["examples"] if e["id"] == ex_pid)
    assert ex0_after["solution_unlocked"] is True
    assert ex0_after["attempts_count"] == 1
    assert ex0_after["latest_attempt"]["verdict"] == "CE"
    assert ex0_after["solutions"][0]["std_code"]

    # 7. Second submit (AC 100/100) -> passed=True, friendly_error=None
    async def _fake_judge_ac(**kwargs):
        return {
            "verdict": "AC",
            "score": 100,
            "max_score": 100,
            "time_ms": 3,
            "memory_kb": 2400,
            "compile_output": "",
            "cases": [{"case": 1, "verdict": "AC", "score": 100, "time_ms": 3}],
            "subtasks": [],
        }

    monkeypatch.setattr(judge_client, "judge_submission", _fake_judge_ac)
    sub2 = await client.post(
        f"/api/v1/lessons/{lid}/examples/{ex_pid}/submit",
        headers=student_h,
        json={"language": "cpp17", "code": "#include <iostream>\nint main(){return 0;}"},
    )
    assert sub2.status_code == 200
    assert sub2.json()["verdict"] == "AC"
    assert sub2.json()["passed"] is True
    assert sub2.json()["friendly_error"] is None
    assert sub2.json()["attempts_count"] == 2


@pytest.mark.asyncio
async def test_v4_student_smart_exam_center_and_zero_duplicates(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    student_h = await login_as(client, "student", "Student123!")
    student2_h = await login_as(client, "student2", "Student123!")

    # 1. Student Exam Center returns presets + clean separation (no static template dump)
    center = (await client.get("/api/v1/exams/student-center", headers=student_h)).json()
    assert center["recommended_level"] in {p["exam_level"] for p in center["presets"]}
    assert len(center["presets"]) == 14
    for ex in center["teacher_assigned"]:
        assert ex["source_type"] == "teacher_assigned"
    for ex in center["my_smart_exams"]:
        assert ex["source_type"] == "smart_personal"

    # 2. Generate personal CSP-J Final (210 min, 400 pts, 4 unique problems)
    gen_r = await client.post(
        "/api/v1/exams/smart-generate",
        headers=student_h,
        json={"exam_level": "csp_j_final"},
    )
    assert gen_r.status_code == 201, gen_r.text
    gen = gen_r.json()
    assert gen["source_type"] == "smart_personal"
    assert gen["exam_level"] == "csp_j_final"
    assert gen["duration_minutes"] == 210
    assert gen["total_score"] == 400
    bp_pids = [s["problem_id"] for s in gen["paper_blueprint"]]
    assert len(bp_pids) == 4
    assert len(set(bp_pids)) == 4  # ZERO duplicates!

    # 3. Cross-student access to student's smart_personal exam is blocked (403) AND hidden from /exams list
    bad_start = await client.post(f"/api/v1/exams/{gen['id']}/start", headers=student2_h)
    assert bad_start.status_code == 403
    s2_exams = (await client.get("/api/v1/exams", headers=student2_h)).json()
    assert not any(e["id"] == gen["id"] for e in s2_exams)

    # 4. Owner starts & submits exam cleanly with award-line evaluation!
    async def _fake_judge_ac(**kwargs):
        return {
            "verdict": "AC",
            "score": 100,
            "max_score": 100,
            "time_ms": 4,
            "memory_kb": 2500,
            "compile_output": "",
            "cases": [],
            "subtasks": [],
        }

    monkeypatch.setattr(judge_client, "judge_submission", _fake_judge_ac)
    st_r = await client.post(f"/api/v1/exams/{gen['id']}/start", headers=student_h)
    assert st_r.status_code == 200, st_r.text
    att_id = st_r.json()["attempt_id"]
    assert st_r.json()["max_score"] == 400

    sub_r = await client.post(
        f"/api/v1/exams/{gen['id']}/submit",
        headers=student_h,
        json={
            "attempt_id": att_id,
            "answers": {
                bp_pids[0]: {"language": "cpp17", "code": "int main(){return 0;}"},
                bp_pids[1]: {"language": "cpp17", "code": "int main(){return 0;}"},
                bp_pids[2]: {"language": "cpp17", "code": "int main(){return 0;}"},
            },
        },
    )
    assert sub_r.status_code == 200, sub_r.text
    rep = sub_r.json()
    assert rep["score"] == 300
    assert rep["max_score"] == 400
    assert rep["exam_level"] == "csp_j_final"
    assert rep["award_line"] == 260
    assert "一等" in rep["evaluation_badge"]

    # 5. Next smart-generate avoids the 3 problems just AC'd!
    gen2 = (
        await client.post(
            "/api/v1/exams/smart-generate",
            headers=student_h,
            json={"exam_level": "csp_j_final"},
        )
    ).json()
    bp2_pids = {s["problem_id"] for s in gen2["paper_blueprint"]}
    assert not (bp2_pids & set(bp_pids[:3]))


@pytest.mark.asyncio
async def test_v4_teacher_smart_draft_replace_slot_and_targeted_push(client: httpx.AsyncClient) -> None:
    coach_h = await login_as(client, "coach", "Coach123!")
    student_h = await login_as(client, "student", "Student123!")
    student2_h = await login_as(client, "student2", "Student123!")

    # Resolve student id
    s_me = (await client.get("/api/v1/auth/me", headers=student_h)).json()
    student_id = s_me["id"]

    # 1. Presets list
    presets = (await client.get("/api/v1/teacher/exams/presets", headers=coach_h)).json()
    assert len(presets) == 14

    # 2. Generate smart draft (GESP 4: 120m, 100pts -> 50 obj + 25 + 25 coding)
    draft_r = await client.post(
        "/api/v1/teacher/exams/smart-draft",
        headers=coach_h,
        json={"exam_level": "gesp_4", "title": "GESP 4级周末精测"},
    )
    assert draft_r.status_code == 201, draft_r.text
    draft = draft_r.json()
    eid = draft["id"]
    assert draft["status"] == "draft"
    assert draft["duration_minutes"] == 120
    assert draft["total_score"] == 100
    assert len(draft["slots"]) == 3
    assert draft["slots"][0]["kind"] == "oi_objective"
    assert draft["slots"][1]["kind"] == "oi_code"
    assert draft["slots"][2]["kind"] == "oi_code"
    assert draft["slots"][1]["problem_id"] != draft["slots"][2]["problem_id"]

    # Draft cannot be accessed by student OR listed in /exams before publish!
    pre_start = await client.post(f"/api/v1/exams/{eid}/start", headers=student_h)
    assert pre_start.status_code == 403
    pre_list = (await client.get("/api/v1/exams", headers=student_h)).json()
    assert not any(e["id"] == eid for e in pre_list)

    # 3. 1-Click Replace Slot on coding slot 1 -> genuine non-duplicate swap!
    old_pid = draft["slots"][1]["problem_id"]
    swap_r = await client.post(
        f"/api/v1/teacher/exams/{eid}/replace-slot",
        headers=coach_h,
        json={"slot_index": 1},
    )
    assert swap_r.status_code == 200, swap_r.text
    swapped = swap_r.json()
    new_pid = swapped["slots"][1]["problem_id"]
    assert new_pid != old_pid
    assert len({s["problem_id"] for s in swapped["slots"]}) == 3

    # 4. Tweak title & duration via PATCH
    upd = (
        await client.patch(
            f"/api/v1/teacher/exams/{eid}",
            headers=coach_h,
            json={"title": "GESP 4级周末精测（定稿）", "duration_minutes": 110},
        )
    ).json()
    assert upd["title"] == "GESP 4级周末精测（定稿）"
    assert upd["duration_minutes"] == 110

    # 5. Publish targeting ONLY `student` -> appears in student's teacher_assigned, NOT student2's!
    pub_r = await client.post(
        f"/api/v1/teacher/exams/{eid}/publish",
        headers=coach_h,
        json={"target_student_ids": [student_id]},
    )
    assert pub_r.status_code == 200, pub_r.text
    assert pub_r.json()["status"] == "published"

    c1 = (await client.get("/api/v1/exams/student-center", headers=student_h)).json()
    c2 = (await client.get("/api/v1/exams/student-center", headers=student2_h)).json()
    assert any(e["id"] == eid for e in c1["teacher_assigned"])
    assert not any(e["id"] == eid for e in c2["teacher_assigned"])
    s2_raw_list = (await client.get("/api/v1/exams", headers=student2_h)).json()
    assert not any(e["id"] == eid for e in s2_raw_list)

    # Teacher list shows the published exam cleanly
    t_list = (await client.get("/api/v1/teacher/exams", headers=coach_h)).json()
    assert any(e["id"] == eid and e["status"] == "published" for e in t_list)
