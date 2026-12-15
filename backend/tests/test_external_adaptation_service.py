"""Тесты сервиса адаптации статей под Пикабу и Яндекс Дзен."""

import json

from app.domain.article_meta import parse_article_meta, serialize_article_meta
from app.infrastructure.models.channel import Channel
from app.infrastructure.models.processed_post import ProcessedPost
from app.services.external_adaptation_service import (
    DEFAULT_PARAGRAPH_MAX_URL,
    _normalize_platform_payload,
    compose_full_copy_text,
    extract_clean_post_source_text,
    infer_channel_public_url,
    strip_emojis_and_clean,
)


def test_strip_emojis_and_clean_removes_messenger_icons() -> None:
    raw = "Сетка на дверце микроволновки 🛡️\n\nПочему ты всё видишь 🔍  #физика"
    cleaned = strip_emojis_and_clean(raw)
    assert "🛡️" not in cleaned
    assert "🔍" not in cleaned
    assert "Сетка на дверце микроволновки" in cleaned


def test_extract_clean_post_source_text_strips_html_and_hashtags() -> None:
    post = ProcessedPost(
        channel_id=7,
        rewritten_text=(
            "<b>Дверь самолёта: почему давление сильнее замка</b>\n\n"
            "🔎 Люк работает как пробка.\n\n#авиация #физика"
        ),
        article_title="Дверь самолёта",
    )
    cleaned = extract_clean_post_source_text(post)
    assert "<b>" not in cleaned
    assert "🔎" not in cleaned
    assert "#авиация" not in cleaned
    assert "Люк работает как пробка." in cleaned


def test_infer_channel_public_url_extracts_max_slug_from_post_url() -> None:
    ch = Channel(name="ПАРАГРАФ (МАКС)", platform="max", platform_id="-76062330007634")
    url = infer_channel_public_url(ch, "https://max.ru/se13343929_biz/AaAtNzvcNzU")
    assert url == "https://max.ru/se13343929_biz"


def test_normalize_platform_payload_enforces_no_emojis_and_channel_cta() -> None:
    payload = _normalize_platform_payload(
        {
            "title": "Почему дверь самолёта нельзя открыть в полёте ✈️",
            "lead": "Давление прижимает люк с силой нескольких тонн.",
            "body_markdown": "### Принцип пробки\nЛюк шире проёма.",
            "cta": "Заглядывайте в канал",
            "tags": ["#Авиация", "Физика ⚡️"],
        },
        platform="pikabu",
        channel_url=DEFAULT_PARAGRAPH_MAX_URL,
        fallback_title="Дверь самолёта",
    )
    assert "✈️" not in payload.title
    assert "⚡️" not in payload.tags[1]
    assert payload.tags == ["Авиация", "Физика"]
    assert DEFAULT_PARAGRAPH_MAX_URL in payload.cta
    assert "---" in payload.full_copy_text


def test_article_meta_preserves_external_adaptations_roundtrip() -> None:
    raw = json.dumps(
        {
            "category": "everyday_object",
            "cover_title": "Дверь самолёта",
            "external_adaptations": {
                "channel_url": DEFAULT_PARAGRAPH_MAX_URL,
                "generated_at": "2026-12-15T10:00:00+00:00",
                "pikabu": {
                    "title": "Заголовок",
                    "lead": "Лид",
                    "body_markdown": "Текст",
                    "cta": DEFAULT_PARAGRAPH_MAX_URL,
                    "tags": ["Научпоп"],
                    "full_copy_text": compose_full_copy_text(
                        "Лид", "Текст", DEFAULT_PARAGRAPH_MAX_URL, platform="pikabu"
                    ),
                },
            },
        },
        ensure_ascii=False,
    )
    meta = parse_article_meta(raw)
    assert meta.category == "everyday_object"
    assert meta.external_adaptations is not None
    reparsed = parse_article_meta(serialize_article_meta(meta))
    assert reparsed.external_adaptations == meta.external_adaptations
