from __future__ import annotations

import io
import zipfile

import httpx
import pytest

from app.core.config import get_settings
from app.services.hydro_parser import parse_hydro_zip
from app.services.judge_client import judge_client
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_hydro_seed_zips_parse_and_import(client: httpx.AsyncClient) -> None:
    seeds_dir = get_settings().resolved_shared_specs_dir / "seeds"
    for name in [
        "hydro_cspj_objective.zip",
        "hydro_a_plus_b.zip",
        "hydro_binary_search.zip",
        "hydro_knapsack_01.zip",
        "hydro_shortest_path.zip",
    ]:
        zp = seeds_dir / name
        assert zp.exists(), f"Missing seed zip: {zp}"
        parsed = parse_hydro_zip(zp.read_bytes())
        assert len(parsed) == 1
        assert parsed[0].title
        assert parsed[0].testcase_count > 0

    # Test multi-problem Hydro ZIP import via Admin API + Zip Slip safety
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../escape.txt", "should be ignored")
        zf.writestr("prob_a/problem.yaml", "pid: P9001\nslug: hydro-import-obj\ntitle: 导入客观测试\n")
        zf.writestr("prob_a/problem_zh.md", "测试题：{{ select(1) }}\n- A. 1\n- B. 2\n")
        zf.writestr("prob_a/testdata/config.yaml", "type: objective\nanswers:\n  '1': ['B', 100]\n")
        zf.writestr("prob_b/problem.yaml", "pid: P9002\nslug: hydro-import-code\ntitle: 导入编程测试\n")
        zf.writestr("prob_b/problem_zh.md", "## 题目\n输出 42\n```input1\n\n```\n```output1\n42\n```\n")
        zf.writestr("prob_b/testdata/config.yaml", "type: default\ntime: 1000ms\nmemory: 128m\n")
        zf.writestr("prob_b/testdata/1.in", "\n")
        zf.writestr("prob_b/testdata/1.out", "42\n")

    admin_h = await login_as(client, "admin", "Admin123!")
    resp = await client.post(
        "/api/v1/admin/problems/import-hydro",
        headers=admin_h,
        files={"file": ("batch.zip", buf.getvalue(), "application/zip")},
        data={"track_code": "oi_csp_j"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["imported_count"] == 2
    kinds = {p["slug"]: p["kind"] for p in data["problems"]}
    assert kinds["hydro-import-obj"] == "oi_objective"
    assert kinds["hydro-import-code"] == "oi_code"

    # Invalid zip -> 422
    bad = await client.post(
        "/api/v1/admin/problems/import-hydro",
        headers=admin_h,
        files={"file": ("broken.zip", b"not-a-zip", "application/zip")},
    )
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_oi_objective_grading_and_mistake_attribution(client: httpx.AsyncClient) -> None:
    student_h = await login_as(client, "student", "Student123!")

    p_resp = await client.get("/api/v1/problems/oi-cspj-prelim-01", headers=student_h)
    assert p_resp.status_code == 200
    prob = p_resp.json()
    assert prob["kind"] == "oi_objective"
    schema = prob["objective_schema"]
    assert len(schema) == 4
    # Ensure answer keys are NEVER leaked to students
    for item in schema:
        assert "expected" not in item

    # Wrong/partial submission -> PA + recorded in mistake book
    wrong_sub = await client.post(
        f"/api/v1/problems/{prob['id']}/submit",
        headers=student_h,
        json={"answers": {"1": "A", "2": ["A"], "3": "25", "4": "B"}},
    )
    assert wrong_sub.status_code == 200
    ws = wrong_sub.json()
    assert ws["verdict"] == "PA"
    assert ws["score"] < 100
    assert ws["added_to_mistakes"] is True
    assert len(ws["details"]["wrong_items"]) == 3

    # Correct submission -> AC 100/100
    ok_sub = await client.post(
        f"/api/v1/problems/{prob['id']}/submit",
        headers=student_h,
        json={"answers": {"1": "C", "2": ["A", "B", "D"], "3": "25", "4": "A"}},
    )
    assert ok_sub.status_code == 200
    osub = ok_sub.json()
    assert osub["verdict"] == "AC"
    assert osub["score"] == 100
    assert osub["added_to_mistakes"] is False


@pytest.mark.asyncio
async def test_oi_code_run_and_submit_verdicts(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    student_h = await login_as(client, "student", "Student123!")
    prob = (await client.get("/api/v1/problems/oi-a-plus-b", headers=student_h)).json()

    async def fake_run_code(**kwargs):
        return {
            "status": "OK",
            "stdout": "3\n",
            "stderr": "",
            "compile_output": "",
            "time_ms": 6,
            "memory_kb": 3100,
            "exit_code": 0,
        }

    async def fake_judge(**kwargs):
        code = kwargs["code"]
        if "while(true)" in code:
            return {
                "verdict": "TLE",
                "score": 0,
                "max_score": 100,
                "time_ms": 1001,
                "memory_kb": 3200,
                "compile_output": "",
                "subtasks": [{"id": 1, "verdict": "TLE", "score": 0, "max_score": 100, "cases": ["1"]}],
                "cases": [{"id": "1", "subtask_id": 1, "verdict": "TLE", "time_ms": 1001, "memory_kb": 3200, "score": 0, "message": "Time Limit Exceeded"}],
            }
        if "SYNTAX_ERROR" in code:
            return {
                "verdict": "CE",
                "score": 0,
                "max_score": 100,
                "time_ms": 0,
                "memory_kb": 0,
                "compile_output": "error: expected ';' before '}' token",
                "subtasks": [],
                "cases": [],
            }
        return {
            "verdict": "AC",
            "score": 100,
            "max_score": 100,
            "time_ms": 9,
            "memory_kb": 3240,
            "compile_output": "",
            "subtasks": [{"id": 1, "verdict": "AC", "score": 100, "max_score": 100, "cases": ["1", "2"]}],
            "cases": [{"id": "1", "subtask_id": 1, "verdict": "AC", "time_ms": 4, "memory_kb": 3200, "score": 50, "message": ""}],
        }

    monkeypatch.setattr(judge_client, "run_code", fake_run_code)
    monkeypatch.setattr(judge_client, "judge_submission", fake_judge)

    dry = await client.post(
        f"/api/v1/problems/{prob['id']}/run",
        headers=student_h,
        json={"language": "cpp17", "code": "int main(){}", "stdin": "1 2\n"},
    )
    assert dry.status_code == 200
    assert dry.json()["stdout"] == "3\n"

    # TLE -> added to mistakes
    tle = await client.post(
        f"/api/v1/problems/{prob['id']}/submit",
        headers=student_h,
        json={"language": "cpp17", "code": "int main(){while(true){}}"},
    )
    assert tle.status_code == 200
    assert tle.json()["verdict"] == "TLE"
    assert tle.json()["added_to_mistakes"] is True

    # CE
    ce = await client.post(
        f"/api/v1/problems/{prob['id']}/submit",
        headers=student_h,
        json={"language": "cpp17", "code": "SYNTAX_ERROR"},
    )
    assert ce.status_code == 200
    assert ce.json()["verdict"] == "CE"
    assert "expected" in ce.json()["compile_output"]

    # AC
    ac = await client.post(
        f"/api/v1/problems/{prob['id']}/submit",
        headers=student_h,
        json={"language": "cpp17", "code": "#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b;}"},
    )
    assert ac.status_code == 200
    assert ac.json()["verdict"] == "AC"
    assert ac.json()["score"] == 100

    # Submission history retrieval
    sub_id = ac.json()["id"]
    detail = await client.get(f"/api/v1/submissions/{sub_id}", headers=student_h)
    assert detail.status_code == 200
    assert detail.json()["verdict"] == "AC"
