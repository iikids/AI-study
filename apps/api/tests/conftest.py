from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import Base, close_engine, get_session_factory, reset_engine
from app.main import create_app
from app.seed import seed_database


@pytest_asyncio.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setenv("REDIS_URL", "memory://")
    monkeypatch.setenv("TESTDATA_ROOT", str(tmp_path / "testdata"))
    monkeypatch.setenv("UPLOAD_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-for-pytest-suite-only")
    get_settings.cache_clear()

    engine = reset_engine("sqlite+aiosqlite:///:memory:")
    await cache.connect(force_memory=True)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with get_session_factory()() as db:
        await seed_database(db)
        # Verify idempotency on double seed
        await seed_database(db)

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    await cache.close()
    await close_engine()
    get_settings.cache_clear()


async def login_as(client: httpx.AsyncClient, username: str, password: str) -> dict[str, str]:
    resp = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
