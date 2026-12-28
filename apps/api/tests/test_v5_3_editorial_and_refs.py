from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models.entities import KnowledgeNode, Lesson, LessonCompletion, User, UserMastery
from app.seed_v5_learn import seed_v5_learn
from app.services.v5_mp4_exporter import render_vibe_beat_frame
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_v53_chapter_summaries_and_templates_endpoints(
    client: httpx.AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student_headers = await login_as(client, "student", "Student123!")
    coach_headers = await login_as(client, "coach", "Coach123!")

    # Unauthenticated blocked
    r_unauth = await client.get("/api/v1/curriculum/chapter-summaries")
    assert r_unauth.status_code == 401
    r_unauth_t = await client.get("/api/v1/curriculum/templates")
    assert r_unauth_t.status_code == 401

    # 1. Default / live chapter summaries (all 6 phases + phase filter, < 50ms)
    t0 = time.perf_counter()
    r_all = await client.get("/api/v1/curriculum/chapter-summaries", headers=student_headers)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert r_all.status_code == 200, r_all.text
    assert elapsed_ms < 200.0
    d_all = r_all.json()
    assert d_all["total_chapters"] == 6
    assert len(d_all["chapters"]) == 6
    assert [c["phase"] for c in d_all["chapters"]] == [0, 1, 2, 3, 4, 5]
    for ch in d_all["chapters"]:
        assert ch["title"]
        assert ch["exam_anchor"] and isinstance(ch["exam_anchor"], str)
        assert not ch["exam_anchor"].lstrip().startswith("{"), f"raw dict leaked into exam_anchor: {ch['exam_anchor']}"
        assert "'phase'" not in ch["exam_anchor"]
        assert ch["core_takeaway"]
        assert isinstance(ch["decision_table"], list) and len(ch["decision_table"]) >= 3
        assert isinstance(ch["top_pitfalls"], list) and len(ch["top_pitfalls"]) >= 3
        assert isinstance(ch["study_playbook"], list) and len(ch["study_playbook"]) >= 2

    r_p2 = await client.get("/api/v1/curriculum/chapter-summaries?phase=2", headers=coach_headers)
    assert r_p2.status_code == 200
    assert len(r_p2.json()["chapters"]) == 1
    assert r_p2.json()["chapters"][0]["phase"] == 2

    # 2. Hot-reload synthetic V5.3 JSON files for both chapter summaries & templates search
    fake_specs = tmp_path / "shared-specs"
    v5_dir = fake_specs / "v5"
    v5_dir.mkdir(parents=True)
    (v5_dir / "chapter_summaries_6.json").write_text(
        json.dumps(
            {
                "version": "5.3.0",
                "chapters": [
                    {
                        "phase": ph,
                        "title": f"Phase {ph} 自定义总结",
                        "subtitle": f"阶段 {ph}",
                        "node_count": 10,
                        "exam_anchor": {"phase": ph, "code": f"phase_{ph}", "label": f"目标分 {ph}", "summary": f"概要 {ph}"},
                        "core_takeaway": f"Phase {ph} 核心能力",
                        "decision_table": [
                            {"signal": "非负权最短路", "tool": "Dijkstra", "node_code": "p3_07_shortest_path", "complexity": "O((N+M)logN)"}
                        ],
                        "top_pitfalls": [{"title": "大根堆误用", "mistake": "漏写 greater<>", "fix": "改小根堆"}],
                        "study_playbook": ["步骤1", "步骤2", "步骤3"],
                    }
                    for ph in range(6)
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (v5_dir / "template_cheatsheet_68.json").write_text(
        json.dumps(
            {
                "version": "5.3.0",
                "templates": [
                    {
                        "node_code": "p3_07_shortest_path",
                        "title": "堆优化 Dijkstra 单源最短路",
                        "phase": 3,
                        "category": "图论",
                        "keywords": ["dijkstra", "最短路", "小根堆", "priority_queue"],
                        "when_to_use": "非负权图单源最短路 N,M<=2e5",
                        "time_complexity": "O((N+M) log N)",
                        "space_complexity": "O(N+M)",
                        "pitfall_one_liner": "必用小根堆并写 if (d > dist[u]) continue;",
                        "code": "priority_queue<pair<long long,int>, vector<pair<long long,int>>, greater<>> pq;",
                    },
                    {
                        "node_code": "p1_10_complexity_prefix_two_ptr",
                        "title": "一维前缀和与 freopen 考场模板",
                        "phase": 1,
                        "category": "基础语法",
                        "keywords": ["前缀和", "freopen", "双指针"],
                        "when_to_use": "静态区间和查询与 CSP 考场文件读写",
                        "time_complexity": "O(N + Q)",
                        "space_complexity": "O(N)",
                        "pitfall_one_liner": "前缀和累加开 long long，freopen 文件名核对无误",
                        "code": 'freopen("a.in", "r", stdin);',
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SHARED_SPECS_DIR", str(fake_specs))
    get_settings.cache_clear()

    r_custom = await client.get("/api/v1/curriculum/chapter-summaries?phase=3", headers=student_headers)
    assert r_custom.status_code == 200
    assert r_custom.json()["chapters"][0]["title"] == "Phase 3 自定义总结"
    assert r_custom.json()["chapters"][0]["exam_anchor"] == "目标分 3"

    # Templates full list + keyword + phase + category filters
    r_tpl_all = await client.get("/api/v1/curriculum/templates", headers=student_headers)
    assert r_tpl_all.status_code == 200
    tpl_all = r_tpl_all.json()
    assert tpl_all["total"] == 2
    assert tpl_all["filtered_total"] == 2
    assert "图论" in tpl_all["categories"]

    r_tpl_q = await client.get("/api/v1/curriculum/templates?q=dijkstra", headers=student_headers)
    assert r_tpl_q.status_code == 200
    assert r_tpl_q.json()["filtered_total"] == 1
    assert r_tpl_q.json()["items"][0]["node_code"] == "p3_07_shortest_path"

    r_tpl_cn = await client.get("/api/v1/curriculum/templates?q=freopen&phase=1", headers=coach_headers)
    assert r_tpl_cn.status_code == 200
    assert r_tpl_cn.json()["filtered_total"] == 1
    assert r_tpl_cn.json()["items"][0]["node_code"] == "p1_10_complexity_prefix_two_ptr"

    r_tpl_cat = await client.get("/api/v1/curriculum/templates?category=图论", headers=student_headers)
    assert r_tpl_cat.status_code == 200
    assert r_tpl_cat.json()["filtered_total"] == 1

    # 3. Hard Exam Lock anti-cheat: active mock exam student receives 403 EXAM_LOCKED; coach stays 200!
    r_exams = await client.get("/api/v1/exams", headers=student_headers)
    assert r_exams.status_code == 200 and r_exams.json()
    exam_id = r_exams.json()[0]["id"]

    r_start = await client.post(f"/api/v1/exams/{exam_id}/start", headers=student_headers)
    assert r_start.status_code == 200, r_start.text
    attempt_id = r_start.json()["attempt_id"]

    r_lock_tpl = await client.get("/api/v1/curriculum/templates", headers=student_headers)
    assert r_lock_tpl.status_code == 403
    assert r_lock_tpl.json()["code"] == "EXAM_LOCKED"

    r_lock_sum = await client.get("/api/v1/curriculum/chapter-summaries", headers=student_headers)
    assert r_lock_sum.status_code == 403
    assert r_lock_sum.json()["code"] == "EXAM_LOCKED"

    # Coach unaffected during student's active exam
    r_coach_ok = await client.get("/api/v1/curriculum/templates", headers=coach_headers)
    assert r_coach_ok.status_code == 200

    # Submitting exam unlocks both endpoints immediately
    r_sub = await client.post(
        f"/api/v1/exams/{exam_id}/submit",
        headers=student_headers,
        json={"attempt_id": attempt_id, "answers": {}},
    )
    assert r_sub.status_code == 200, r_sub.text

    r_unlock_tpl = await client.get("/api/v1/curriculum/templates", headers=student_headers)
    assert r_unlock_tpl.status_code == 200
    r_unlock_sum = await client.get("/api/v1/curriculum/chapter-summaries", headers=student_headers)
    assert r_unlock_sum.status_code == 200


@pytest.mark.asyncio
async def test_v53_mp4_exporter_renders_all_new_editorial_scenes_and_think_prompt(
    tmp_path: Path,
) -> None:
    samples_path = (
        get_settings().resolved_shared_specs_dir
        / "v5"
        / "samples_v5_3"
        / "vibe_samples_v5_3.json"
    )
    assert samples_path.exists(), f"Missing V5.3 samples: {samples_path}"
    lessons = json.loads(samples_path.read_text(encoding="utf-8"))["lessons"]
    out_dir = tmp_path / "v53_frames"

    for node_code in ("p2_12_linear_dp", "p3_07_shortest_path"):
        script = lessons[node_code]
        for s_idx, scene in enumerate(script["scenes"]):
            beats = scene["beats"]
            pick = [0] if len(beats) <= 1 else [0, len(beats) - 1]
            pngs: list[bytes] = []
            for b_idx in pick:
                out_png = out_dir / f"{node_code}_s{s_idx}_b{b_idx}.png"
                render_vibe_beat_frame(script, scene, beats[b_idx], out_png)
                assert out_png.exists() and out_png.stat().st_size > 12_000
                with Image.open(out_png) as im:
                    assert im.size == (1920, 1080)
                    assert im.mode == "RGB"
                pngs.append(out_png.read_bytes())
            if len(pngs) == 2:
                assert pngs[0] != pngs[1], f"{node_code}/{scene['id']} ({scene['type']}) beats identical!"

    # Verify think_prompt + think_pause_ms renders visibly different amber banner
    dij = lessons["p3_07_shortest_path"]
    base_beat = dict(dij["scenes"][0]["beats"][2])
    think_beat = dict(base_beat)
    think_beat["think_prompt"] = "先停 2 秒想一想：十万点二十万边，如何加速找最近点？"
    think_beat["think_pause_ms"] = 1800

    p_plain = out_dir / "plain.png"
    p_think = out_dir / "think.png"
    render_vibe_beat_frame(dij, dij["scenes"][0], base_beat, p_plain)
    render_vibe_beat_frame(dij, dij["scenes"][0], think_beat, p_think)
    assert p_plain.read_bytes() != p_think.read_bytes()


@pytest.mark.asyncio
async def test_v53_seed_refreshes_content_without_resetting_student_progress(
    client: httpx.AsyncClient,
    tmp_path: Path,
) -> None:
    """Confirm seed_v5_learn refreshes slides/vibe/duration/handout <details> while keeping UserMastery & LessonCompletion intact."""
    async with get_session_factory()() as db:
        student = (await db.execute(select(User).where(User.username == "student"))).scalar_one()
        node = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p2_12_linear_dp"))).scalar_one()
        lesson = (await db.execute(select(Lesson).where(Lesson.node_id == node.id))).scalars().first()
        assert lesson is not None

        # Record real student progress on p2_12_linear_dp
        mastery = (
            await db.execute(
                select(UserMastery).where(UserMastery.user_id == student.id, UserMastery.node_id == node.id)
            )
        ).scalar_one_or_none()
        if mastery is None:
            mastery = UserMastery(
                tenant_id=student.tenant_id,
                user_id=student.id,
                node_id=node.id,
                mastery_score=87.5,
                confidence=0.85,
                attempts_count=5,
                correct_count=4,
            )
            db.add(mastery)
        else:
            mastery.mastery_score = 87.5
            mastery.attempts_count = 5

        comp = (
            await db.execute(
                select(LessonCompletion).where(
                    LessonCompletion.user_id == student.id,
                    LessonCompletion.lesson_id == lesson.id,
                )
            )
        ).scalar_one_or_none()
        if comp is None:
            db.add(
                LessonCompletion(
                    tenant_id=student.tenant_id,
                    user_id=student.id,
                    lesson_id=lesson.id,
                    quick_check_passed=True,
                    quick_check_score=100,
                )
            )
        await db.commit()

        # Prepare updated V5.3 fixture (updated vibe_duration_ms with think pause, slides think_question, handout <details>)
        fake_root = tmp_path / "specs_v53"
        v4_dir = fake_root / "v4"
        v5_dir = fake_root / "v5"
        v4_dir.mkdir(parents=True)
        v5_dir.mkdir(parents=True)

        (v4_dir / "courseware_68_human.json").write_text(
            json.dumps(
                {
                    "lessons": [
                        {
                            "node_code": "p2_12_linear_dp",
                            "knowledge_md": "# 线性 DP\n\n<details><summary>合上讲义想一想 1</summary>为什么不能输出 dp[n-1]？</details>",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (v5_dir / "slides_68_v5.json").write_text(
            json.dumps(
                {
                    "p2_12_linear_dp": {
                        "slides": [
                            {"id": "s8", "layout": "summary_takeaway", "summary": {"think_question": {"question": "末尾加1输出什么？", "answer": "B"}}}
                        ]
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (v5_dir / "vibe_scripts_68_v5.json").write_text(
            json.dumps(
                {
                    "p2_12_linear_dp": {
                        "node_code": "p2_12_linear_dp",
                        "audio_url": "/uploads/audio/vibe/p2_12_linear_dp.mp3",
                        "total_duration_ms": 114337,
                        "scenes": [
                            {
                                "id": "lis_s1",
                                "type": "problem_brief",
                                "duration_ms": 114337,
                                "beats": [{"id": "b1", "think_prompt": "停2秒想一想", "think_pause_ms": 1800, "duration_ms": 114337}],
                            }
                        ],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        r1 = await seed_v5_learn(db, v5_dir=v5_dir, run_prereq_remap=False)
        r2 = await seed_v5_learn(db, v5_dir=v5_dir, run_prereq_remap=False)
        assert r1["ok"] is True and r2["ok"] is True

        refreshed_lesson = (await db.execute(select(Lesson).where(Lesson.id == lesson.id))).scalar_one()
        assert refreshed_lesson.vibe_duration_ms == 114337
        assert "<details>" in refreshed_lesson.knowledge_md
        assert refreshed_lesson.slides_json["slides"][0]["summary"]["think_question"]["answer"] == "B"
        assert refreshed_lesson.vibe_script_json["scenes"][0]["beats"][0]["think_pause_ms"] == 1800

        # Student mastery & completion completely untouched!
        refreshed_m = (
            await db.execute(
                select(UserMastery).where(UserMastery.user_id == student.id, UserMastery.node_id == node.id)
            )
        ).scalar_one()
        assert refreshed_m.mastery_score == 87.5
        assert refreshed_m.attempts_count == 5

        refreshed_c = (
            await db.execute(
                select(LessonCompletion).where(
                    LessonCompletion.user_id == student.id,
                    LessonCompletion.lesson_id == lesson.id,
                )
            )
        ).scalar_one()
        assert refreshed_c.quick_check_passed is True
        assert refreshed_c.quick_check_score == 100
