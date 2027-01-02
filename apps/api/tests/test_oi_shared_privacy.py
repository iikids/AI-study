"""Use only synthetic contacts. The tutor provider is replaced locally."""

from types import SimpleNamespace

from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.entities import AISession, Lesson, KnowledgeNode, User
from app.routers.class_questions import message
from app.services import ai_gateway


def test_attachments_remove_comments_without_damaging_literals():
    code = 'const char* s = "https://site.example/a"; // 秘密\nint a = 1; /* 隐藏\n姓名 */ a++;'
    clipped = ai_gateway._without_cpp_comments(code)
    assert '"https://site.example/a"' in clipped
    assert "秘密" not in clipped and "姓名" not in clipped and "隐藏" not in clipped
    assert "a++" in clipped and clipped.count("\n") == code.count("\n")


def test_mask_does_not_remove_ordinary_oi_numbers_and_questions():
    text = "学校有三栋楼，按学号从小到大怎么排？int v = 1000000007;"
    assert ai_gateway.mask_shared_text(text) == text
    user = SimpleNamespace(role="student", display_name="例小明")
    note = message(user, "例小明，+86 138-0000-0011，１３８ ００００ ００１１，user@example.org。第3次为什么停？")
    assert "第3次为什么停" in note["text"]
    assert "例小明" not in note["text"] and note["text"].count("联系方式已隐藏") == 3


async def test_oi_tutor_sanitizes_history_before_sending_and_persisting(client, monkeypatch):
    payloads = []

    async def fake_provider(*args, **kwargs):
        return SimpleNamespace(
            id=None, daily_token_limit_per_student=100000, base_url="http://localhost",
            provider_type="ollama", api_key="", model_name="synthetic",
        )

    async def capture(**kwargs):
        payloads.append(kwargs["messages"])
        return "先看这一步。电话 139-0000-0000。", 30, 20, "stop"

    monkeypatch.setattr(ai_gateway, "resolve_provider", fake_provider)
    monkeypatch.setattr(ai_gateway, "call_openai_compatible", capture)
    async with get_session_factory()() as db:
        lesson = await db.scalar(
            select(Lesson).join(KnowledgeNode).where(KnowledgeNode.code == "p0_06_single_loop")
        )
        user = User(
            tenant_id=lesson.tenant_id, username="privacy-only", display_name="例小明",
            role="student", password_hash="unused", enabled_competitions=["oi"],
        )
        db.add(user)
        await db.flush()
        session = AISession(
            tenant_id=user.tenant_id, user_id=user.id, lesson_id=lesson.id,
            messages=[{"role": "user", "content": "例小明，137-0000-0000，问循环", "selected_text": "legacy@example.org"}],
        )
        await db.flush()
        db.add(session)
        await db.flush()
        result = await ai_gateway.run_socratic_tutor(
            db, user=user, message="例小明，为什么到这里停了？139 1111 0000",
            lesson_id=lesson.id, level="L2", session_id=session.id,
            code="int sum = 0; // 一段私人注释\nsum += i;",
            selected_text="姓名：例小强。第一次循环。user@example.org",
        )
        assert len(payloads) == 1
        assert "int sum = 0;" in str(payloads) and "问循环" in str(payloads)
        await db.flush()
        await db.refresh(session)
        for text in (str(payloads), str(session.messages), result["reply"]):
            for private in ("137-0000", "139 1111", "139-0000", "例小明", "例小强", "一段私人注释", "user@example.org", "legacy@example.org"):
                assert private not in text
        assert "第一次循环" in session.messages[-2]["selected_text"]
