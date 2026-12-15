"""Рендер брендированных share-карточек «ПАРАГРАФ» поверх чистых FLUX-обложек.

Накладывает серверную кириллическую типографику (шрифт Unbounded) и аккуратный
бейдж атрибуции канала («ПАРАГРАФ · МАКС»), чтобы при пересылке картинки без
текста или репосте сохранялся источник и заголовок материала.
"""

from __future__ import annotations

import html
import math
import re
from io import BytesIO
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw, ImageFilter, ImageFont

_FONTS_DIR: Final[Path] = (
    Path(__file__).resolve().parent.parent.parent / "assets" / "fonts"
)
UNBOUNDED_FONT_PATH: Final[Path] = _FONTS_DIR / "Unbounded-Variable.ttf"
MANROPE_FONT_PATH: Final[Path] = _FONTS_DIR / "Manrope-Variable.ttf"

_HTML_TAG_RE: Final[re.Pattern[str]] = re.compile(r"<[^>]+>")
_SHORT_PREPOSITIONS: Final[frozenset[str]] = frozenset(
    {
        "а",
        "в",
        "во",
        "и",
        "из",
        "к",
        "ко",
        "на",
        "не",
        "ни",
        "но",
        "о",
        "об",
        "от",
        "по",
        "с",
        "со",
        "у",
        "за",
    }
)

_NBSP: Final[str] = "\u00a0"


def clean_share_title(raw_title: str) -> str:
    """Очищает заголовок от HTML-тегов и лишних пробелов.

    Args:
        raw_title: Исходный заголовок статьи или короткого факта.

    Returns:
        Чистая строка заголовка.
    """
    unescaped = html.unescape(raw_title or "")
    no_tags = _HTML_TAG_RE.sub("", unescaped)
    normalized = re.sub(r"\s+", " ", no_tags).strip()
    return normalized.strip("«»\"'")


def bind_hanging_prepositions(text: str) -> str:
    """Привязывает короткие русские предлоги и союзы неразрывным пробелом.

    Args:
        text: Очищенный текст заголовка.

    Returns:
        Текст с неразрывными пробелами после предлогов/союзов.
    """
    tokens = text.split(" ")
    if len(tokens) < 2:
        return text
    out: list[str] = []
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        tail = tok.rsplit(_NBSP, 1)[-1]
        cleaned = tail.lower().strip("«»\"'([—-")
        if cleaned in _SHORT_PREPOSITIONS and idx + 1 < len(tokens):
            tokens[idx + 1] = f"{tok}{_NBSP}{tokens[idx + 1]}"
        else:
            out.append(tok)
        idx += 1
    return " ".join(out)


def _load_variable_font(path: Path, size: int, weight: int) -> ImageFont.FreeTypeFont:
    """Загружает вариативный TTF-шрифт с нужным весом."""
    font = ImageFont.truetype(str(path), size=max(12, size))
    try:
        font.set_variation_by_axes([weight])
    except Exception:  # noqa: BLE001
        pass
    return font


def _wrap_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
    """Разбивает текст на строки по ширине с сохранением неразрывных связок."""
    words = bind_hanging_prepositions(text).split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        rendered = candidate.replace(_NBSP, " ")
        bbox = draw.textbbox((0, 0), rendered, font=font)
        if bbox[2] - bbox[0] <= max_width or not current:
            current = candidate
        else:
            lines.append(current.replace(_NBSP, " "))
            current = word
    if current:
        lines.append(current.replace(_NBSP, " "))
    return lines


def _pick_title_layout(
    draw: ImageDraw.ImageDraw,
    title: str,
    max_width: int,
    base_size: int,
    max_lines: int = 3,
) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """Подбирает кегль Unbounded так, чтобы заголовок уместился в 2-3 строки."""
    for factor in (1.0, 0.90, 0.82, 0.74, 0.66, 0.58):
        size = max(22, round(base_size * factor))
        font = _load_variable_font(UNBOUNDED_FONT_PATH, size=size, weight=760)
        lines = _wrap_lines(draw, title, font, max_width)
        widest = max(
            (draw.textbbox((0, 0), ln, font=font)[2] for ln in lines),
            default=0,
        )
        if len(lines) <= max_lines and widest <= max_width * 1.03:
            return font, lines

    fallback_font = _load_variable_font(
        UNBOUNDED_FONT_PATH, size=max(20, round(base_size * 0.54)), weight=760
    )
    lines = _wrap_lines(draw, title, fallback_font, max_width)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .,;:—-") + "…"
    return fallback_font, lines


def _build_bottom_gradient(width: int, height: int, has_title: bool) -> Image.Image:
    """Строит плавный нижний градиент для контраста типографики."""
    grad_ratio = 0.48 if has_title else 0.22
    grad_h = max(1, round(height * grad_ratio))
    alpha_col = Image.new("L", (1, grad_h), 0)
    max_alpha = 224 if has_title else 120
    for y in range(grad_h):
        t = y / max(1, grad_h - 1)
        alpha = round(max_alpha * math.pow(t, 1.65))
        alpha_col.putpixel((0, y), min(255, alpha))

    alpha_band = alpha_col.resize((width, grad_h), Image.Resampling.BILINEAR)
    band = Image.new("RGBA", (width, grad_h), (11, 10, 9, 0))
    band.putalpha(alpha_band)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    overlay.alpha_composite(band, (0, height - grad_h))
    return overlay


def render_paragraph_share_card(
    image_bytes: bytes,
    *,
    title: str = "",
    platform: str | None = "max",
    channel_url_hint: str = "max.ru/se13343929_biz",
    jpeg_quality: int = 93,
) -> bytes:
    """Накладывает заголовок Unbounded и бейдж атрибуции «ПАРАГРАФ · МАКС».

    Args:
        image_bytes: Исходные байты иллюстрации (clean FLUX / PNG / JPEG).
        title: Заголовок статьи или дневного короткого факта.
        platform: Платформа канала (``max``, ``telegram``, ``vk``).
        channel_url_hint: Короткая подпись ссылки для MAX-атрибуции.
        jpeg_quality: Качество итогового JPEG (1..100).

    Returns:
        Байты готового брендированного JPEG.
    """
    base = Image.open(BytesIO(image_bytes)).convert("RGBA")
    width, height = base.size
    short_side = min(width, height)

    cleaned_title = clean_share_title(title)
    has_title = bool(cleaned_title)

    # 1. Плавное затемнение нижней зоны (центр и верх иллюстрации остаются чистыми)
    base = Image.alpha_composite(base, _build_bottom_gradient(width, height, has_title))

    pad_x = round(width * 0.048)
    pad_top = round(height * 0.048)
    pad_bottom = round(height * 0.052)

    ui_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ui_layer)
    shadow_draw = ImageDraw.Draw(shadow_layer)

    # 2. Верхний аккуратный бейдж атрибуции («ПАРАГРАФ · МАКС»)
    is_max = (platform or "").strip().lower() == "max"
    badge_label = "ПАРАГРАФ · МАКС" if is_max else "ПАРАГРАФ"
    badge_font_size = max(16, round(short_side * 0.022))
    badge_font = _load_variable_font(UNBOUNDED_FONT_PATH, badge_font_size, weight=780)
    hint_font = _load_variable_font(
        MANROPE_FONT_PATH, max(14, round(short_side * 0.019)), weight=700
    )

    label_box = draw.textbbox((0, 0), badge_label, font=badge_font)
    label_w = label_box[2] - label_box[0]
    label_h = label_box[3] - label_box[1]

    dot_r = max(4, round(badge_font_size * 0.24))
    pill_pad_x = round(badge_font_size * 0.80)
    pill_pad_y = round(badge_font_size * 0.46)
    gap_dot = round(badge_font_size * 0.52)

    pill_w = pill_pad_x * 2 + dot_r * 2 + gap_dot + label_w
    pill_h = pill_pad_y * 2 + label_h
    pill_rect = (pad_x, pad_top, pad_x + pill_w, pad_top + pill_h)
    pill_radius = pill_h // 2

    shadow_draw.rounded_rectangle(
        (pill_rect[0], pill_rect[1] + 4, pill_rect[2], pill_rect[3] + 4),
        radius=pill_radius,
        fill=(0, 0, 0, 130),
    )
    draw.rounded_rectangle(
        pill_rect,
        radius=pill_radius,
        fill=(14, 12, 10, 196),
        outline=(245, 236, 218, 76),
        width=max(1, round(short_side * 0.0016)),
    )

    dot_cx = pad_x + pill_pad_x + dot_r
    dot_cy = pad_top + pill_h // 2
    draw.ellipse(
        (dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r),
        fill=(224, 62, 54, 255),
    )

    text_x = dot_cx + dot_r + gap_dot - label_box[0]
    text_y = pad_top + (pill_h - label_h) // 2 - label_box[1]
    draw.text((text_x, text_y), badge_label, font=badge_font, fill=(250, 243, 228, 248))

    # 3. Заголовок внизу слева в Unbounded + тонкая янтарно-алая линия акцента
    if has_title:
        max_text_w = width - pad_x * 2
        base_title_size = round(short_side * 0.049)
        title_font, lines = _pick_title_layout(
            draw,
            cleaned_title,
            max_width=max_text_w,
            base_size=base_title_size,
            max_lines=3,
        )

        cap_box = draw.textbbox((0, 0), "Н", font=title_font)
        cap_h = cap_box[3] - cap_box[1]
        line_step = round(cap_h * 1.36)
        block_h = cap_h + line_step * (len(lines) - 1)

        # Если канал в MAX — под заголовком даём микро-строку атрибуции для репостов
        footer_h = 0
        footer_gap = 0
        footer_text = (
            f"Канал «Параграф» в MAX  ·  {channel_url_hint}"
            if is_max and channel_url_hint
            else ""
        )
        if footer_text:
            f_box = draw.textbbox((0, 0), footer_text, font=hint_font)
            footer_h = f_box[3] - f_box[1]
            footer_gap = round(cap_h * 0.42)

        bottom_cursor = height - pad_bottom
        if footer_text:
            f_box = draw.textbbox((0, 0), footer_text, font=hint_font)
            fy = bottom_cursor - footer_h - f_box[1]
            shadow_draw.text(
                (pad_x, fy + 2),
                footer_text,
                font=hint_font,
                fill=(0, 0, 0, 200),
            )
            draw.text(
                (pad_x, fy),
                footer_text,
                font=hint_font,
                fill=(218, 206, 184, 224),
            )
            bottom_cursor -= footer_h + footer_gap

        first_cap_top = bottom_cursor - block_h

        # Двухцветная редакционная линия-акцент над заголовком
        bar_h = max(3, round(short_side * 0.0045))
        bar_y = first_cap_top - round(cap_h * 0.48) - bar_h
        red_w = round(width * 0.055)
        amber_w = round(width * 0.095)
        draw.rounded_rectangle(
            (pad_x, bar_y, pad_x + red_w, bar_y + bar_h),
            radius=bar_h // 2,
            fill=(224, 62, 54, 255),
        )
        draw.rounded_rectangle(
            (pad_x + red_w + 8, bar_y, pad_x + red_w + 8 + amber_w, bar_y + bar_h),
            radius=bar_h // 2,
            fill=(255, 181, 71, 235),
        )

        shadow_offset = max(2, round(short_side * 0.004))
        for idx, line in enumerate(lines):
            l_box = draw.textbbox((0, 0), line, font=title_font)
            lx = pad_x - l_box[0]
            ly = first_cap_top + idx * line_step - cap_box[1]
            shadow_draw.text(
                (lx, ly + shadow_offset),
                line,
                font=title_font,
                fill=(0, 0, 0, 225),
                stroke_width=max(2, round(short_side * 0.004)),
                stroke_fill=(0, 0, 0, 210),
            )
            draw.text(
                (lx, ly),
                line,
                font=title_font,
                fill=(252, 247, 237, 255),
            )

    blur_radius = max(4, round(short_side * 0.009))
    blurred_shadow = shadow_layer.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    composed = Image.alpha_composite(base, blurred_shadow)
    composed = Image.alpha_composite(composed, ui_layer)

    out = BytesIO()
    composed.convert("RGB").save(
        out,
        format="JPEG",
        quality=max(70, min(100, jpeg_quality)),
        optimize=True,
    )
    return out.getvalue()
