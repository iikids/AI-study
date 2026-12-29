from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.services.judge_client import judge_client
from app.services.v3_helpers import TZ_SHANGHAI, compute_season_expiry, format_expiry_shanghai
from tests.conftest import login_as


def test_season_expiry_rule_unit() -> None:
    dec_2026 = datetime(2026, 12, 26, 14, 0, 0, tzinfo=TZ_SHANGHAI)
    exp1 = compute_season_expiry(1, now=dec_2026)
    exp2 = compute_season_expiry(2, now=dec_2026)
    exp3 = compute_season_expiry(3, now=dec_2026)
    assert format_expiry_shanghai(exp1) == "2027-12-31T23:59:59+08:00"
    assert format_expiry_shanghai(exp2) == "2028-12-31T23:59:59+08:00"
    assert format_expiry_shanghai(exp3) == "2029-12-31T23:59:59+08:00"

    # Renewing active 2027 student by +1 year extends to 2028-12-31
    renewed = compute_season_expiry(1, now=dec_2026, base_expires_at=exp1)
    assert format_expiry_shanghai(renewed) == "2028-12-31T23:59:59+08:00"

    # Explicit custom year
    custom = compute_season_expiry(1, now=dec_2026, custom_end_year=2030)
    assert format_expiry_shanghai(custom) == "2030-12-31T23:59:59+08:00"


@pytest.mark.asyncio
async def test_v3_three_portal_auth_and_expired_student_block(client: httpx.AsyncClient) -> None:
    # 1. Verify role-specific default_portal & pure-OI default for student
    s_login = (
        await client.post("/api/v1/auth/login", json={"username": "student", "password": "Student123!"})
    ).json()
    assert s_login["user"]["default_portal"] == "/student"
    assert s_login["user"]["enabled_competitions"] == ["oi"]
    assert s_login["user"]["campus_name"] == "总校区"
    assert s_login["user"]["expires_at"].endswith("-12-31T23:59:59+08:00")
    assert s_login["user"]["days_until_expiry"] is not None

    c_login = (
        await client.post("/api/v1/auth/login", json={"username": "coach", "password": "Coach123!"})
    ).json()
    assert c_login["user"]["default_portal"] == "/teacher"

    a_login = (
        await client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin123!"})
    ).json()
    assert a_login["user"]["default_portal"] == "/console"

    admin_h = {"Authorization": f"Bearer {a_login['access_token']}"}
    student_h = {"Authorization": f"Bearer {s_login['access_token']}"}
    coach_h = {"Authorization": f"Bearer {c_login['access_token']}"}

    # 2. RBAC: student & coach cannot hit /console/*
    for bad_h in (student_h, coach_h):
        r = await client.get("/api/v1/console/overview", headers=bad_h)
        assert r.status_code == 403

    # 3. Create an expired student & verify 403 ACCOUNT_EXPIRED on login AND existing JWT
    past_iso = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    created = await client.post(
        "/api/v1/console/users",
        headers=admin_h,
        json={
            "username": "expired_stu_v3",
            "password": "Password123!",
            "display_name": "过期学员",
            "role": "student",
            "expires_at": past_iso,
        },
    )
    assert created.status_code == 201, created.text
    exp_uid = created.json()["id"]

    blocked = await client.post(
        "/api/v1/auth/login",
        json={"username": "expired_stu_v3", "password": "Password123!"},
    )
    assert blocked.status_code == 403
    body = blocked.json()
    assert body["detail"] == "ACCOUNT_EXPIRED"
    assert body["code"] == "ACCOUNT_EXPIRED"
    assert "message" in body and "expires_at" in body

    # Renew +1 season year -> now login succeeds!
    renew_r = await client.post(
        f"/api/v1/console/users/{exp_uid}/renew",
        headers=admin_h,
        json={"season_years": 1},
    )
    assert renew_r.status_code == 200
    assert renew_r.json()["expires_at"].endswith("-12-31T23:59:59+08:00")

    ok_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "expired_stu_v3", "password": "Password123!"},
    )
    assert ok_login.status_code == 200
    exp_stu_h = {"Authorization": f"Bearer {ok_login.json()['access_token']}"}

    # Expire again while token is active -> JWT dependency also rejects with 403 ACCOUNT_EXPIRED!
    await client.patch(
        f"/api/v1/console/users/{exp_uid}",
        headers=admin_h,
        json={"expires_at": past_iso},
    )
    jwt_blocked = await client.get("/api/v1/auth/me", headers=exp_stu_h)
    assert jwt_blocked.status_code == 403
    assert jwt_blocked.json()["detail"] == "ACCOUNT_EXPIRED"


@pytest.mark.asyncio
async def test_v3_student_home_curriculum_68_and_clean_problems(client: httpx.AsyncClient) -> None:
    student_h = await login_as(client, "student", "Student123!")
    admin_h = await login_as(client, "admin", "Admin123!")

    # Student Home
    home_r = await client.get("/api/v1/student/home", headers=student_h)
    assert home_r.status_code == 200, home_r.text
    home = home_r.json()
    assert home["student"]["enabled_competitions"] == ["oi"]
    assert home["today_progress"]["total_nodes"] == 68
    assert len(home["radar_5dim"]) == 5
    assert home["primary_cta"]["step"] in ("测", "学", "练", "考", "复刷")
    assert len(home["phase_summary"]) == 6
    assert sum(p["total_nodes"] for p in home["phase_summary"]) == 68
    assert home["first_node"] is not None
    assert "promotion_hint" in home["current_stage"]

    # Student 68-Node Full Syllabus Tree
    curr_r = await client.get("/api/v1/student/curriculum-68", headers=student_h)
    assert curr_r.status_code == 200, curr_r.text
    curr = curr_r.json()
    assert curr["total_nodes"] == 68
    assert len(curr["phases"]) == 6
    flat_nodes = [nd for ph in curr["phases"] for nd in ph["nodes"]]
    assert len(flat_nodes) == 68
    assert all(nd["lesson_id"] for nd in flat_nodes)

    # Next-problem includes transparent node_progress unlock bar
    nxt_r = await client.get("/api/v1/adaptive/next-problem", headers=student_h)
    assert nxt_r.status_code == 200
    nxt = nxt_r.json()
    assert nxt["node_progress"] is not None
    assert nxt["node_progress"]["unlock_threshold"] == 80
    assert "hint_text" in nxt["node_progress"]

    # Archiving hides legacy stub from student list & direct GET (404)
    probs = (await client.get("/api/v1/problems?competition=oi&page_size=20", headers=student_h)).json()
    assert probs["total"] > 0
    # S-tier problems sorted first!
    assert probs["items"][0]["quality_tier"] == "S"
    target_prob = probs["items"][-1]

    arch_r = await client.post(
        "/api/v1/admin/migrate/bulk-import",
        headers=admin_h,
        json={"archive_slugs": [target_prob["slug"]]},
    )
    assert arch_r.status_code == 200
    assert arch_r.json()["archived_count"] == 1

    direct_get = await client.get(f"/api/v1/problems/{target_prob['id']}", headers=student_h)
    assert direct_get.status_code == 404


@pytest.mark.asyncio
async def test_v3_mixed_objective_and_cpp_coding_diagnostic(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    student_h = await login_as(client, "student", "Student123!")

    # Mock hydro-judge for deterministic offline unit test
    async def _fake_run_code(**kwargs):
        return {"status": "OK", "stdout": "3\n", "stderr": "", "compile_output": "", "time_ms": 4, "memory_kb": 2048}

    async def _fake_judge(**kwargs):
        return {
            "verdict": "AC",
            "score": 100,
            "max_score": 100,
            "time_ms": 5,
            "memory_kb": 3100,
            "compile_output": "",
            "cases": [{"case": 1, "verdict": "AC", "score": 100, "time_ms": 5}],
            "subtasks": [],
        }

    monkeypatch.setattr(judge_client, "run_code", _fake_run_code)
    monkeypatch.setattr(judge_client, "judge_submission", _fake_judge)

    # 1. Presets (6 realistic durations: 45, 90, 120, 150, 180, 30 min)
    presets_r = await client.get("/api/v1/diagnostic/presets", headers=student_h)
    assert presets_r.status_code == 200, presets_r.text
    presets_data = presets_r.json()
    durations = {p["code"]: p["duration_minutes"] for p in presets_data["presets"]}
    assert durations == {
        "beginner_45": 45,
        "csp_j_90": 90,
        "csp_s_120": 120,
        "noip_150": 150,
        "provincial_180": 180,
        "unit_30": 30,
    }
    assert presets_data["zero_basis_entry"] is not None

    # 2. Start mixed session
    start_r = await client.post(
        "/api/v1/diagnostic/sessions/start",
        headers=student_h,
        json={"preset": "beginner_45"},
    )
    assert start_r.status_code == 201, start_r.text
    sess = start_r.json()
    sid = sess["id"]
    assert sess["duration_minutes"] == 45
    assert len(sess["objective_items"]) >= 1
    assert len(sess["coding_problems"]) >= 1
    for item in sess["objective_items"]:
        assert "_answer" not in item

    # 3. Dry-run & real Hydro submit on a coding problem inside session
    coding_pid = sess["coding_problems"][0]["id"]
    run_r = await client.post(
        f"/api/v1/diagnostic/sessions/{sid}/run-code",
        headers=student_h,
        json={"problem_id": coding_pid, "language": "cpp17", "code": "int main(){}", "stdin": "1 2"},
    )
    assert run_r.status_code == 200
    assert run_r.json()["status"] == "OK"

    sub_r = await client.post(
        f"/api/v1/diagnostic/sessions/{sid}/submit-code",
        headers=student_h,
        json={"problem_id": coding_pid, "language": "cpp17", "code": "#include <iostream>\nint main(){return 0;}"},
    )
    assert sub_r.status_code == 200, sub_r.text
    sub_body = sub_r.json()
    assert sub_body["submission"]["verdict"] == "AC"
    assert sub_body["coding_score"] > 0

    # 4. Finish mixed session -> combined objective + coding score updates mastery & 5-dim radar
    obj_answers = {it["item_id"]: "A" for it in sess["objective_items"]}
    fin_r = await client.post(
        f"/api/v1/diagnostic/sessions/{sid}/finish",
        headers=student_h,
        json={"objective_answers": obj_answers},
    )
    assert fin_r.status_code == 200, fin_r.text
    rep = fin_r.json()
    assert rep["status"] == "submitted"
    assert rep["coding_score"] > 0
    assert rep["total_score"] == rep["objective_score"] + rep["coding_score"]
    assert len(rep["radar_5dim"]) == 5
    assert len(rep["coding_results"]) == len(sess["coding_problems"])
    assert len(rep["objective_results"]) == len(sess["objective_items"])


@pytest.mark.asyncio
async def test_v3_teacher_portal_pool_ppt_studio_and_parent_report(client: httpx.AsyncClient) -> None:
    coach_h = await login_as(client, "coach", "Coach123!")

    # 1. Student Pool Picker + Class Create + Batch Add
    pool_r = await client.get("/api/v1/teacher/student-pool?q=张", headers=coach_h)
    assert pool_r.status_code == 200
    pool = pool_r.json()
    assert pool["total"] >= 1
    stu_id = pool["items"][0]["id"]

    cls_r = await client.post(
        "/api/v1/coach/classes",
        headers=coach_h,
        json={"name": "V3 测试新班", "track_code": "oi_csp_j"},
    )
    assert cls_r.status_code == 201
    cid = cls_r.json()["id"]

    add_r = await client.post(
        f"/api/v1/coach/classes/{cid}/students/batch",
        headers=coach_h,
        json={"student_ids": [stu_id]},
    )
    assert add_r.status_code == 200
    assert add_r.json()["added_count"] == 1
    assert add_r.json()["total_students"] == 1

    # Bootcamp batch enroll
    camps = (await client.get("/api/v1/bootcamps", headers=coach_h)).json()
    assert len(camps) >= 1
    be_r = await client.post(
        f"/api/v1/bootcamps/{camps[0]['id']}/enroll-batch",
        headers=coach_h,
        json={"student_ids": [stu_id]},
    )
    assert be_r.status_code == 200
    assert be_r.json()["ok"] is True

    # 2. Teacher 68-Node Courseware & AI Generate PPT + Commercial Visual .pptx
    tcurr = (await client.get("/api/v1/teacher/curriculum-68", headers=coach_h)).json()
    assert tcurr["total_nodes"] == 68
    first_node = tcurr["phases"][0]["nodes"][0]
    lid = first_node["lesson_id"]

    ai_ppt_r = await client.post(
        f"/api/v1/teacher/lessons/{lid}/ai-generate-ppt",
        headers=coach_h,
        json={"focus_notes": "重点强调变量溢出边界", "target_slides": 12, "rebuild_pptx": True},
    )
    assert ai_ppt_r.status_code == 200, ai_ppt_r.text
    ai_ppt = ai_ppt_r.json()
    assert ai_ppt["slides_count"] >= 10
    assert "slides_md" in ai_ppt and "knowledge_md" in ai_ppt

    # Download generated .pptx and verify it is a valid multi-slide Office OpenXML package
    dl_r = await client.get(f"/api/v1/lessons/{lid}/pptx", headers=coach_h)
    assert dl_r.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(dl_r.content))
    with zipfile.ZipFile(io.BytesIO(dl_r.content), "r") as zf:
        slide_xmls = [n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
        assert len(slide_xmls) >= 10

    # Batch build subset
    batch_r = await client.post(
        "/api/v1/admin/lessons/batch-build-pptx",
        headers=coach_h,
        json={"node_codes": [first_node["code"]]},
    )
    assert batch_r.status_code == 200
    assert batch_r.json()["built_count"] == 1

    # 3. Parent Read-Only Report Link (zero-auth access + revoke -> 410)
    link_r = await client.post(
        f"/api/v1/teacher/students/{stu_id}/parent-report-link",
        headers=coach_h,
        json={"expires_days": 30},
    )
    assert link_r.status_code == 201
    link_data = link_r.json()
    tok = link_data["token"]
    link_id = link_data["id"]

    pub_r = await client.get(f"/api/v1/public/parent-report/{tok}")
    assert pub_r.status_code == 200, pub_r.text
    pub = pub_r.json()
    assert pub["student"]["display_name"]
    assert "email" not in pub["student"]
    assert "username" not in pub["student"]
    assert pub["curriculum_progress"]["total_nodes"] == 68
    assert len(pub["radar_5dim"]) == 5

    rev_r = await client.delete(f"/api/v1/teacher/parent-report-links/{link_id}", headers=coach_h)
    assert rev_r.status_code == 200
    pub_after = await client.get(f"/api/v1/public/parent-report/{tok}")
    assert pub_after.status_code == 410


@pytest.mark.asyncio
async def test_v3_console_accounts_batch_campuses_copyright_and_audit(client: httpx.AsyncClient) -> None:
    admin_h = await login_as(client, "admin", "Admin123!")

    # 1. Multi-Campus CRUD
    camp_r = await client.post(
        "/api/v1/console/campuses",
        headers=admin_h,
        json={"name": "海淀分校", "code": "haidian", "address": "中关村大街 1 号"},
    )
    assert camp_r.status_code == 201
    new_campus_id = camp_r.json()["id"]

    campuses = (await client.get("/api/v1/console/campuses", headers=admin_h)).json()
    assert any(c["code"] == "main" for c in campuses)
    assert any(c["code"] == "haidian" for c in campuses)

    # 2. Batch CSV Student Import with 2-year season expiry
    csv_body = "username,display_name,password\nv3_stu_a,陈小一,\nv3_stu_b,周小二,Custom123!\n"
    imp_r = await client.post(
        "/api/v1/console/users/batch-import",
        headers=admin_h,
        json={
            "csv_text": csv_body,
            "campus_id": new_campus_id,
            "enabled_competitions": ["oi", "llm"],
            "assigned_track_code": "oi_cpp_0",
            "season_years": 2,
        },
    )
    assert imp_r.status_code == 201, imp_r.text
    imp = imp_r.json()
    assert imp["created_count"] == 2
    assert len(imp["created"][0]["initial_password"]) >= 8
    assert imp["created"][0]["expires_at"].endswith("-12-31T23:59:59+08:00")

    # Verify imported dual-subject student sees ["oi", "llm"] on login
    dual_login = (
        await client.post(
            "/api/v1/auth/login",
            json={"username": "v3_stu_b", "password": "Custom123!"},
        )
    ).json()
    assert dual_login["user"]["enabled_competitions"] == ["oi", "llm"]
    assert dual_login["user"]["campus_name"] == "海淀分校"

    # 3. Copyright Review Queue & Resolve
    probs = (await client.get("/api/v1/problems?page_size=5", headers=admin_h)).json()["items"]
    pid = probs[0]["id"]
    await client.patch(
        f"/api/v1/admin/problems/{pid}",
        headers=admin_h,
        json={"copyright_status": "review_required"},
    )
    cq = (await client.get("/api/v1/console/copyright-queue", headers=admin_h)).json()
    assert cq["total"] >= 1

    res_r = await client.post(
        f"/api/v1/console/copyright-queue/{pid}/resolve",
        headers=admin_h,
        json={"action": "approve_clean", "note": "已替换为原创题面"},
    )
    assert res_r.status_code == 200
    assert res_r.json()["copyright_status"] == "clean"
    assert res_r.json()["is_archived"] is False

    # 4. Overview & Audit Logs
    ov = (await client.get("/api/v1/console/overview", headers=admin_h)).json()
    assert ov["counts"]["campuses"] >= 2
    assert ov["system_health"]["db"] == "ok"
    assert len(ov["recent_audit_logs"]) >= 3

    logs = (await client.get("/api/v1/console/audit-logs", headers=admin_h)).json()
    actions = {item["action"] for item in logs["items"]}
    assert {"campus.create", "user.batch_import", "copyright.resolve"}.issubset(actions)
