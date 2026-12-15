"""Тесты маршрутизации моделей DeepSeek для авторских статей и конфига."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import Settings
from app.infrastructure.ai.article_writer import ArticleWriter, WriterPrompts


def _writer_prompts() -> WriterPrompts:
    return WriterPrompts(
        default_template="{topic} | {angle} | {research_context}",
        postcard_template="{topic}",
        system_default="sys-default",
        system_devtools="sys-devtools",
        system_paragraph="sys-paragraph",
        system_postcard="sys-postcard",
        devtools_instructions="devtools",
        paragraph_instructions="{topic} | {angle} | {research_context}",
        image_hint_default="img-default",
        image_hint_postcard="img-postcard",
        image_hint_paragraph="img-paragraph",
    )


@pytest.mark.asyncio
async def test_article_writer_uses_senior_deepseek_model() -> None:
    """Авторские статьи должны писаться старшей моделью settings.deepseek_model."""
    client = MagicMock()
    client.chat_completion_with_meta = AsyncMock(
        return_value=(
            (
                '{"title": "Сетка на дверце микроволновки", '
                '"teaser": "Почему СВЧ не проходят сквозь отверстия", '
                '"body_html": "<b>Клетка Фарадея</b> — длина волны 12,2 см.", '
                '"image_prompt": "macro microwave door mesh"}'
            ),
            "stop",
        )
    )
    writer = ArticleWriter(_writer_prompts(), client=client)
    channel = SimpleNamespace(
        name="ПАРАГРАФ (МАКС)",
        topic="science",
        style_prompt="научпоп",
        platform="max",
    )

    with patch("app.infrastructure.ai.article_writer.get_settings") as settings_mock:
        settings_mock.return_value = SimpleNamespace(
            deepseek_model="deepseek-v4-pro",
            deepseek_fast_model="deepseek-flash",
        )
        draft = await writer.write(
            channel,  # type: ignore[arg-type]
            topic="Клетка Фарадея на кухне",
            angle="Сетка дверцы против длины волны 12 см",
            research_context="Частота магнетрона 2,45 ГГц.",
            body_max_length=4000,
            teaser_max_length=1200,
        )

    assert draft.title == "Сетка на дверце микроволновки"
    call_kwargs = client.chat_completion_with_meta.await_args.kwargs
    assert call_kwargs["model"] == "deepseek-v4-pro"


def test_settings_remaps_deprecated_deepseek_model_names() -> None:
    """Устаревшие имена моделей автоматически ремапятся по ролям."""
    cfg = Settings(
        _env_file=None,
        deepseek_model="deepseek-chat",
        deepseek_fast_model="deepseek-v4-flash",
    )
    assert cfg.deepseek_model == "deepseek-v4-pro"
    assert cfg.deepseek_fast_model == "deepseek-flash"
