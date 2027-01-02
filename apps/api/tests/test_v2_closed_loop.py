from __future__ import annotations

import io
import zipfile
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.entities import Problem

from app.core.config import get_settings
from app.services.judge_client import judge_client
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_v2_68_nodes_multi_track_sharing_and_closed_loop_home(client: httpx.AsyncClient) -> None:
    student_h = await login_as(client, "student", "Student123!")

    # Verify canonical 68-node backbone exposed across GESP & CSP-J views
    gesp_graph = (await client.get("/api/v1/tracks/oi_gesp/graph", headers=student_h)).json()
    cspj_graph = (await client.get("/api/v1/tracks/oi_csp_j/graph", headers=student_h)).json()
    assert len(gesp_graph["nodes"]) == 52  # Phases 0-3 (GESP 1-8)
    assert len(cspj_graph["nodes"]) == 36  # Phases 0-2 (CSP-J)

    # Filter GESP 1 specifically
    gesp1 = (await client.get("/api/v1/tracks/oi_gesp/graph?gesp_level=1", headers=student_h)).json()
    assert len(gesp1["nodes"]) == 6
    assert all(n["gesp_level"] == 1 for n in gesp1["nodes"])

    # Shared canonical mastery: p0_01_computer_env is mastered (>=80) in BOTH oi_gesp and oi_csp_j!
    g_node = next(n for n in gesp_graph["nodes"] if n["code"] == "p0_01_computer_env")
    j_node = next(n for n in cspj_graph["nodes"] if n["code"] == "p0_01_computer_env")
    assert g_node["id"] == j_node["id"]
    assert g_node["status"] == "mastered" and g_node["auto_skipped"] is True
    assert j_node["status"] == "mastered" and j_node["auto_skipped"] is True

    # Closed-Loop Home one-screen payload
    cl = (await client.get("/api/v1/adaptive/closed-loop?track_code=oi_csp_j", headers=student_h)).json()
    assert cl["stage"]["oi_rating"] >= 600
    assert len(cl["radar_5dim"]) == 5
    assert cl["primary_action"]["step"] in ("diagnose", "learn", "practice", "exam")
    assert cl["track_view"]["total_nodes"] == 36
    assert cl["active_bootcamp"] is not None


@pytest.mark.asyncio
async def test_v2_4piece_lesson_quick_check_and_pptx_generation(client: httpx.AsyncClient) -> None:
    student_h = await login_as(client, "student", "Student123!")
    coach_h = await login_as(client, "coach", "Coach123!")

    # Locate binary search node's 4-piece lesson
    graph = (await client.get("/api/v1/tracks/oi_csp_j/graph", headers=student_h)).json()
    bs_node = next(n for n in graph["nodes"] if n["code"] == "p2_04_binary_search")
    assert bs_node["lesson_id"]

    lesson = (await client.get(f"/api/v1/lessons/{bs_node['lesson_id']}", headers=student_h)).json()
    assert lesson["story_md"]
    assert lesson["knowledge_md"]
    assert lesson["slides_md"]
    assert len(lesson["examples"]) >= 1
    assert len(lesson["examples"][0]["solutions"]) >= 2
    # V4 try-before-solution: student sees solutions locked before first attempt, coach sees full analysis
    assert lesson["examples"][0]["solution_unlocked"] is False
    coach_lesson = (await client.get(f"/api/v1/lessons/{bs_node['lesson_id']}", headers=coach_h)).json()
    assert coach_lesson["examples"][0]["solution_unlocked"] is True
    assert coach_lesson["examples"][0]["solutions"][0]["six_part_analysis"]["pattern_mantra"]
    # Quick checks strip answers before sending to student
    for qc in lesson["quick_checks"]:
        assert "expected" not in qc
        assert "answer" not in qc

    # Submit quick-check
    qc_answers = {qc["id"]: "A" for qc in lesson["quick_checks"]}
    qc_res = await client.post(
        f"/api/v1/lessons/{bs_node['lesson_id']}/quick-check",
        headers=student_h,
        json={"answers": qc_answers},
    )
    assert qc_res.status_code == 200
    assert "passed" in qc_res.json()

    # Coach triggers slides_md -> .pptx generation via JSON body (matching apps/web/src/lib/api.ts)
    gen = await client.post(
        f"/api/v1/admin/lessons/{bs_node['lesson_id']}/pptx",
        headers=coach_h,
        json={"generate_from_slides": True},
    )
    assert gen.status_code == 200
    assert gen.json()["slide_count"] >= 1

    # Invalid non-ZIP pptx upload rejected cleanly with 422
    bad_pptx = await client.post(
        f"/api/v1/admin/lessons/{bs_node['lesson_id']}/pptx",
        headers=coach_h,
        files={"file": ("fake.pptx", b"not-a-pptx-zip", "application/octet-stream")},
    )
    assert bad_pptx.status_code == 422

    dl = await client.get(f"/api/v1/lessons/{bs_node['lesson_id']}/pptx", headers=student_h)
    assert dl.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
        assert "ppt/slides/slide1.xml" in zf.namelist()


@pytest.mark.asyncio
async def test_v2_4gate_recommender_multisolution_antileakage_and_copyright(
    client: httpx.AsyncClient,
) -> None:
    admin_h = await login_as(client, "admin", "Admin123!")
    student_h = await login_as(client, "student", "Student123!")

    # Fetch canonical nodes: p0_06_single_loop (mastered=80), p2_05_binary_answer (target), p5_01_balanced_bst (unlearned=0)
    gesp = (await client.get("/api/v1/tracks/oi_gesp/graph", headers=admin_h)).json()
    prov = (await client.get("/api/v1/tracks/oi_provincial/graph", headers=admin_h)).json()
    n_mastered = next(n for n in gesp["nodes"] if n["code"] == "p0_06_single_loop")
    n_target = next(n for n in gesp["nodes"] if n["code"] == "p2_05_binary_answer")
    n_unlearned = prov["nodes"][0]

    # Publish 4 controlled test problems on n_target:
    # 1) exam_reserved -> MUST NEVER be recommended
    # 2) copyright review_required -> MUST NEVER be recommended
    # 3) blocked_gate1 -> only 1 solution requiring unlearned Phase 5 node -> BLOCKED by Gate 1
    # 4) unlocked_multisolution -> Sol 1 requires Phase 5 (blocked), Sol 2 requires mastered p0_06 (UNLOCKED!)
    specs = [
        ("v2-exam-secret", "E901", "模考防泄题测试", ["exam_reserved"], "clean", [n_mastered["id"]], False),
        ("v2-acwing-review", "A902", "版权待审题测试", ["practice_pool"], "review_required", [n_mastered["id"]], False),
        ("v2-gate1-blocked", "G903", "前置超纲封锁题", ["practice_pool"], "clean", [n_unlearned["id"]], False),
        ("v2-gate1-multisol", "M904", "一题多解前置放行题", ["practice_pool"], "clean", [n_unlearned["id"]], True),
    ]
    for slug, pid, title, pools, cstatus, req1, add_sol2 in specs:
        sols = [
            {
                "approach_name": "高阶省选解法",
                "time_complexity": "O(N log N)",
                "space_complexity": "O(N)",
                "target_stage": "Phase 5",
                "required_node_ids": req1,
                "six_part_analysis": {"pattern_mantra": "高阶解法"},
                "std_code": "",
            }
        ]
        if add_sol2:
            sols.append(
                {
                    "approach_name": "普及二分替代解法",
                    "time_complexity": "O(N log V)",
                    "space_complexity": "O(N)",
                    "target_stage": "Phase 2",
                    "required_node_ids": [n_mastered["id"], n_target["id"]],
                    "six_part_analysis": {"pattern_mantra": "单调性二分"},
                    "std_code": "",
                }
            )
        r = await client.post(
            "/api/v1/authoring/publish",
            headers=admin_h,
            json={
                "slug": slug,
                "pid": pid,
                "title": title,
                "competition": "oi",
                "kind": "oi_code",
                "track_code": "oi_csp_j",
                "node_links": [{"node_id": n_target["id"], "is_primary": True, "role": "practice"}],
                "difficulty": 3,
                "difficulty_rating": 1100,
                "cognitive_level": "T2",
                "source_series": "Codeforces",
                "quality_tier": "S",
                "usage_pools": pools,
                "copyright_status": cstatus,
                "solutions": sols,
            },
        )
        assert r.status_code == 201, r.text

    # Supply a vetted judge fixture for every branch. All other gates are still exercised.
    async with get_session_factory()() as db:
        for fixture in (await db.scalars(select(Problem).where(Problem.slug.in_([t[0] for t in specs])))).all():
            fixture.audit_status = "verified"
            fixture.eval_spec = {"testcases": [{"input": "1", "output": "1"}]}
        await db.commit()
    rec = (
        await client.get(f"/api/v1/adaptive/next-problem?node_id={n_target['id']}", headers=student_h)
    ).json()
    assert rec["problem"] is not None
    assert rec["problem"]["slug"] == "v2-gate1-multisol"
    assert rec["recommendation"]["gate1_unlocked_via_solution"] == "普及二分替代解法"

    # Also confirm student /problems catalog hides BOTH exam_reserved and review_required
    # AND cannot bypass quarantine via ?copyright_status=review_required or direct slug fetch!
    cat = (await client.get(f"/api/v1/problems?node_id={n_target['id']}", headers=student_h)).json()
    cat_slugs = {item["slug"] for item in cat["items"]}
    assert "v2-exam-secret" not in cat_slugs
    assert "v2-acwing-review" not in cat_slugs
    assert "v2-gate1-multisol" in cat_slugs
    assert cat["total"] == len(cat["items"])

    bypass = (
        await client.get(
            f"/api/v1/problems?node_id={n_target['id']}&copyright_status=review_required",
            headers=student_h,
        )
    ).json()
    assert all(item["copyright_status"] == "clean" for item in bypass["items"])
    assert "v2-acwing-review" not in {item["slug"] for item in bypass["items"]}

    direct_quarantined = await client.get("/api/v1/problems/v2-acwing-review", headers=student_h)
    assert direct_quarantined.status_code == 404


@pytest.mark.asyncio
async def test_v2_reflection_jump_test_coach_unlock_and_approach_tutor(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    student_h = await login_as(client, "student", "Student123!")
    coach_h = await login_as(client, "coach", "Coach123!")

    # 1. Approach-aware Socratic Tutor detects STL lower_bound approach!
    bs = (await client.get("/api/v1/problems/oi-binary-search", headers=student_h)).json()
    tutor = await client.post(
        "/api/v1/ai/tutor",
        headers=student_h,
        json={
            "problem_id": bs["id"],
            "level": "L2",
            "message": "我用 lower_bound 写的，为什么数组越界？",
            "code": "auto it = lower_bound(a.begin(), a.end(), x);",
            "last_verdict": "WA",
        },
    )
    assert tutor.status_code == 200
    assert "lower_bound" in (tutor.json().get("detected_approach") or "")

    # 2. ACing a previously failed mistake (oi-binary-search) triggers needs_reflection + rating_delta
    async def fake_ac(**kwargs):
        return {
            "verdict": "AC",
            "score": 100,
            "max_score": 100,
            "time_ms": 5,
            "memory_kb": 3200,
            "compile_output": "",
            "subtasks": [],
            "cases": [],
        }

    monkeypatch.setattr(judge_client, "judge_submission", fake_ac)
    sub = (
        await client.post(
            f"/api/v1/problems/{bs['id']}/submit",
            headers=student_h,
            json={"language": "cpp17", "code": "int main(){return 0;}"},
        )
    ).json()
    assert sub["verdict"] == "AC"
    assert sub["needs_reflection"] is True
    assert sub["rating_delta"] == 0
    assert sub["learning"]["independent"] is False

    # Log 1-sec mistake reflection -> verify personal pitfalls checklist
    ref = await client.post(
        "/api/v1/mistakes/reflect",
        headers=student_h,
        json={"problem_id": bs["id"], "submission_id": sub["id"], "tag": "boundary_bug", "note": "忘记判 pos < n"},
    )
    assert ref.status_code == 201
    pitfalls = (await client.get("/api/v1/mistakes/pitfalls", headers=student_h)).json()
    assert pitfalls["total_reflections"] >= 1
    assert pitfalls["items"][0]["tag"] == "boundary_bug"

    # 3. Jump-Test & Coach 1-Click Manual Node Unlock
    graph = (await client.get("/api/v1/tracks/oi_csp_j/graph", headers=student_h)).json()
    target_node = next(n for n in graph["nodes"] if n["code"] == "p2_14_cspj_prelim_exam_craft")
    jt_start = (
        await client.post(
            f"/api/v1/adaptive/nodes/{target_node['id']}/jump-test",
            headers=student_h,
            json={"action": "start"},
        )
    ).json()
    assert len(jt_start["questions"]) >= 1
    answers = {
        q["id"]: ({"language": "cpp17", "code": "int main(){return 0;}"}
                  if q["kind"] == "oi_code" else {"1": "C", "2": ["A", "B", "D"], "3": "25", "4": "A"})
        for q in jt_start["questions"]
    }
    partial = await client.post(
        f"/api/v1/adaptive/nodes/{target_node['id']}/jump-test", headers=student_h,
        json={"action": "submit", "answers": dict(list(answers.items())[1:])},
    )
    assert partial.status_code == 400
    jt_sub = (
        await client.post(
            f"/api/v1/adaptive/nodes/{target_node['id']}/jump-test",
            headers=student_h,
            json={"action": "submit", "answers": answers},
        )
    ).json()
    assert jt_sub["passed"] is True
    assert jt_sub["mastery_score"] == target_node["mastery_score"]

    # Coach unlocks a locked node for student
    me = (await client.get("/api/v1/auth/me", headers=student_h)).json()
    locked_node = next(n for n in graph["nodes"] if not n["unlocked"])
    unlock = await client.post(
        f"/api/v1/coach/students/{me['id']}/unlock-node",
        headers=coach_h,
        json={"node_id": locked_node["id"], "reason": "线下已验收掌握"},
    )
    assert unlock.status_code == 200
    graph_after = (await client.get("/api/v1/tracks/oi_csp_j/graph", headers=student_h)).json()
    unlocked_now = next(n for n in graph_after["nodes"] if n["id"] == locked_node["id"])
    assert unlocked_now["unlocked"] is True
    assert unlocked_now["unlock_source"] == "coach_override"


@pytest.mark.asyncio
async def test_v2_authoring_studio_bulk_migrate_and_bootcamp_engine(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_h = await login_as(client, "admin", "Admin123!")
    coach_h = await login_as(client, "coach", "Coach123!")
    student_h = await login_as(client, "student", "Student123!")

    # Student blocked from Authoring Studio
    assert (await client.get("/api/v1/authoring/curation-queue", headers=student_h)).status_code == 403

    # 1. Multi-Source Authoring Studio end-to-end
    fetched = (
        await client.post(
            "/api/v1/authoring/fetch",
            headers=coach_h,
            json={"source": "original", "identifier": "T2026A", "raw_text": "输入 a b 输出 a+b"},
        )
    ).json()
    assert fetched["title"] == "T2026A"

    analyzed = (
        await client.post(
            "/api/v1/authoring/analyze",
            headers=coach_h,
            json={"title": "区间求和原创题", "raw_statement": "求数组前缀和", "source": "original"},
        )
    ).json()
    assert analyzed["translated_title"]
    assert len(analyzed["solutions"]) >= 1
    assert analyzed["gen_code"]

    # Mock hydro-judge /api/generate-testdata writing real files into staging dir
    async def fake_gen_testdata(**kwargs):
        tdir = Path(kwargs["target_dir"])
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "config.yaml").write_text("type: default\ntime: 1000ms\nmemory: 256m\n", encoding="utf-8")
        (tdir / "1.in").write_text("2 3\n", encoding="utf-8")
        (tdir / "1.out").write_text("5\n", encoding="utf-8")
        return {
            "ok": True,
            "status": "OK",
            "error": "",
            "compile_output": "",
            "target_dir": str(tdir),
            "config_yaml": "type: default\ntime: 1000ms\nmemory: 256m\n",
            "total_bytes": 100,
            "sample_results": [{"sample_id": 1, "verdict": "AC", "time_ms": 2, "memory_kb": 3000, "actual_preview": "5", "expected_preview": "5", "message": ""}],
            "cases": [{"case_id": 1, "in_bytes": 4, "out_bytes": 2, "time_ms": 2, "memory_kb": 3000, "in_preview": "2 3", "out_preview": "5", "status": "OK", "message": ""}],
        }

    monkeypatch.setattr(judge_client, "generate_testdata", fake_gen_testdata)
    gen_res = (
        await client.post(
            "/api/v1/authoring/generate-testdata",
            headers=coach_h,
            json={
                "slug": "coach-authored-demo",
                "std_code": "int main(){return 0;}",
                "language": "cpp17",
                "samples": [{"input": "2 3\n", "output": "5\n"}],
                "gen_code": "print(2, 3)",
                "case_count": 5,
            },
        )
    ).json()
    assert gen_res["ok"] is True

    pub = await client.post(
        "/api/v1/authoring/publish",
        headers=coach_h,
        json={
            "slug": "coach-authored-demo",
            "pid": "C2026",
            "title": "教练原创沙箱验真题",
            "track_code": "oi_csp_j",
            "node_links": [{"node_code": "p2_04_binary_search", "is_primary": True, "role": "example"}],
            "quality_tier": "S",
            "usage_pools": ["example", "practice_pool"],
            "staging_testdata_dir": gen_res["target_dir"],
            "config_yaml": gen_res["config_yaml"],
            "solutions": analyzed["solutions"],
        },
    )
    assert pub.status_code == 201, pub.text
    assert Path(pub.json()["testdata_path"]).exists()
    assert Path(pub.json()["testdata_path"]).parent == Path(get_settings().TESTDATA_ROOT)

    # Curation queue shows all 68 canonical OI nodes
    cq = (await client.get("/api/v1/authoring/curation-queue", headers=coach_h)).json()
    assert cq["summary"]["total_nodes"] == 68
    assert cq["summary"]["s_count"] >= 1

    # 2. Bulk Migration endpoint (AcWing copyright isolation + exam_reserved tagging)
    bulk = await client.post(
        "/api/v1/admin/migrate/bulk-import",
        headers=admin_h,
        json={
            "problems": [
                {
                    "slug": "mig-acwing-01",
                    "pid": "ACW1",
                    "title": "AcWing 历史导入题",
                    "primary_node_code": "p2_13_knapsack_dp",
                    "tags": ["AcWing", "DP"],
                    "quality_tier": "B",
                },
                {
                    "slug": "mig-mock-01",
                    "pid": "MK1",
                    "title": "预测模拟赛专属题",
                    "primary_node_code": "p2_04_binary_search",
                    "tags": ["CSP2026模拟"],
                    "quality_tier": "A",
                },
            ],
            "exams": [
                {"title": "2026 迁移预测赛", "track_code": "oi_csp_j", "duration_minutes": 180, "problem_slugs": ["mig-mock-01"]}
            ],
        },
    )
    assert bulk.status_code == 200
    assert bulk.json()["problems_upserted"] == 2
    assert bulk.json()["exams_upserted"] == 1

    acw_p = (await client.get("/api/v1/problems/mig-acwing-01", headers=admin_h)).json()
    assert acw_p["copyright_status"] == "review_required"
    mk_p = (await client.get("/api/v1/problems/mig-mock-01", headers=admin_h)).json()
    assert "exam_reserved" in mk_p["usage_pools"]

    # 3. AI Smart Bootcamp Engine (Coach create -> Student placement -> Schedule -> Tier override -> Nightly Report)
    camp = (
        await client.post(
            "/api/v1/bootcamps",
            headers=coach_h,
            json={
                "name": "2026 寒假省选 12 天营",
                "days": 12,
                "daily_hours": 6.0,
                "target_award": "provincial_team",  # Verifies alias -> provincial!
                "province_tier": "strong",
            },
        )
    )
    assert camp.status_code == 201
    camp_data = camp.json()
    assert camp_data["target_award"] == "provincial"
    camp_id = camp_data["id"]

    # Student placement start + submit
    pl_start = (await client.post(f"/api/v1/bootcamps/{camp_id}/placement/start", headers=student_h)).json()
    assert len(pl_start["questions"]) >= 1
    pl_sub = (
        await client.post(
            f"/api/v1/bootcamps/{camp_id}/placement/submit",
            headers=student_h,
            json={"answers": {}},
        )
    ).json()
    assert pl_sub["feasibility"] in ("reachable", "borderline", "foundation")
    assert pl_sub["tier"] in ("A", "B", "C")
    assert pl_sub["day1_plan"] is not None
    assert len(pl_sub["day1_plan"]["blocks"]) == 4

    sched = (await client.get(f"/api/v1/bootcamps/{camp_id}/schedule", headers=student_h)).json()
    assert len(sched["days"]) == 12
    assert sched["member"]["placement_completed"] is True
    for uq in sched["upsolve_queue"]:
        assert uq["id"] == uq["problem_id"] and uq["id"]

    # Coach overrides tier & generates Nightly Report
    me = (await client.get("/api/v1/auth/me", headers=student_h)).json()
    ov = await client.patch(
        f"/api/v1/bootcamps/{camp_id}/members/{me['id']}/tier",
        headers=coach_h,
        json={"tier": "A", "reason": "状态极佳升入冲奖班"},
    )
    assert ov.status_code == 200
    assert ov.json()["tier"] == "A"

    report = (await client.get(f"/api/v1/bootcamps/{camp_id}/nightly-report", headers=coach_h)).json()
    assert report["active_students"] >= 1
    assert "智竞学堂集训战报" in report["share_text_md"]
