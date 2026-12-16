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

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

_ASSETS_DIR: Final[Path] = Path(__file__).resolve().parent.parent.parent / "assets"
_FONTS_DIR: Final[Path] = _ASSETS_DIR / "fonts"
UNBOUNDED_FONT_PATH: Final[Path] = _FONTS_DIR / "Unbounded-Variable.ttf"
MANROPE_FONT_PATH: Final[Path] = _FONTS_DIR / "Manrope-Variable.ttf"
PARAGRAPH_LOGO_CIRCLE_PATH: Final[Path] = (
    _ASSETS_DIR / "covers" / "paragraph_logo_circle.png"
)

_HTML_TAG_RE: Final[re.Pattern[str]] = re.compile(r"<[^>]+>")
_EMOJI_STRIP_RE: Final[re.Pattern[str]] = re.compile(
    "["
    "\U0001f000-\U0001faff"
    "\u2600-\u27bf"
    "\ufe00-\ufe0f"
    "\u200d"
    "]+"
)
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
    """Очищает заголовок от HTML-тегов, эмодзи и лишних пробелов.

    Args:
        raw_title: Исходный заголовок статьи или короткого факта.

    Returns:
        Чистая строка заголовка без символов, отсутствующих в шрифте обложки.
    """
    unescaped = html.unescape(raw_title or "")
    no_tags = _HTML_TAG_RE.sub("", unescaped)
    no_emoji = _EMOJI_STRIP_RE.sub("", no_tags)
    normalized = re.sub(r"\s+", " ", no_emoji).strip()
    return normalized.strip("«»\"'").strip()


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


def _metaball_capsule_points(
    *,
    xc: float,
    y0: float,
    r_medallion: float,
    r_pill: float,
    r_fillet: float,
    x_right: float,
    arc_steps: int = 96,
) -> list[tuple[float, float]]:
    """Строит гладкий G1-контур круглого медальона, плавно переходящего в капсулу."""
    dx = math.sqrt((r_medallion + r_fillet) ** 2 - (r_pill + r_fillet) ** 2)
    xf = xc + dx
    x_cap = max(xf + 1.0, x_right - r_pill)
    alpha = math.atan2(r_pill + r_fillet, dx)

    pts: list[tuple[float, float]] = []

    # 1. Верхняя вогнутая галтель (от медальона к верхнему краю капсулы)
    yf_top = y0 - r_pill - r_fillet
    for i in range(arc_steps + 1):
        t = (math.pi - alpha) + (math.pi / 2.0 - (math.pi - alpha)) * (i / arc_steps)
        pts.append((xf + r_fillet * math.cos(t), yf_top + r_fillet * math.sin(t)))

    # 2. Правое полукруглое завершение капсулы
    for i in range(arc_steps + 1):
        t = -math.pi / 2.0 + math.pi * (i / arc_steps)
        pts.append((x_cap + r_pill * math.cos(t), y0 + r_pill * math.sin(t)))

    # 3. Нижняя вогнутая галтель (от нижнего края капсулы к медальону)
    yf_bot = y0 + r_pill + r_fillet
    for i in range(arc_steps + 1):
        t = -math.pi / 2.0 + (-(math.pi - alpha) - (-math.pi / 2.0)) * (i / arc_steps)
        pts.append((xf + r_fillet * math.cos(t), yf_bot + r_fillet * math.sin(t)))

    # 4. Левая дуга увеличенного медальона (через низ, левый край и верх)
    medallion_steps = round(arc_steps * 1.6)
    for i in range(medallion_steps + 1):
        t = alpha + (2.0 * math.pi - 2.0 * alpha) * (i / medallion_steps)
        pts.append((xc + r_medallion * math.cos(t), y0 + r_medallion * math.sin(t)))

    return pts


def _render_metaball_badge(
    *,
    badge_label: str,
    badge_font: ImageFont.FreeTypeFont,
    short_side: int,
    logo_path: Path | None = None,
) -> tuple[Image.Image, Image.Image, int]:
    """Рендерит единый бейдж: круглый логотип + плавный переход в капсулу (4x SSAA).

    Returns:
        Кортеж ``(badge_rgba, shadow_rgba, margin)`` с запасом под мягкую тень.
    """
    dummy_draw = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    label_box = dummy_draw.textbbox((0, 0), badge_label, font=badge_font)
    label_w = label_box[2] - label_box[0]
    label_h = label_box[3] - label_box[1]

    font_size = badge_font.size
    pill_pad_y = round(font_size * 0.48)
    r_pill = (pill_pad_y * 2 + label_h) / 2.0
    # Медальон чуть крупнее капсулы и плавно перетекает в неё единым контуром
    r_medallion = round(r_pill * 1.38, 2)
    r_fillet = round(r_pill * 1.95, 2)

    # Логотип почти вровень с единым корпусом, оставляя лишь микро-ободок канта
    collar = max(1.0, round(short_side * 0.0014, 2))
    r_logo = r_medallion - collar
    gap_after_logo = round(font_size * 0.62)
    right_pad = round(font_size * 0.90)

    margin = max(6, round(short_side * 0.008))
    xc = margin + r_medallion
    y0 = margin + r_medallion
    text_start_x = xc + r_logo + gap_after_logo
    x_right = text_start_x + label_w + right_pad

    patch_w = math.ceil(x_right + margin)
    patch_h = math.ceil(margin * 2 + r_medallion * 2 + 6)

    ss = 4
    hi_w, hi_h = patch_w * ss, patch_h * ss
    border_w = max(1.2, short_side * 0.0016)

    outer_pts = _metaball_capsule_points(
        xc=xc * ss,
        y0=y0 * ss,
        r_medallion=r_medallion * ss,
        r_pill=r_pill * ss,
        r_fillet=r_fillet * ss,
        x_right=x_right * ss,
    )
    inner_pts = _metaball_capsule_points(
        xc=xc * ss,
        y0=y0 * ss,
        r_medallion=(r_medallion - border_w) * ss,
        r_pill=(r_pill - border_w) * ss,
        r_fillet=(r_fillet + border_w) * ss,
        x_right=(x_right - border_w) * ss,
    )

    outer_mask_hi = Image.new("L", (hi_w, hi_h), 0)
    ImageDraw.Draw(outer_mask_hi).polygon(outer_pts, fill=255)
    outer_mask = outer_mask_hi.resize((patch_w, patch_h), Image.Resampling.LANCZOS)

    inner_mask_hi = Image.new("L", (hi_w, hi_h), 0)
    ImageDraw.Draw(inner_mask_hi).polygon(inner_pts, fill=255)
    inner_mask = inner_mask_hi.resize((patch_w, patch_h), Image.Resampling.LANCZOS)

    ring_mask = ImageChops.subtract(outer_mask, inner_mask)

    # Единое графитовое стекло циферблата/капсулы с мягким градиентом и золотым кантом
    badge_layer = Image.new("RGBA", (patch_w, patch_h), (0, 0, 0, 0))
    body_grad = Image.new("RGBA", (patch_w, 1))
    neck_start_x = xc + r_logo * 0.65
    neck_end_x = text_start_x + font_size * 1.4
    for px in range(patch_w):
        if px <= neck_start_x:
            t = 0.0
        elif px >= neck_end_x:
            t = 1.0
        else:
            t = (px - neck_start_x) / max(1.0, neck_end_x - neck_start_x)
        # Плавный переход от тёмного циферблата к глубокому графиту капсулы
        cr = round(23 * (1.0 - t) + 14 * t)
        cg = round(28 * (1.0 - t) + 17 * t)
        cb = round(35 * (1.0 - t) + 22 * t)
        ca = round(242 * (1.0 - t) + 216 * t)
        body_grad.putpixel((px, 0), (cr, cg, cb, ca))
    body_fill = body_grad.resize((patch_w, patch_h), Image.Resampling.BILINEAR)
    grad_alpha = body_fill.getchannel("A")
    body_fill.putalpha(ImageChops.multiply(outer_mask, grad_alpha))
    badge_layer = Image.alpha_composite(badge_layer, body_fill)

    resolved_logo = logo_path if logo_path is not None else PARAGRAPH_LOGO_CIRCLE_PATH
    if resolved_logo.exists():
        logo_src = Image.open(resolved_logo).convert("RGBA")
        logo_d = max(16, round(r_logo * 2))
        logo_resized = logo_src.resize((logo_d, logo_d), Image.Resampling.LANCZOS)
        # Смягчаем правую дугу ободка логотипа для бесшовного перехода в капсулу
        l_alpha = logo_resized.getchannel("A")
        fade_band = Image.new("L", (logo_d, logo_d), 255)
        r_half = logo_d / 2.0
        for ly_i in range(logo_d):
            dy = (ly_i + 0.5 - r_half) / r_half
            for lx_i in range(logo_d):
                dx_n = (lx_i + 0.5 - r_half) / r_half
                dist = math.hypot(dx_n, dy)
                if dx_n > 0.25 and dist > 0.86:
                    # Правый внешний микро-край мягко растворяется в теле капсулы
                    edge_t = min(1.0, (dist - 0.86) / 0.14)
                    side_t = min(1.0, (dx_n - 0.25) / 0.65)
                    atten = 1.0 - 0.55 * edge_t * side_t
                    fade_band.putpixel((lx_i, ly_i), round(255 * atten))
        logo_resized.putalpha(ImageChops.multiply(l_alpha, fade_band))
        lx = round(xc - logo_d / 2.0)
        ly = round(y0 - logo_d / 2.0)
        badge_layer.alpha_composite(logo_resized, (lx, ly))
    else:
        bdraw = ImageDraw.Draw(badge_layer)
        dot_r = max(4, round(font_size * 0.28))
        bdraw.ellipse(
            (xc - dot_r, y0 - dot_r, xc + dot_r, y0 + dot_r),
            fill=(224, 62, 54, 255),
        )

    # Единый непрерывный золотистый кант поверх контура медальона и капсулы
    border_grad = Image.new("RGBA", (patch_w, 1))
    for px in range(patch_w):
        t = min(1.0, max(0.0, (px - xc) / max(1.0, x_right - xc)))
        # Слева кант ярче в тон золотому ободку, вправо уходит в деликатный отблеск
        ba = round(185 * (1.0 - t) + 108 * t)
        border_grad.putpixel((px, 0), (228, 192, 124, ba))
    border_fill = border_grad.resize((patch_w, patch_h), Image.Resampling.BILINEAR)
    border_fill.putalpha(ImageChops.multiply(ring_mask, border_fill.getchannel("A")))
    badge_layer = Image.alpha_composite(badge_layer, border_fill)

    bdraw = ImageDraw.Draw(badge_layer)
    tx = round(text_start_x) - label_box[0]
    ty = round(y0 - label_h / 2.0) - label_box[1]
    bdraw.text((tx, ty), badge_label, font=badge_font, fill=(250, 243, 228, 248))

    # Мягкая тень под единым контуром медальона и капсулы
    shadow_hi = Image.new("L", (hi_w, hi_h), 0)
    shadow_pts = [(x, y + 4 * ss) for x, y in outer_pts]
    ImageDraw.Draw(shadow_hi).polygon(shadow_pts, fill=255)
    shadow_mask = shadow_hi.resize((patch_w, patch_h), Image.Resampling.LANCZOS)
    shadow_layer = Image.new("RGBA", (patch_w, patch_h), (0, 0, 0, 0))
    shadow_layer.putalpha(
        shadow_mask.point(lambda a: round(a * (135 / 255.0)))
    )

    return badge_layer, shadow_layer, margin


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

    # 2. Верхний единый бейдж атрибуции: круглый логотип + плавный переход в капсулу
    is_max = (platform or "").strip().lower() == "max"
    badge_label = "ПАРАГРАФ · МАКС" if is_max else "ПАРАГРАФ"
    badge_font_size = max(16, round(short_side * 0.022))
    badge_font = _load_variable_font(UNBOUNDED_FONT_PATH, badge_font_size, weight=780)
    hint_font = _load_variable_font(
        MANROPE_FONT_PATH, max(14, round(short_side * 0.019)), weight=700
    )

    badge_patch, badge_shadow_patch, badge_margin = _render_metaball_badge(
        badge_label=badge_label,
        badge_font=badge_font,
        short_side=short_side,
    )
    badge_pos = (max(0, pad_x - badge_margin), max(0, pad_top - badge_margin))
    shadow_layer.alpha_composite(badge_shadow_patch, badge_pos)
    ui_layer.alpha_composite(badge_patch, badge_pos)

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
