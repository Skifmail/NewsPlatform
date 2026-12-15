"""Тесты брендированных share-карточек «ПАРАГРАФ» (Step 4, Unbounded + Pillow)."""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.infrastructure.ai.image_service import ImageGenPrompts, ImageService
from app.infrastructure.ai.paragraph_share_card import (
    UNBOUNDED_FONT_PATH,
    bind_hanging_prepositions,
    clean_share_title,
    render_paragraph_share_card,
)


def _make_clean_png(width: int = 1536, height: int = 1024) -> bytes:
    img = Image.new("RGB", (width, height), (42, 68, 96))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_bundled_unbounded_font_exists() -> None:
    assert UNBOUNDED_FONT_PATH.exists()
    assert UNBOUNDED_FONT_PATH.stat().st_size > 100_000


def test_clean_share_title_strips_html_and_quotes() -> None:
    raw = "  <b>«Почему дверь самолёта   не открыть в полёте»</b>  "
    assert clean_share_title(raw) == "Почему дверь самолёта не открыть в полёте"


def test_bind_hanging_prepositions_inserts_nbsp() -> None:
    bound = bind_hanging_prepositions("Клетка Фарадея у тебя на кухне и в быту")
    assert "у\u00a0тебя" in bound
    assert "на\u00a0кухне" in bound
    assert "и\u00a0в\u00a0быту" in bound


@pytest.mark.parametrize(
    ("size", "platform"),
    [
        ((1536, 1024), "max"),
        ((1024, 1024), "telegram"),
        ((1080, 1350), "max"),
    ],
)
def test_render_paragraph_share_card_outputs_branded_jpeg(
    size: tuple[int, int],
    platform: str,
) -> None:
    src = _make_clean_png(*size)
    out = render_paragraph_share_card(
        src,
        title="Ошибка буровой установки осушила озеро за несколько часов",
        platform=platform,
    )
    assert len(out) > 10_000
    rendered = Image.open(BytesIO(out))
    assert rendered.format == "JPEG"
    assert rendered.size == size

    # Верхний бейдж и нижний заголовок изменили пиксели относительно сплошного фона
    orig = Image.open(BytesIO(src)).convert("RGB")
    badge_coord = (round(size[0] * 0.08), round(size[1] * 0.065))
    top_badge_px = rendered.getpixel(badge_coord)
    bottom_px = rendered.getpixel((round(size[0] * 0.15), round(size[1] * 0.90)))
    center_px = rendered.getpixel((size[0] // 2, round(size[1] * 0.30)))
    assert top_badge_px != orig.getpixel(badge_coord)
    assert bottom_px != orig.getpixel((round(size[0] * 0.15), round(size[1] * 0.90)))
    # Верхняя центральная зона иллюстрации остаётся нетронутой (до ±2 из-за JPEG)
    assert all(abs(a - b) <= 3 for a, b in zip(center_px, (42, 68, 96), strict=True))


def test_render_paragraph_share_card_handles_empty_title() -> None:
    src = _make_clean_png(1200, 800)
    out = render_paragraph_share_card(src, title="", platform="max")
    rendered = Image.open(BytesIO(out))
    assert rendered.size == (1200, 800)


@pytest.mark.asyncio
async def test_image_service_applies_share_card_for_paragraph_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts = ImageGenPrompts(
        no_text_negative="no text",
        news_negative="no faces",
        cover_template="Illustration for {title}: {summary}",
        postcard_cover_template="Postcard {title}",
    )
    svc = ImageService(
        cover_image_provider="openrouter",
        openrouter_api_key="test-key",
        prompts=prompts,
    )
    clean_png = _make_clean_png(1536, 1024)
    saved_payloads: list[tuple[bytes, str, str]] = []

    monkeypatch.setattr(
        svc,
        "_generate_dalle_cover",
        AsyncMock(return_value="local://covers/raw_flux.png"),
    )
    monkeypatch.setattr(
        svc,
        "download_media_bytes",
        AsyncMock(return_value=clean_png),
    )

    def _fake_save_media(data: bytes, subdir: str, suffix: str) -> str:
        saved_payloads.append((data, subdir, suffix))
        return f"local://{subdir}/branded_share{suffix}"

    monkeypatch.setattr(
        "app.infrastructure.ai.image_service.save_media",
        _fake_save_media,
    )

    channel = SimpleNamespace(
        id=7,
        name="ПАРАГРАФ (МАКС)",
        topic="Наука и история",
        platform="max",
    )
    url, source = await svc.resolve_article_image(
        channel=channel,
        article_title="Дверь самолёта: почему давление сильнее замка",
        topic="Физика",
        image_prompt="Aircraft cabin plug door",
        teaser="Разница давления удерживает люк.",
    )
    assert url == "local://covers/branded_share.jpg"
    assert source == "generated"
    assert len(saved_payloads) == 1
    branded_bytes, subdir, suffix = saved_payloads[0]
    assert subdir == "covers"
    assert suffix == ".jpg"
    im = Image.open(BytesIO(branded_bytes))
    assert im.size == (1536, 1024)
