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


def test_normalize_platform_payload_strips_emojis_markdown_and_adds_cta() -> None:
    payload = _normalize_platform_payload(
        {
            "title": "Почему дверь самолёта нельзя открыть в полёте ✈️",
            "lead": "Давление прижимает люк с силой **нескольких тонн**.",
            "body_markdown": (
                "### Принцип пробки\n\n> Люк шире проёма.\n\n---\n\n## Финал"
            ),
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
    assert "###" not in payload.body_markdown
    assert "##" not in payload.body_markdown
    assert "**" not in payload.lead
    assert ">" not in payload.body_markdown
    assert "---" not in payload.body_markdown
    assert "---" not in payload.full_copy_text
    assert DEFAULT_PARAGRAPH_MAX_URL in payload.cta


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


def test_adaptation_prompts_enforce_anti_ai_minaev_voice() -> None:
    from app.services.external_adaptation_service import (
        _ADAPTATION_SYSTEM_PROMPT,
        build_adaptation_user_prompt,
    )

    user_prompt = build_adaptation_user_prompt(
        title="За пять минут он забрал чужой компьютер",
        source_text="В 1983 году Фред Коэн показал компьютерный вирус.",
        research_context="",
        channel_url=DEFAULT_PARAGRAPH_MAX_URL,
    )
    assert "Минаев" in _ADAPTATION_SYSTEM_PROMPT
    assert "ANTI AI" in user_prompt or "ИИ-штампы" in _ADAPTATION_SYSTEM_PROMPT
    assert "в современном мире" in _ADAPTATION_SYSTEM_PROMPT


async def test_async_adaptation_job_lifecycle(monkeypatch) -> None:
    import asyncio
    from contextlib import asynccontextmanager

    from app.api.routers import distribution
    from app.api.schemas.distribution import (
        AdaptPostRequest,
        DistributionCandidateResponse,
        PlatformAdaptationPayload,
        PostExternalAdaptations,
    )

    distribution._ADAPT_JOBS.clear()

    stub_candidate = DistributionCandidateResponse(
        post_id=3227,
        channel_id=7,
        channel_name="ПАРАГРАФ (МАКС)",
        title="Вирус Коэна",
        category="history",
        has_adaptations=False,
    )
    adapted_candidate = stub_candidate.model_copy(
        update={
            "has_adaptations": True,
            "adaptations": PostExternalAdaptations(
                channel_url=DEFAULT_PARAGRAPH_MAX_URL,
                generated_at="2026-12-15T16:10:00+00:00",
                pikabu=PlatformAdaptationPayload(
                    title="Пять минут до пандемии",
                    lead="Лид",
                    body_markdown="Текст",
                    cta=DEFAULT_PARAGRAPH_MAX_URL,
                ),
                dzen=PlatformAdaptationPayload(
                    title="Как аспирант придумал слово вирус",
                    lead="Лид",
                    body_markdown="Текст",
                    cta=DEFAULT_PARAGRAPH_MAX_URL,
                ),
            ),
        }
    )

    class _FakeService:
        def __init__(self, _session) -> None:
            pass

        async def get_candidate(self, post_id: int) -> DistributionCandidateResponse:
            assert post_id == 3227
            return stub_candidate

        async def adapt_post(
            self, post_id: int, *, force: bool = False, channel_url: str | None = None
        ) -> DistributionCandidateResponse:
            assert post_id == 3227
            assert force is True
            await asyncio.sleep(0.02)
            return adapted_candidate

    @asynccontextmanager
    async def _fake_session_factory():
        yield object()

    monkeypatch.setattr(distribution, "ExternalAdaptationService", _FakeService)
    monkeypatch.setattr(distribution, "async_session_factory", _fake_session_factory)

    started = await distribution.start_post_adaptation_async(
        3227,
        AdaptPostRequest(force=True, channel_url=DEFAULT_PARAGRAPH_MAX_URL),
        session=object(),
        _="admin",
    )
    assert started.status == "running"

    await asyncio.sleep(0.05)
    finished = await distribution.get_post_adaptation_status(
        3227, session=object(), _="admin"
    )
    assert finished.status == "completed"
    assert finished.candidate is not None
    assert finished.candidate.adaptations is not None
    assert finished.candidate.adaptations.pikabu.title == "Пять минут до пандемии"
