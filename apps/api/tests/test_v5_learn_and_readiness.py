from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models.entities import (
    KnowledgeNode,
    Lesson,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Track,
    User,
    UserMastery,
)
from app.seed_v5_learn import audit_and_remap_prerequisites, seed_v5_learn
from app.services import v5_mp4_exporter
from app.services.v5_mp4_exporter import enforce_video_cache_lru, render_vibe_beat_frame
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_v5_curriculum_68_benchmarks_and_alias(client: httpx.AsyncClient) -> None:
    student_headers = await login_as(client, "student", "Student123!")
    coach_headers = await login_as(client, "coach", "Coach123!")

    r_student = await client.get("/api/v1/student/curriculum-68", headers=student_headers)
    assert r_student.status_code == 200, r_student.text
    d_student = r_student.json()
    assert d_student["total_nodes"] == 68
    assert len(d_student["phases"]) == 6

    # Every phase carries stage_benchmark (with `label`) and every node carries exam_value_meta + V5 flags
    for ph in d_student["phases"]:
        sb = ph.get("stage_benchmark")
        assert isinstance(sb, dict), f"Missing stage_benchmark on phase {ph['phase']}"
        assert sb.get("label")
        assert sb.get("summary") or sb.get("pass_line_desc")
        for nd in ph["nodes"]:
            evm = nd.get("exam_value_meta")
            assert isinstance(evm, dict)
            assert evm.get("label")
            assert evm.get("frequency")
            assert "has_vibe_video" in nd
            assert "has_rich_slides" in nd

    # Unified alias endpoint
    r_alias = await client.get("/api/v1/curriculum/68-nodes", headers=student_headers)
    assert r_alias.status_code == 200
    assert r_alias.json()["total_nodes"] == 68

    # Teacher curriculum also exposes benchmarks + V5 metadata
    r_teacher = await client.get("/api/v1/teacher/curriculum-68", headers=coach_headers)
    assert r_teacher.status_code == 200
    assert r_teacher.json()["phases"][0]["stage_benchmark"] is not None


@pytest.mark.asyncio
async def test_v5_lesson_rich_fields_and_3type_quick_checks(client: httpx.AsyncClient) -> None:
    student_headers = await login_as(client, "student", "Student123!")

    # Populate V5 rich slides, vibe script, and 3-type quick checks on p0_01_computer_env
    async with get_session_factory()() as db:
        node = (
            await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_01_computer_env"))
        ).scalar_one()
        lesson = (
            await db.execute(select(Lesson).where(Lesson.node_id == node.id))
        ).scalars().first()
        assert lesson is not None
        lesson_id = lesson.id
        lesson.slides_json = {
            "node_code": "p0_01_computer_env",
            "steps": ["认识电脑", "首个程序", "标点规范", "通关小结"],
            "slides": [{"id": "s1", "title": "计算机小厨房", "bullets": ["CPU 管计算", "RAM 断电清"]}],
        }
        lesson.vibe_script_json = {
            "node_code": "p0_01_computer_env",
            "title": "计算机基础与编程环境",
            "steps": ["认识电脑", "首个程序", "标点规范", "通关小结"],
            "total_duration_ms": 9000,
            "scenes": [
                {
                    "id": "sc1",
                    "type": "title_intro",
                    "step_index": 0,
                    "chapter_title": "认识 C++",
                    "start_ms": 0,
                    "duration_ms": 9000,
                    "visual": {"title": "第1课：首个程序"},
                    "beats": [{"id": "b1", "subtitle": "欢迎来到 C++ 启蒙课", "duration_ms": 9000, "focus": {}}],
                }
            ],
        }
        lesson.vibe_audio_url = "/uploads/audio/vibe/p0_01_computer_env.mp3"
        lesson.vibe_duration_ms = 9000
        lesson.quick_checks = [
            {
                "id": "qc1",
                "type": "single_choice",
                "prompt": "断电后数据立即清空的是哪个部件？",
                "choices": ["A. 固态硬盘", "B. 内存 RAM", "C. U盘", "D. 光盘"],
                "expected": "B",
                "explanation": "RAM 是易失性内存，断电后内容清空。",
            },
            {
                "id": "qc2",
                "type": "code_bug_hunt",
                "prompt": "找出下面 C++ 代码中会导致编译错误的行号：",
                "code_snippet": "1: #include <iostream>\n2: using namespace std;\n3: int main() {\n4:     cout << 3 + 5\n5:     return 0;\n6: }",
                "bug_line": 4,
                "expected": 4,
                "explanation": "第 4 行末尾漏写了英文分号 ;",
            },
            {
                "id": "qc3",
                "type": "fill_blank",
                "prompt": "补全输出语句，使屏幕打印 a + b 的和：",
                "code_snippet": "cout << ___ << '\\n';",
                "accepted_answers": ["a + b", "b + a"],
                "expected": "a + b",
                "explanation": "不加引号直接写表达式 a + b 即可输出计算结果。",
            },
        ]
        await db.commit()

    # Student fetches lesson -> V5 fields present, secret answers strictly stripped!
    r = await client.get(f"/api/v1/lessons/{lesson_id}", headers=student_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["has_rich_slides"] is True
    assert body["has_vibe_video"] is True
    assert body["vibe_audio_url"] == "/uploads/audio/vibe/p0_01_computer_env.mp3"
    assert body["vibe_duration_ms"] == 9000
    assert isinstance(body["slides_json"], dict)
    assert isinstance(body["vibe_script_json"], dict)
    assert isinstance(body["exam_value_meta"], dict)

    qcs = body["quick_checks"]
    assert len(qcs) == 3
    for q in qcs:
        assert "expected" not in q
        assert "bug_line" not in q
        assert "accepted_answers" not in q
    assert qcs[1]["type"] == "code_bug_hunt" and "code_snippet" in qcs[1]
    assert qcs[2]["type"] == "fill_blank" and "___" in qcs[2]["code_snippet"]

    # Wrong submission -> fails with rich feedback
    r_wrong = await client.post(
        f"/api/v1/lessons/{lesson_id}/quick-check",
        headers=student_headers,
        json={"answers": {"qc1": "A", "qc2": 3, "qc3": "a - b"}},
    )
    assert r_wrong.status_code == 200
    w = r_wrong.json()
    assert w["passed"] is False
    assert w["correct_count"] == 0
    assert w["total_count"] == 3
    assert w["items"][1]["bug_line"] == 4
    assert w["items"][2]["accepted_answers"] == ["a + b", "b + a"]

    # Correct submission testing whitespace + full-width punctuation + "第4行" tolerance
    r_ok = await client.post(
        f"/api/v1/lessons/{lesson_id}/quick-check",
        headers=student_headers,
        json={"answers": {"qc1": "B. 内存 RAM", "qc2": "第4行", "qc3": "  a ＋  b； "}},
    )
    assert r_ok.status_code == 200, r_ok.text
    ok = r_ok.json()
    assert ok["passed"] is True
    assert ok["score"] == 100
    assert ok["correct_count"] == 3
    assert ok["total_count"] == 3
    assert ok["unlocked_practice"] is True


@pytest.mark.asyncio
async def test_v5_lesson_examples_sort_order_and_prebuilt_pptx(client: httpx.AsyncClient) -> None:
    student_headers = await login_as(client, "student", "Student123!")

    async with get_session_factory()() as db:
        node = (
            await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_03_seq_io"))
        ).scalar_one()
        lesson = (
            await db.execute(select(Lesson).where(Lesson.node_id == node.id))
        ).scalars().first()
        assert lesson is not None
        lesson_id = lesson.id

        # Fetch or create 2 example links with explicit V5 sort_order & drill_tier
        links = (
            await db.execute(
                select(ProblemKnowledgeNode).where(
                    ProblemKnowledgeNode.node_id == node.id,
                    ProblemKnowledgeNode.role == "example",
                )
            )
        ).scalars().all()
        if len(links) >= 2:
            links[0].drill_tier = "challenge"
            links[0].sort_order = 2
            links[1].drill_tier = "imitation"
            links[1].sort_order = 1
            first_expected_pid = links[1].problem_id
            second_expected_pid = links[0].problem_id
            await db.commit()
        else:
            first_expected_pid = None
            second_expected_pid = None

    r = await client.get(f"/api/v1/lessons/{lesson_id}", headers=student_headers)
    assert r.status_code == 200
    exs = r.json()["examples"]
    if first_expected_pid and second_expected_pid:
        assert exs[0]["id"] == first_expected_pid
        assert exs[0]["drill_tier"] == "imitation"
        assert exs[0]["drill_tier_label"] == "热身模仿"
        assert exs[0]["sort_order"] == 1
        assert exs[1]["id"] == second_expected_pid
        assert exs[1]["drill_tier"] == "challenge"
        assert exs[1]["drill_tier_label"] == "进阶挑战"
        assert exs[1]["sort_order"] == 2

    # Prebuilt V5 PptxGenJS deck at UPLOAD_ROOT/pptx/{node_code}.pptx takes priority
    pptx_dir = Path(get_settings().UPLOAD_ROOT) / "pptx"
    pptx_dir.mkdir(parents=True, exist_ok=True)
    stub_bytes = b"PK\x03\x04V5_NATIVE_PPTXGENJS_DECK"
    (pptx_dir / "p0_03_seq_io.pptx").write_bytes(stub_bytes)

    r_ppt = await client.get(f"/api/v1/lessons/{lesson_id}/pptx", headers=student_headers)
    assert r_ppt.status_code == 200
    assert r_ppt.content == stub_bytes
    assert "p0_03_seq_io.pptx" in r_ppt.headers.get("content-disposition", "")


@pytest.mark.asyncio
async def test_v5_exam_readiness_student_teacher_parent_and_live_delta(client: httpx.AsyncClient) -> None:
    student_headers = await login_as(client, "student", "Student123!")
    coach_headers = await login_as(client, "coach", "Coach123!")

    t0 = time.perf_counter()
    r0 = await client.get("/api/v1/student/exam-readiness", headers=student_headers)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert r0.status_code == 200, r0.text
    assert elapsed_ms < 500.0
    d0 = r0.json()
    # Strictly assert V5.2 contract #232 / apps/web/src/types/api.ts ExamReadinessResponse fields
    assert isinstance(d0["current_phase"], int)
    assert isinstance(d0["current_phase_title"], str) and d0["current_phase_title"]
    assert isinstance(d0["current_phase_benchmark"], dict)
    assert d0["current_phase_benchmark"]["label"]
    assert isinstance(d0["primary_targets"], list) and 1 <= len(d0["primary_targets"]) <= 2
    assert isinstance(d0["top_boost_nodes"], list) and len(d0["top_boost_nodes"]) >= 1
    assert d0.get("computed_at")

    for bn in d0["top_boost_nodes"]:
        for req_k in (
            "node_id",
            "node_code",
            "node_title",
            "phase",
            "current_mastery",
            "estimated_gain",
            "target_exam_code",
            "target_exam_name",
        ):
            assert req_k in bn, f"Missing {req_k} in top_boost_nodes"

    assert len(d0["exams"]) == 12
    exam_codes = [e["exam_code"] for e in d0["exams"]]
    assert exam_codes == [
        "gesp_1",
        "gesp_2",
        "gesp_3",
        "gesp_4",
        "gesp_5",
        "gesp_6",
        "gesp_7",
        "gesp_8",
        "csp_j_final",
        "csp_s_final",
        "noip",
        "provincial",
    ]
    for ex_item in d0["exams"]:
        for req_k in (
            "exam_code",
            "exam_name",
            "category",
            "full_score",
            "estimated_score",
            "score_low",
            "score_high",
            "pass_line",
            "skip_line",
            "first_prize_line",
            "strong_province_line",
            "status_label",
            "status_level",
            "calibrated_by_mock",
            "mock_score",
            "coverage_pct",
            "mastered_nodes",
            "total_nodes",
        ):
            assert req_k in ex_item, f"Missing {req_k} in ExamReadinessItem"
        assert ex_item["status_level"] in ("strong", "first_prize", "skip", "pass", "building")
        assert 0.0 <= ex_item["score_low"] <= ex_item["estimated_score"] <= ex_item["score_high"] <= ex_item["full_score"]

    g1_before = next(e for e in d0["exams"] if e["exam_code"] == "gesp_1")["estimated_score"]
    student_id = d0["student_id"]

    # Master all 6 GESP-1 nodes -> predicted gesp_1 score jumps into skip (>= 80)
    gesp1_codes = [
        "p0_01_computer_env",
        "p0_02_var_types",
        "p0_03_seq_io",
        "p0_04_operators",
        "p0_05_branching",
        "p0_06_single_loop",
    ]
    async with get_session_factory()() as db:
        student = (await db.execute(select(User).where(User.id == student_id))).scalar_one()
        nodes = (
            await db.execute(
                select(KnowledgeNode).where(
                    KnowledgeNode.tenant_id == student.tenant_id,
                    KnowledgeNode.code.in_(gesp1_codes),
                )
            )
        ).scalars().all()
        for nd in nodes:
            m = (
                await db.execute(
                    select(UserMastery).where(
                        UserMastery.user_id == student.id,
                        UserMastery.node_id == nd.id,
                    )
                )
            ).scalar_one_or_none()
            if m is None:
                db.add(
                    UserMastery(
                        tenant_id=student.tenant_id,
                        user_id=student.id,
                        node_id=nd.id,
                        mastery_score=92.0,
                        confidence=0.9,
                        attempts_count=4,
                        correct_count=4,
                    )
                )
            else:
                m.mastery_score = 92.0
                m.attempts_count = 4
        await db.commit()

    r1 = await client.get("/api/v1/student/exam-readiness", headers=student_headers)
    assert r1.status_code == 200
    g1_after = next(e for e in r1.json()["exams"] if e["exam_code"] == "gesp_1")
    assert g1_after["estimated_score"] > g1_before
    assert g1_after["estimated_score"] >= 85.0
    assert g1_after["status_level"] == "skip"
    assert g1_after["mastered_nodes"] == 6
    assert g1_after["coverage_pct"] == 100.0

    # Teacher readiness view works for coach and rejects student (403)
    r_tr = await client.get(f"/api/v1/teacher/students/{student_id}/exam-readiness", headers=coach_headers)
    assert r_tr.status_code == 200
    assert len(r_tr.json()["exams"]) == 12
    r_forbid = await client.get(f"/api/v1/teacher/students/{student_id}/exam-readiness", headers=student_headers)
    assert r_forbid.status_code == 403

    # Parent report (both /public/parent-report/{token} AND alias /parent/report/{token}) embeds exam_readiness
    r_link = await client.post(
        f"/api/v1/teacher/students/{student_id}/parent-report-link",
        headers=coach_headers,
        json={"expires_days": 7},
    )
    assert r_link.status_code == 201
    tok = r_link.json()["token"]
    for url in (f"/api/v1/public/parent-report/{tok}", f"/api/v1/parent/report/{tok}"):
        rp = await client.get(url)
        assert rp.status_code == 200, rp.text
        body = rp.json()
        assert "exam_readiness" in body
        assert len(body["exam_readiness"]["exams"]) == 12


@pytest.mark.asyncio
async def test_v5_mp4_exporter_pillow_frames_cache_lru_and_rbac(
    client: httpx.AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Real Pillow 1920x1080 frame rendering directly against AUTHENTIC V5.2 vibe_samples_2.json
    samples_path = get_settings().resolved_shared_specs_dir / "v5" / "samples" / "vibe_samples_2.json"
    assert samples_path.exists(), f"Missing real V5.2 sample file: {samples_path}"
    real_v5_lessons = json.loads(samples_path.read_text(encoding="utf-8"))["lessons"]
    frame_dir = tmp_path / "frames"

    for node_code in ("p0_01_computer_env", "p2_04_binary_search"):
        real_script = real_v5_lessons[node_code]
        for s_idx, sc in enumerate(real_script["scenes"]):
            rendered_bytes: list[bytes] = []
            # Render first and last beat of each scene to verify progressive V5.2 focus changes visually!
            beat_indices = [0] if len(sc["beats"]) <= 1 else [0, len(sc["beats"]) - 1]
            for b_idx in beat_indices:
                out_png = frame_dir / f"{node_code}_s{s_idx}_b{b_idx}.png"
                render_vibe_beat_frame(real_script, sc, sc["beats"][b_idx], out_png)
                assert out_png.exists() and out_png.stat().st_size > 10_000
                with Image.open(out_png) as im:
                    assert im.size == (1920, 1080)
                    assert im.mode == "RGB"
                rendered_bytes.append(out_png.read_bytes())
            if len(rendered_bytes) == 2:
                assert rendered_bytes[0] != rendered_bytes[1], (
                    f"First & last beat of {node_code}/{sc['id']} ({sc['type']}) produced identical PNG!"
                )

    # 2. Test 500MB LRU cache eviction logic deterministically with small byte budget
    lru_dir = tmp_path / "lru_videos"
    lru_dir.mkdir()
    f_old = lru_dir / "old.mp4"
    f_mid = lru_dir / "mid.mp4"
    f_new = lru_dir / "new.mp4"
    f_old.write_bytes(b"A" * 600)
    f_mid.write_bytes(b"B" * 600)
    f_new.write_bytes(b"C" * 600)
    os.utime(f_old, (1000, 1000))
    os.utime(f_mid, (2000, 2000))
    os.utime(f_new, (3000, 3000))
    removed = enforce_video_cache_lru(lru_dir, max_bytes=1200, exclude_path=f_new)
    assert removed == ["old.mp4"]
    assert not f_old.exists()
    assert f_mid.exists() and f_new.exists()

    # 3. Full API export job lifecycle + content-hash cache hit + teacher RBAC
    ffmpeg_calls = 0

    async def fake_ffmpeg_mux(concat_file: Path, audio_path: Path | None, output_path: Path, total_sec: float) -> None:
        nonlocal ffmpeg_calls
        ffmpeg_calls += 1
        assert concat_file.exists()
        output_path.write_bytes(b"\x00\x00\x00\x18ftypmp42FAKE_1080P_MP4_STREAM")

    monkeypatch.setattr(v5_mp4_exporter, "_run_ffmpeg_mux", fake_ffmpeg_mux)

    coach_headers = await login_as(client, "coach", "Coach123!")
    student_headers = await login_as(client, "student", "Student123!")

    # Student forbidden
    r_403 = await client.post(
        "/api/v1/teacher/courseware/p0_01_computer_env/export-mp4",
        headers=student_headers,
        json={"force_rebuild": False},
    )
    assert r_403.status_code == 403

    # First export -> async render -> completed -> download
    r_exp = await client.post(
        "/api/v1/teacher/courseware/p0_01_computer_env/export-mp4",
        headers=coach_headers,
        json={"force_rebuild": True, "include_narration": True},
    )
    assert r_exp.status_code == 200, r_exp.text
    job_id = r_exp.json()["job_id"]

    job_state: dict[str, Any] = {}
    for _ in range(40):
        r_poll = await client.get(
            f"/api/v1/teacher/courseware/export-jobs/{job_id}",
            headers=coach_headers,
        )
        assert r_poll.status_code == 200
        job_state = r_poll.json()
        if job_state["status"] in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)

    assert job_state["status"] == "completed", job_state
    assert job_state["progress"] == 100
    assert ffmpeg_calls == 1

    r_dl = await client.get(job_state["download_url"], headers=coach_headers)
    assert r_dl.status_code == 200
    assert "video/mp4" in r_dl.headers.get("content-type", "")
    assert b"ftypmp42" in r_dl.content

    # Second export without force_rebuild -> instant cache hit (0 additional ffmpeg calls!)
    r_hit = await client.post(
        "/api/v1/teacher/courseware/p0_01_computer_env/export-mp4",
        headers=coach_headers,
        json={"force_rebuild": False, "include_narration": True},
    )
    assert r_hit.status_code == 200
    hit_data = r_hit.json()
    assert hit_data["cached"] is True
    assert hit_data["status"] == "completed"
    assert ffmpeg_calls == 1


@pytest.mark.asyncio
async def test_v5_seed_idempotency_and_prereq_auto_remap(
    client: httpx.AsyncClient,
    tmp_path: Path,
) -> None:
    # Insert a deliberate syntax-leaking problem (`cin` + `for` loop linked to p0_01_computer_env)
    async with get_session_factory()() as db:
        p01 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_01_computer_env"))).scalar_one()
        track = (await db.execute(select(Track).where(Track.id == p01.track_id))).scalar_one()
        bad_prob = Problem(
            tenant_id=p01.tenant_id,
            track_id=track.id,
            node_id=p01.id,
            slug="v5-test-syntax-leak-loop",
            pid="V5LEAK1",
            title="故意超纲测试题（在第一课用了 cin 与 for）",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=720,
            samples=[{"input": "3\n1 2 3", "output": "6"}],
        )
        db.add(bad_prob)
        await db.flush()
        db.add(
            ProblemSolution(
                tenant_id=p01.tenant_id,
                problem_id=bad_prob.id,
                approach_name="循环累加",
                std_code=(
                    "#include <iostream>\nusing namespace std;\n"
                    "int main() {\n    int n, x, s = 0;\n    cin >> n;\n"
                    "    for (int i = 0; i < n; i++) { cin >> x; s += x; }\n"
                    "    cout << s << '\\n';\n    return 0;\n}\n"
                ),
                is_verified=True,
            )
        )
        db.add(
            ProblemKnowledgeNode(
                tenant_id=p01.tenant_id,
                problem_id=bad_prob.id,
                node_id=p01.id,
                is_primary=True,
                role="practice",
            )
        )
        await db.commit()

        # Run prerequisite audit & auto-remap
        remap_res = await audit_and_remap_prerequisites(db, tenant_id=p01.tenant_id)
        await db.commit()
        assert remap_res["remapped"] >= 1
        leak_entry = next(
            (d for d in remap_res["details"] if d["problem_slug"] == "v5-test-syntax-leak-loop"),
            None,
        )
        assert leak_entry is not None
        assert leak_entry["from_node"] == "p0_01_computer_env"
        assert leak_entry["to_node"] == "p0_06_single_loop"

        # Verify DB link is now cleanly on p0_06_single_loop (0 leaks left on p0_01!)
        p06 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_06_single_loop"))).scalar_one()
        refreshed = (
            await db.execute(select(Problem).where(Problem.slug == "v5-test-syntax-leak-loop"))
        ).scalar_one()
        assert refreshed.node_id == p06.id

        # Run seed_v5_learn twice with a minimal synthetic v5 dir to verify 100% idempotency
        v5_dir = tmp_path / "v5_seed_fixture"
        v5_dir.mkdir()
        (v5_dir / "slides_68_v5.json").write_text(
            json.dumps({"p0_01_computer_env": {"slides": [{"id": "s1", "title": "首页"}]}}, ensure_ascii=False),
            encoding="utf-8",
        )
        (v5_dir / "vibe_scripts_68_v5.json").write_text(
            json.dumps(
                {
                    "p0_01_computer_env": {
                        "node_code": "p0_01_computer_env",
                        "audio_url": "/uploads/audio/vibe/p0_01_computer_env.mp3",
                        "total_duration_ms": 6000,
                        "scenes": [{"id": "s1", "type": "title_intro", "duration_ms": 6000, "beats": []}],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (v5_dir / "quick_checks_68_v5.json").write_text(
            json.dumps(
                {
                    "p0_01_computer_env": [
                        {
                            "id": "qc1",
                            "type": "fill_blank",
                            "prompt": "补全返回值",
                            "code_snippet": "return ___;",
                            "accepted_answers": ["0"],
                            "explanation": "main 正常结束返回 0",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # Also test post-remap example-floor backfill on a Phase 0 node depleted to 0 examples
        p08 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_08_ascii_cast"))).scalar_one()
        existing_p08_ex = (
            await db.execute(
                select(ProblemKnowledgeNode).where(
                    ProblemKnowledgeNode.node_id == p08.id,
                    ProblemKnowledgeNode.role == "example",
                )
            )
        ).scalars().all()
        for lnk in existing_p08_ex:
            lnk.role = "practice"
        # Ensure at least 5 clean legal practice problems sit on p0_08_ascii_cast
        for i in range(5):
            bp = Problem(
                tenant_id=p08.tenant_id,
                track_id=track.id,
                node_id=p08.id,
                slug=f"v5-test-p08-backfill-{i}",
                pid=f"V5P08BF{i}",
                title=f"ASCII 练习回填测试 {i}",
                competition="oi",
                kind="oi_code",
                difficulty=1,
                quality_tier="A" if i > 0 else "S",
                difficulty_rating=720 + i * 10,
                copyright_status="clean",
                usage_pools=["practice_pool"],
            )
            db.add(bp)
            await db.flush()
            db.add(
                ProblemSolution(
                    tenant_id=p08.tenant_id,
                    problem_id=bp.id,
                    approach_name="ASCII 转换",
                    std_code="#include <iostream>\nusing namespace std;\nint main(){ char c='A'; cout << (int)c << '\\n'; return 0; }\n",
                    is_verified=True,
                )
            )
            db.add(
                ProblemKnowledgeNode(
                    tenant_id=p08.tenant_id,
                    problem_id=bp.id,
                    node_id=p08.id,
                    is_primary=True,
                    role="practice",
                )
            )
        await db.commit()

        res1 = await seed_v5_learn(db, v5_dir=v5_dir)
        res2 = await seed_v5_learn(db, v5_dir=v5_dir)
        assert res1["ok"] is True and res2["ok"] is True
        assert res1["slides_updated"] == 1
        assert res1["vibe_updated"] == 1
        assert res1["quick_checks_updated"] == 1
        assert res1["examples_backfilled"] >= 4
        assert res2["prereq_remapped"] == 0
        assert res2["examples_backfilled"] == 0

        p08_ex_after = (
            await db.execute(
                select(ProblemKnowledgeNode).where(
                    ProblemKnowledgeNode.node_id == p08.id,
                    ProblemKnowledgeNode.role == "example",
                )
            )
        ).scalars().all()
        assert len(p08_ex_after) == 4
        assert {x.drill_tier for x in p08_ex_after} == {"imitation", "core", "variation", "challenge"}
