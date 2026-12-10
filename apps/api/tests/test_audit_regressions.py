from __future__ import annotations

import io
import zipfile

import httpx
import pytest
from starlette.testclient import TestClient

from app.main import create_app
from app.services.ai_gateway import _strip_full_ac_code_if_needed
from app.services.llm_evaluator import evaluate_rule_assertions
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_coach_role_isolation_between_coaches_and_admins(client: httpx.AsyncClient) -> None:
    admin_h = await login_as(client, "admin", "Admin123!")
    coach_h = await login_as(client, "coach", "Coach123!")

    # Create a second coach with no classes
    r = await client.post(
        "/api/v1/admin/users",
        headers=admin_h,
        json={
            "username": "coach_other",
            "password": "Coach123!",
            "display_name": "其他班级教练",
            "role": "coach",
        },
    )
    assert r.status_code == 201
    coach2_h = await login_as(client, "coach_other", "Coach123!")

    # Coach 1 has classes and assignments; Coach 2 has none
    classes = (await client.get("/api/v1/coach/classes", headers=coach_h)).json()
    cls_id = classes[0]["id"]
    assert (await client.get("/api/v1/coach/classes", headers=coach2_h)).json() == []
    assert (await client.get("/api/v1/coach/assignments", headers=coach2_h)).json() == []

    # Coach 2 blocked from creating assignments in Coach 1's class
    bad_assign = await client.post(
        "/api/v1/coach/assignments",
        headers=coach2_h,
        json={"class_id": cls_id, "title": "越权作业", "problem_ids": []},
    )
    assert bad_assign.status_code == 403

    # Coach 2 blocked from drilling into Coach 1's student or into admin user
    users = (await client.get("/api/v1/admin/users", headers=admin_h)).json()
    student_id = next(u["id"] for u in users if u["username"] == "student")
    admin_id = next(u["id"] for u in users if u["username"] == "admin")

    assert (await client.get(f"/api/v1/coach/students/{student_id}", headers=coach2_h)).status_code == 403
    assert (await client.get(f"/api/v1/coach/students/{admin_id}", headers=coach_h)).status_code == 403


@pytest.mark.asyncio
async def test_zip_bomb_guard_and_dashboard_task_type_and_llm_rules_alias(
    client: httpx.AsyncClient,
) -> None:
    admin_h = await login_as(client, "admin", "Admin123!")
    student_h = await login_as(client, "student", "Student123!")

    # 1. Zip bomb (>500 files) rejected cleanly with 422
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(505):
            zf.writestr(f"f{i}.txt", "x")
    resp = await client.post(
        "/api/v1/admin/problems/import-hydro",
        headers=admin_h,
        files={"file": ("bomb.zip", buf.getvalue(), "application/zip")},
    )
    assert resp.status_code == 422

    # 2. Dashboard emits task_type == "problem" (never "practice")
    dash = (await client.get("/api/v1/adaptive/dashboard?track_code=oi_csp_j", headers=student_h)).json()
    task_types = {t["task_type"] for t in dash["today_tasks"]}
    assert "practice" not in task_types
    assert task_types.issubset({"lesson", "problem", "review", "diagnostic"})

    # 3. CMS-created LLM problem using `rule_assertions` key works identically to `rules`
    graph = (await client.get("/api/v1/tracks/llm_agent_innov/graph", headers=admin_h)).json()
    node_id = graph["nodes"][0]["id"]
    created = await client.post(
        "/api/v1/admin/problems",
        headers=admin_h,
        json={
            "track_code": "llm_agent_innov",
            "node_id": node_id,
            "slug": "cms-rule-assertions-alias",
            "pid": "L999",
            "title": "CMS Rule Assertions 测试",
            "competition": "llm",
            "kind": "llm_prompt",
            "content_md": "测试 rule_assertions 兼容",
            "eval_spec": {
                "scenario": "JSON 结构化输出测试",
                "sample_inputs": [{"name": "样例", "input": "hello"}],
                "rule_assertions": [{"name": "合法 JSON", "type": "json_valid", "score": 40}],
                "rubric": [{"dimension": "结构清晰度", "max_score": 60, "criteria": "清晰"}],
            },
        },
    )
    assert created.status_code == 201
    prob_id = created.json()["id"]
    sub = await client.post(
        f"/api/v1/problems/{prob_id}/submit",
        headers=student_h,
        json={
            "system_prompt": "你是专业助理，请按步骤分析并仅输出合法 JSON 格式。",
            "user_prompt": "{{input}}",
        },
    )
    assert sub.status_code == 200
    assert sub.json()["details"]["rule_max_score"] == 40
    assert sub.json()["details"]["rule_score"] == 40


def test_socratic_anti_spoiler_blocks_cpp_and_python_on_all_levels() -> None:
    cpp_reply = "看这里：\n```cpp\n#include <iostream>\nint main(){ return 0; }\n```"
    py_reply = "参考：\n```python\nimport sys\ndef main():\n    x = sys.stdin.read()\n    print(x)\n```"
    for lvl in ("L1", "L2", "L3"):
        clean_cpp, stripped_cpp = _strip_full_ac_code_if_needed(cpp_reply, lvl)
        assert stripped_cpp is True
        assert "#include" not in clean_cpp

        clean_py, stripped_py = _strip_full_ac_code_if_needed(py_reply, lvl)
        assert stripped_py is True
        assert "sys.stdin" not in clean_py

    # Also verify rule assertions helper works directly
    res, earned, max_pts = evaluate_rule_assertions(
        [{"name": "JSON", "type": "json_valid", "score": 10}],
        system_prompt="json",
        user_prompt="hi",
        outputs=[{"output": '{"ok": true}', "is_adversarial": False}],
    )
    assert earned == 10 and max_pts == 10 and res[0]["passed"] is True


@pytest.mark.asyncio
async def test_websocket_submission_idor_blocked(client: httpx.AsyncClient) -> None:
    s1_login = (
        await client.post("/api/v1/auth/login", json={"username": "student", "password": "Student123!"})
    ).json()
    s2_login = (
        await client.post("/api/v1/auth/login", json={"username": "student2", "password": "Student123!"})
    ).json()
    s1_token = s1_login["access_token"]
    s2_token = s2_login["access_token"]
    s1_h = {"Authorization": f"Bearer {s1_token}"}

    prob = (await client.get("/api/v1/problems/oi-cspj-prelim-01", headers=s1_h)).json()
    sub = (
        await client.post(
            f"/api/v1/problems/{prob['id']}/submit",
            headers=s1_h,
            json={"answers": {"1": "C", "2": ["A", "B", "D"], "3": "25", "4": "A"}},
        )
    ).json()
    sub_id = sub["id"]

    # Sync Starlette TestClient against the same app/DB to test WebSocket handshake
    sync_client = TestClient(create_app())
    # Owner connects cleanly and receives snapshot
    with sync_client.websocket_connect(f"/ws/submissions/{sub_id}?token={s1_token}") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "result"
        assert msg["submission"]["id"] == sub_id

    # Another student MUST be rejected before subscribe (code 4403)
    with pytest.raises(Exception):
        with sync_client.websocket_connect(f"/ws/submissions/{sub_id}?token={s2_token}") as ws:
            ws.receive_json()
