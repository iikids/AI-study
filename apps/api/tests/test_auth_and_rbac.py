from __future__ import annotations

import httpx
import pytest

from tests.conftest import login_as


@pytest.mark.asyncio
async def test_health_and_demo_logins(client: httpx.AsyncClient) -> None:
    health = await client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"

    for uname, pwd, expected_role in [
        ("admin", "Admin123!", "super_admin"),
        ("coach", "Coach123!", "coach"),
        ("student", "Student123!", "student"),
    ]:
        r = await client.post("/api/v1/auth/login", json={"username": uname, "password": pwd})
        assert r.status_code == 200
        data = r.json()
        assert data["access_token"]
        assert data["user"]["role"] == expected_role

    bad = await client.post("/api/v1/auth/login", json={"username": "student", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_register_and_profile_update(client: httpx.AsyncClient) -> None:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "new_coder",
            "password": "Password123!",
            "display_name": "测试新同学",
            "email": "new@demo.local",
        },
    )
    assert reg.status_code == 200
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["username"] == "new_coder"

    upd = await client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"display_name": "算法新星", "target_track_code": "llm_agent_innov"},
    )
    assert upd.status_code == 200
    assert upd.json()["display_name"] == "算法新星"
    assert upd.json()["target_track_code"] == "llm_agent_innov"


@pytest.mark.asyncio
async def test_rbac_strict_isolation(client: httpx.AsyncClient) -> None:
    # Unauthenticated
    assert (await client.get("/api/v1/tracks")).status_code == 401

    student_h = await login_as(client, "student", "Student123!")
    coach_h = await login_as(client, "coach", "Coach123!")
    admin_h = await login_as(client, "admin", "Admin123!")

    # Student blocked from coach & admin routes
    for path in [
        "/api/v1/coach/classes",
        "/api/v1/coach/assignments",
        "/api/v1/admin/ai-providers",
        "/api/v1/admin/users",
    ]:
        resp = await client.get(path, headers=student_h)
        assert resp.status_code == 403, f"Expected 403 for student on {path}, got {resp.status_code}"
        assert resp.json()["code"] == "FORBIDDEN"

    # Coach allowed on coach routes, blocked from admin routes
    assert (await client.get("/api/v1/coach/classes", headers=coach_h)).status_code == 200
    assert (await client.get("/api/v1/admin/ai-providers", headers=coach_h)).status_code == 403
    assert (await client.get("/api/v1/admin/users", headers=coach_h)).status_code == 403

    # Admin allowed on both
    assert (await client.get("/api/v1/coach/classes", headers=admin_h)).status_code == 200
    assert (await client.get("/api/v1/admin/ai-providers", headers=admin_h)).status_code == 200
    assert (await client.get("/api/v1/admin/users", headers=admin_h)).status_code == 200
