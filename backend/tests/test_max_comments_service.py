"""Тесты сервиса комментариев MAX, ручного/автоматического режима и ИИ-генератора."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

from app.api.routers import max_comments as max_comments_router
from app.api.schemas.max_comments import (
    GenerateCommentAiDraftRequest,
    MaxCommentItemResponse,
)
from app.services.max_comments_service import (
    _COMMENT_AI_SYSTEM_PROMPT,
    _extract_sender_fields,
    sanitize_max_comment_text,
)


def test_sanitize_max_comment_text_strips_links_mentions_markdown_and_emojis() -> None:
    raw = (
        "### Заголовок\n\n"
        "Привет @ivan_petrov! Подробнее тут: [статья](https://example.com/a) "
        "и https://max.ru/test 🚀 **важная мысль**"
    )
    cleaned = sanitize_max_comment_text(raw)
    assert "###" not in cleaned
    assert "**" not in cleaned
    assert "🚀" not in cleaned
    assert "https://" not in cleaned
    assert "@ivan_petrov" not in cleaned
    assert "ivan_petrov" in cleaned
    assert "важная мысль" in cleaned


def test_extract_sender_fields_handles_user_and_channel() -> None:
    uid, name, username, is_bot = _extract_sender_fields(
        {
            "user_id": 9893245,
            "first_name": "Александр",
            "last_name": "",
            "is_bot": False,
        }
    )
    assert uid == 9893245
    assert name == "Александр"
    assert username is None
    assert is_bot is False

    ch_uid, ch_name, _, ch_bot = _extract_sender_fields(None)
    assert ch_uid is None
    assert ch_name == "Канал"
    assert ch_bot is False


def test_comment_ai_prompt_enforces_conversational_anti_pedantic_and_max_limits() -> (
    None
):
    from datetime import UTC, datetime

    from app.api.schemas.max_comments import MaxThreadMessageItem
    from app.services.max_comments_service import (
        _TONE_INSTRUCTIONS,
        MaxCommentsService,
    )

    assert "Спасибо за комментарий" in _COMMENT_AI_SYSTEM_PROMPT
    assert "ссылок (http/https)" in _COMMENT_AI_SYSTEM_PROMPT
    assert "ДУШНИЛУ" in _COMMENT_AI_SYSTEM_PROMPT
    assert "Судя по тексту" in _COMMENT_AI_SYSTEM_PROMPT
    assert "witty" in _TONE_INSTRUCTIONS

    formatted = MaxCommentsService._format_discussion_for_prompt(
        [
            MaxThreadMessageItem(
                id=1,
                comment_mid="m1",
                sender_name="Александр",
                is_own_reply=False,
                text="Высота орбиты была 15 км.",
                created_at=datetime.now(UTC),
            ),
            MaxThreadMessageItem(
                id=4,
                comment_mid="m2",
                sender_name="Мы (автор канала)",
                is_own_reply=True,
                text="Снимков привезли массу.",
                created_at=datetime.now(UTC),
            ),
            MaxThreadMessageItem(
                id=10,
                comment_mid="m3",
                sender_name="Александр",
                is_own_reply=False,
                text="Есть крутая серия фильмов блогера Сурена «Мимо Луны»!",
                created_at=datetime.now(UTC),
            ),
        ],
        current_comment_id=10,
    )
    assert "[Читатель Александр]: Высота орбиты была 15 км." in formatted
    assert "[Мы (автор канала)]: Снимков привезли массу." in formatted
    assert "ТЕКУЩАЯ РЕПЛИКА, НА КОТОРУЮ ОТВЕЧАЕМ" in formatted


async def test_comment_ai_draft_async_job_lifecycle(monkeypatch: Any) -> None:
    max_comments_router._DRAFT_JOBS.clear()

    stub_item = MaxCommentItemResponse(
        id=42,
        channel_id=7,
        channel_name="ПАРАГРАФ (МАКС)",
        processed_post_id=3272,
        post_mid="mid.post1",
        post_title="Снимки с орбиты",
        comment_mid="mid.comment1",
        sender_name="Александр",
        text="Высота орбиты была 15 км.",
        status="new",
        ai_draft=None,
        comment_created_at="2026-12-15T16:30:00Z",
    )
    completed_item = stub_item.model_copy(
        update={
            "ai_draft": (
                "Низкая периселенная орбита действительно позволяла снимать "
                "поверхность с высоким разрешением."
            ),
            "ai_draft_tone": "editorial",
        }
    )

    class _FakeService:
        def __init__(self, _session: Any) -> None:
            pass

        async def get_comment_item(self, comment_id: int) -> MaxCommentItemResponse:
            assert comment_id == 42
            return stub_item

        async def generate_ai_draft(
            self,
            comment_id: int,
            *,
            tone: str = "editorial",
            custom_hint: str | None = None,
        ) -> MaxCommentItemResponse:
            assert comment_id == 42
            assert tone == "editorial"
            assert custom_hint == "коротко"
            await asyncio.sleep(0.02)
            return completed_item

    @asynccontextmanager
    async def _fake_session_factory():
        yield object()

    monkeypatch.setattr(max_comments_router, "MaxCommentsService", _FakeService)
    monkeypatch.setattr(
        max_comments_router, "async_session_factory", _fake_session_factory
    )

    started = await max_comments_router.start_comment_ai_draft_async(
        42,
        GenerateCommentAiDraftRequest(tone="editorial", custom_hint="коротко"),
        session=object(),  # type: ignore[arg-type]
        _="admin",
    )
    assert started.status == "running"

    await asyncio.sleep(0.05)
    finished = await max_comments_router.get_comment_ai_draft_status(
        42,
        session=object(),  # type: ignore[arg-type]
        _="admin",
    )
    assert finished.status == "completed"
    assert finished.draft is not None
    assert "разрешением" in finished.draft


async def test_webhook_and_manual_auto_toggle_flow(monkeypatch: Any) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.infrastructure.database import Base
    from app.infrastructure.models.channel import Channel
    from app.services.max_comments_service import MaxCommentsService

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        ch = Channel(
            name="ПАРАГРАФ (МАКС)",
            platform="max",
            platform_id="-76062330007634",
            topic="science",
        )
        session.add(ch)
        await session.commit()

        service = MaxCommentsService(session)
        monkeypatch.setattr(
            service,
            "_ensure_bot_identity",
            lambda: asyncio.sleep(0, result=(331140730, "Пост Мастер")),
        )
        monkeypatch.setattr(
            service,
            "ensure_webhook_subscription",
            lambda: asyncio.sleep(0, result=True),
        )
        monkeypatch.setattr(service, "_broadcast_change", lambda _p: asyncio.sleep(0))

        # 1. По умолчанию включён ручной режим (auto_reply_enabled = False)
        assert await service.is_auto_reply_enabled() is False

        row1, should_auto1 = await service.ingest_webhook_update(
            {
                "update_type": "comment_created",
                "timestamp": 1797343754847,
                "message": {
                    "recipient": {
                        "chat_type": "chat",
                        "chat_id": -76062330007634,
                        "post_id": "mid.post_a",
                    },
                    "timestamp": 1797343754847,
                    "body": {"mid": "mid.c1", "text": "А какая высота орбиты была?"},
                    "sender": {
                        "user_id": 9893245,
                        "first_name": "Александр",
                        "is_bot": False,
                    },
                },
            }
        )
        assert row1 is not None
        assert row1.status == "new"
        assert should_auto1 is False

        # 2. Включаем автоответ ИИ через переключатель
        updated_cfg = await service.update_settings(
            auto_reply_enabled=True, auto_reply_tone="editorial"
        )
        assert updated_cfg.auto_reply_enabled is True

        row2, should_auto2 = await service.ingest_webhook_update(
            {
                "update_type": "comment_created",
                "timestamp": 1797343759000,
                "message": {
                    "recipient": {
                        "chat_type": "chat",
                        "chat_id": -76062330007634,
                        "post_id": "mid.post_a",
                    },
                    "timestamp": 1797343759000,
                    "body": {"mid": "mid.c2", "text": "Очень крутой разбор про оптику"},
                    "sender": {
                        "user_id": 777111,
                        "first_name": "Дмитрий",
                        "is_bot": False,
                    },
                },
            }
        )
        assert row2 is not None
        assert should_auto2 is True

        # 3. Выключаем тумблер обратно — автоответчик не должен сработать
        await service.update_settings(
            auto_reply_enabled=False, auto_reply_tone="factual"
        )
        assert await service.is_auto_reply_enabled() is False
        skipped = await service.run_auto_reply_for_comment(row2.id)
        assert skipped is None

        # 4. Ответ бота связывается с родительским комментарием
        await service.ingest_webhook_update(
            {
                "update_type": "comment_created",
                "timestamp": 1797343765000,
                "message": {
                    "recipient": {
                        "chat_type": "chat",
                        "chat_id": -76062330007634,
                        "post_id": "mid.post_a",
                    },
                    "timestamp": 1797343765000,
                    "link": {
                        "type": "reply",
                        "message": {
                            "mid": "mid.c1",
                            "text": "А какая высота орбиты была?",
                        },
                    },
                    "body": {
                        "mid": "mid.bot_reply_1",
                        "text": "Периселений опускали до 15 км.",
                    },
                    "sender": {
                        "user_id": 331140730,
                        "first_name": "Пост Мастер",
                        "is_bot": True,
                    },
                },
            }
        )
        await session.refresh(row1)
        assert row1.status == "replied"
        assert row1.reply_comment_mid == "mid.bot_reply_1"
        assert row1.reply_text == "Периселений опускали до 15 км."

    await engine.dispose()
