from __future__ import annotations

import httpx
import pytest

from tests.conftest import login_as


@pytest.mark.asyncio
async def test_tracks_graph_lessons_and_adaptive_dashboard(client: httpx.AsyncClient) -> None:
    student_h = await login_as(client, "student", "Student123!")

    tracks = (await client.get("/api/v1/tracks", headers=student_h)).json()
    assert len(tracks) == 8
    oi_tracks = (await client.get("/api/v1/tracks?competition=oi", headers=student_h)).json()
    llm_tracks = (await client.get("/api/v1/tracks?competition=llm", headers=student_h)).json()
    assert len(oi_tracks) == 6
    assert len(llm_tracks) == 2

    graph = (await client.get("/api/v1/tracks/oi_csp_j/graph", headers=student_h)).json()
    assert graph["track"]["code"] == "oi_csp_j"
    assert len(graph["nodes"]) >= 5
    assert len(graph["edges"]) >= 4

    # Node detail & lesson completion
    first_node_id = graph["nodes"][0]["id"]
    node_detail = (await client.get(f"/api/v1/nodes/{first_node_id}", headers=student_h)).json()
    assert len(node_detail["lessons"]) >= 1
    lesson_id = node_detail["lessons"][0]["id"]

    lesson = (await client.get(f"/api/v1/lessons/{lesson_id}", headers=student_h)).json()
    assert lesson["content_md"]
    comp = await client.post(f"/api/v1/lessons/{lesson_id}/complete", headers=student_h)
    assert comp.status_code == 200
    assert comp.json()["ok"] is True

    # Diagnostic flow
    diag = (await client.get("/api/v1/diagnostic/oi_csp_j", headers=student_h)).json()
    assert len(diag["questions"]) >= 1
    q0 = diag["questions"][0]
    diag_submit = await client.post(
        "/api/v1/diagnostic/oi_csp_j/submit",
        headers=student_h,
        json={"answers": {q0["problem_id"]: {"1": "C", "2": ["A", "B", "D"], "3": "25", "4": "A"}}},
    )
    assert diag_submit.status_code == 200
    dres = diag_submit.json()
    assert dres["score"] == 100
    assert len(dres["radar"]) >= 1
    assert dres["recommended_start_node"] is not None

    # Adaptive Dashboard
    dash = (await client.get("/api/v1/adaptive/dashboard?track_code=oi_csp_j", headers=student_h)).json()
    assert dash["track"]["code"] == "oi_csp_j"
    assert len(dash["radar"]) >= 1
    assert len(dash["today_tasks"]) >= 1
    assert dash["active_exam_lock"]["locked"] is False


@pytest.mark.asyncio
async def test_mistake_book_resolve_and_variants(client: httpx.AsyncClient) -> None:
    student_h = await login_as(client, "student", "Student123!")

    mistakes = (await client.get("/api/v1/mistakes", headers=student_h)).json()
    assert mistakes["total"] >= 1
    m0 = mistakes["items"][0]
    assert m0["is_due"] is True

    variants = (await client.get(f"/api/v1/mistakes/{m0['id']}/variants", headers=student_h)).json()
    assert len(variants["variants"]) >= 1

    resolved = await client.post(
        f"/api/v1/mistakes/{m0['id']}/resolve",
        headers=student_h,
        json={"note": "记住 l < r 时 r = mid，l = mid + 1"},
    )
    assert resolved.status_code == 200
    rdata = resolved.json()
    assert rdata["status"] == "resolved"
    assert rdata["review_count"] == 1
    assert rdata["is_due"] is False
