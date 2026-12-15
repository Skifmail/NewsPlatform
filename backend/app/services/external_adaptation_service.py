"""Сервис адаптации опубликованных постов под Пикабу и Яндекс Дзен.

Превращает проверенные посты мессенджер-канала «ПАРАГРАФ» в самодостаточные
статьи для рекомендательных лент Пикабу и Дзена:
- убирает мессенджерный шум (эмодзи, HTML-теги, хэштеги, обрывы под кнопки);
- опирается только на факты самого поста и сохранённых ``research_sources``;
- формирует нативные заголовки, подзаголовки, теги и ненавязчивый CTA на MAX;
- кэширует результат в ``ProcessedPost.article_meta.external_adaptations``.
"""

from __future__ import annotations

import html
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.distribution import (
    DistributionCandidateResponse,
    PlatformAdaptationPayload,
    PostExternalAdaptations,
    SaveAdaptationsRequest,
)
from app.core.config import get_settings
from app.domain.article_meta import parse_article_meta, serialize_article_meta
from app.domain.enums import PostStatus
from app.infrastructure.ai.deepseek_client import DeepSeekClient
from app.infrastructure.media_store import public_media_url
from app.infrastructure.models.channel import Channel
from app.infrastructure.models.post_metric import PostMetric
from app.infrastructure.models.processed_post import ProcessedPost

DEFAULT_PARAGRAPH_MAX_URL = "https://max.ru/se13343929_biz"

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HASHTAG_LINE_RE = re.compile(r"(?:^|\s)#[А-Яа-яЁёA-Za-z0-9_]+")
# Убираем пиктограммы/эмодзи и вариационные селекторы, оставляя кириллицу и типографику.
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE00-\U0000FE0F"
    "\U0000200D"
    "]+",
    flags=re.UNICODE,
)

_ADAPTATION_SYSTEM_PROMPT = (
    "Ты — опытный SEO/Discover-редактор, колумнист и автор познавательного медиа "
    "«ПАРАГРАФ», адаптирующий материалы для Пикабу и Яндекс Дзена.\n"
    "ГЛАВНОЕ ПРАВИЛО: текст НЕ должен выглядеть стерильным, учебниковым или написанным "
    "ChatGPT. Пиши живым человеческим языком с лёгким сухим сарказмом, разговорной "
    "небрежностью и рваным ритмом в духе Сергея Минаева («ЧТИВО» / «Минаев Live»).\n"
    "ЖЕСТКО ЗАПРЕЩЕНЫ ИИ-штампы: «в современном мире», «стоит отметить», «на "
    "сегодняшний день», "
    "«важно понимать», «не секрет что», «данный сервис / данное явление», "
    "«революционная технология», "
    "«инновационное решение», «открывает новые возможности», «с каждым днём», "
    "«погрузимся», "
    "«следует учитывать», «таким образом», «подводя итог».\n"
    "Точность фактов: используй ТОЛЬКО факты, числа, имена и механизмы из исходного "
    "поста "
    "и приложенных исследовательских выдержек. Никогда не выдумывай новые цифры, даты, "
    "имена или цитаты. "
    "Не глумись над жертвами реальных трагедий — иронизируй только над мифами, пафосом "
    "и просчётами.\n"
    "Строго запрещены любые эмодзи и смайлики в заголовках и тексте, а также ЛЮБАЯ "
    "Markdown-разметка (никаких #, ##, ###, **, *, >, ---): редакторы Пикабу и Студии "
    "Дзена визуальные, сырой Markdown вставляется мусорными символами и выдаёт ИИ.\n"
    "Верни строго валидный JSON без пояснений вокруг."
)


def strip_markdown_syntax(text: str) -> str:
    """Убирает сырую Markdown-разметку (##, ###, **, >, ---) для чистой вставки."""
    if not text:
        return ""
    cleaned_lines: list[str] = []
    for raw_line in text.splitlines():
        s = raw_line.strip()
        if re.fullmatch(r"[-*_]{3,}", s):
            continue
        s = re.sub(r"^#{1,6}\s+", "", s)
        s = re.sub(r"^>\s*", "", s)
        s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
        s = re.sub(r"__(.+?)__", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        cleaned_lines.append(s)
    result = "\n".join(cleaned_lines)
    return re.sub(r"\n{3,}", "\n\n", result).strip()


def strip_emojis_and_clean(text: str) -> str:
    """Удаляет эмодзи и схлопывает лишние пробелы, сохраняя переносы строк."""
    if not text:
        return ""
    cleaned = _EMOJI_RE.sub("", text)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in cleaned.splitlines()]
    result = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", result).strip()


def extract_clean_post_source_text(post: ProcessedPost) -> str:
    """Извлекает чистый текст поста без HTML и мессенджерных хэштегов."""
    raw = (post.rewritten_text or "").strip()
    if post.article_body and len(post.article_body.strip()) > len(raw):
        raw = f"{post.article_title or ''}\n\n{post.article_body.strip()}"
    no_tags = _HTML_TAG_RE.sub("", raw)
    unescaped = html.unescape(no_tags)
    no_hashtags = _HASHTAG_LINE_RE.sub("", unescaped)
    return strip_emojis_and_clean(no_hashtags)


def infer_channel_public_url(
    channel: Channel | None, post_url: str | None, override_url: str | None = None
) -> str:
    """Определяет публичную ссылку на канал MAX для нативного CTA."""
    if override_url and override_url.strip():
        return override_url.strip()
    if post_url and "max.ru/" in post_url:
        parsed = urlparse(post_url)
        parts = [p for p in parsed.path.split("/") if p]
        if parts:
            return f"https://max.ru/{parts[0]}"
    if channel and channel.cross_promote_url:
        return channel.cross_promote_url.strip()
    return DEFAULT_PARAGRAPH_MAX_URL


def compose_full_copy_text(
    lead: str, body_markdown: str, cta: str, *, platform: str
) -> str:
    """Собирает единый чистый текст для прямой вставки в Пикабу или Дзен."""
    _ = platform
    parts = [p.strip() for p in (lead, body_markdown, cta) if p and p.strip()]
    return "\n\n".join(parts)


def _extract_json_object(raw: str) -> dict[str, Any]:
    """Извлекает JSON-объект из ответа LLM (включая возможные ```json блоки)."""
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        msg = "Ответ модели не является JSON-объектом"
        raise ValueError(msg)
    return parsed


def _format_research_snippets(raw_sources: str | None, max_items: int = 4) -> str:
    """Форматирует сохранённые research_sources поста для контекста адаптации."""
    if not raw_sources:
        return "Дополнительные выдержки отсутствуют — опирайся строго на текст поста."
    try:
        items = json.loads(raw_sources)
    except (ValueError, TypeError):
        return "Дополнительные выдержки отсутствуют — опирайся строго на текст поста."
    if not isinstance(items, list) or not items:
        return "Дополнительные выдержки отсутствуют — опирайся строго на текст поста."

    chunks: list[str] = []
    for item in items[:max_items]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        snippet = str(item.get("snippet") or item.get("content") or "").strip()
        if snippet:
            chunks.append(f"- {title}: {snippet[:450]}")
    return "\n".join(chunks) if chunks else "Опирайся строго на текст поста."


def _normalize_platform_payload(
    raw_block: dict[str, Any],
    *,
    platform: str,
    channel_url: str,
    fallback_title: str,
) -> PlatformAdaptationPayload:
    """Очищает поля адаптации от эмодзи и собирает готовый текст копирования."""
    title = strip_markdown_syntax(
        strip_emojis_and_clean(str(raw_block.get("title") or fallback_title))
    )
    lead = strip_markdown_syntax(
        strip_emojis_and_clean(str(raw_block.get("lead") or ""))
    )
    body = strip_markdown_syntax(
        strip_emojis_and_clean(str(raw_block.get("body_markdown") or ""))
    )
    raw_cta = strip_markdown_syntax(
        strip_emojis_and_clean(str(raw_block.get("cta") or ""))
    )
    if channel_url not in raw_cta:
        if platform == "pikabu":
            raw_cta = (
                "Короткие истории об инженерных ошибках и физике привычных вещей "
                f"я собираю в авторском канале «ПАРАГРАФ» в MAX: {channel_url} — "
                "заглядывайте, если любите такой формат."
            )
        else:
            raw_cta = (
                "Ещё больше коротких разборов об устройстве мира без воды — "
                f"в нашем канале «ПАРАГРАФ» в MAX: {channel_url}"
            )
    raw_tags = raw_block.get("tags") or []
    tags: list[str] = []
    if isinstance(raw_tags, list):
        for t in raw_tags[:7]:
            clean_t = strip_emojis_and_clean(str(t)).lstrip("#").strip()
            if clean_t:
                tags.append(clean_t)

    full_text = compose_full_copy_text(lead, body, raw_cta, platform=platform)
    return PlatformAdaptationPayload(
        title=title,
        lead=lead,
        body_markdown=body,
        cta=raw_cta,
        tags=tags,
        full_copy_text=full_text,
    )


def build_adaptation_user_prompt(
    *,
    title: str,
    source_text: str,
    research_context: str,
    channel_url: str,
) -> str:
    """Формирует промпт одновременной адаптации под Пикабу и Яндекс Дзен."""
    return (
        f"ИСХОДНЫЙ ЗАГОЛОВОК: {title}\n\n"
        f"ИСХОДНЫЙ ТЕКСТ ПОСТА:\n{source_text}\n\n"
        f"ПРОВЕРЕННЫЕ ВЫДЕРЖКИ ИЗ ИСТОЧНИКОВ ПОСТА:\n{research_context}\n\n"
        f"ССЫЛКА НА КАНАЛ В MAX: {channel_url}\n\n"
        "ЗАДАЧА: создай две самодостаточные авторские статьи по этому материалу — "
        "отдельно "
        "для Пикабу и отдельно для Яндекс Дзена.\n\n"
        "ОБЩИЕ ПРАВИЛА ЖИВОГО ТЕКСТА (ANTI-AI + СТИЛЬ СЕРГЕЯ МИНАЕВА):\n"
        "- Подача: умный, чуть циничный и ироничный рассказчик в духе Сергея Минаева — "
        "с лёгкой "
        "разговорной небрежностью («спойлер: вообще нет», «казалось бы — красивая "
        "теория, расходимся. "
        "Но кто-то всё-таки посчитал», «ну то есть понимаете масштаб, да?»), без "
        "дешёвого кривляния.\n"
        "- Рваный человеческий ритм (uneven rhythm): чередуй длинные фактурные фразы и "
        "короткие "
        "рубленые реплики на 2–5 слов, делай абзацы разной длины, избегай гладких "
        "школьных связок.\n"
        "- E-E-A-T и честный скепсис: показывай, где красивая легенда, технология или "
        "метод лажают "
        "на практике, какие есть реальные ограничения и слепые пятна.\n"
        "- Retention: каждые 2–3 абзаца двигай микро-интент (новый поворот, цифра, "
        "казус или разрушение мифа).\n"
        "- Запрещены любые ИИ-клише («стоит отметить», «важно понимать», «в "
        "современном "
        "мире», «таким образом» и т.д.).\n"
        "- НИКАКОГО MARKDOWN И ПОДЗАГОЛОВКОВ С РЕШЁТКАМИ: строго запрещены #, ##, ###, "
        "**, *, > и ---. Пиши цельным живым текстом с отбивкой абзацев пустой строкой "
        "и короткими разговорными переходами между смысловыми поворотами.\n\n"
        "ТРЕБОВАНИЯ К ВЕРСИИ ДЛЯ ПИКАБУ (ключ \"pikabu\"):\n"
        "1. Тон: живой авторский разбор ([Моё]) с сухим инженерным/историческим "
        "сарказмом, уважительный "
        "к умному скептичному читателю Пикабу, без пафоса и БЕЗ единого эмодзи.\n"
        "2. title: цепкий человеческий заголовок 45–95 символов с парадоксом или "
        "иронией, без жёлтого кликбейта.\n"
        "3. lead: 1–2 хлёстких предложения — сразу в лоб суть парадокса, косяка или "
        "инцидента.\n"
        "4. body_markdown: 1400–2300 символов ЧИСТОГО текста без Markdown-символов "
        "и без искусственных подзаголовков: строй живой рассказ на 5–7 абзацев разной "
        "длины с короткими переходными репликами. Раскрой механизм и развязку до конца "
        "(на Пикабу минусуют за недосказанность). В конце — небанальный разговорный "
        "вопрос для комментариев.\n"
        "5. cta: скромная однострочная авторская подпись без криков «Срочно "
        "подпишись!», "
        f"органично упоминающая канал «ПАРАГРАФ» в MAX и точную ссылку {channel_url}.\n"
        "6. tags: массив из 4–6 русских тегов в стиле Пикабу (например: [\"Научпоп\", "
        "\"Физика\", ...]).\n\n"
        "ТРЕБОВАНИЯ К ВЕРСИИ ДЛЯ ЯНДЕКС ДЗЕНА / DISCOVER (ключ \"dzen\"):\n"
        "1. Тон: острая авторская колонка / журнальная история уровня Google "
        "Discover и "
        "«ЧТИВА» "
        "с высоким удержанием до последней строки (50–90 секунд чтения), БЕЗ эмодзи и "
        "без дешёвого кликбейта.\n"
        "2. title: сильный заголовок 50–90 символов с живой интригой и характером для "
        "рекомендательной ленты.\n"
        "3. lead: первые 1–2 предложения (до 200 символов), которые видны на "
        "карточке в "
        "ленте и "
        "бьют в любопытство так, чтобы статью открыли.\n"
        "4. body_markdown: 1700–2600 символов ЧИСТОГО текста без Markdown-разметки "
        "(никаких ##, ###, >, **). Веди историю плотным живым потоком с рваным ритмом "
        "абзацев (от короткой едкой строки на 3–6 слов до плотного абзаца на 3–4 "
        "предложения) и естественной семантикой по теме. "
        "В финале — живой вопрос читателям для спора или историй в комментариях.\n"
        "5. cta: аккуратная финальная строка с приглашением читать ежедневные истории "
        "без воды "
        f"в канале «ПАРАГРАФ» в MAX ({channel_url}).\n"
        "6. tags: массив из 4–6 тематических рубрик/тегов.\n\n"
        "ФОРМАТ ОТВЕТА (строго JSON):\n"
        "{\n"
        '  "pikabu": {\n'
        '    "title": "...",\n'
        '    "lead": "...",\n'
        '    "body_markdown": "...",\n'
        '    "cta": "...",\n'
        '    "tags": ["...", "..."]\n'
        "  },\n"
        '  "dzen": {\n'
        '    "title": "...",\n'
        '    "lead": "...",\n'
        '    "body_markdown": "...",\n'
        '    "cta": "...",\n'
        '    "tags": ["...", "..."]\n'
        "  }\n"
        "}"
    )


class ExternalAdaptationService:
    """Оркестратор выбора лучших постов и их адаптации под Пикабу и Дзен."""

    def __init__(
        self,
        session: AsyncSession,
        client: DeepSeekClient | None = None,
    ) -> None:
        self._session = session
        self._client = client or DeepSeekClient()

    async def list_candidates(
        self,
        *,
        channel_id: int | None = None,
        days: int | None = None,
        limit: int = 60,
    ) -> list[DistributionCandidateResponse]:
        """Возвращает лучшие опубликованные статьи, отсортированные по вовлечённости."""
        metric_subq = (
            select(
                PostMetric.processed_post_id.label("pp_id"),
                func.max(PostMetric.views).label("views"),
                func.max(PostMetric.views_24h).label("views_24h"),
                func.max(PostMetric.button_clicks).label("button_clicks"),
                func.max(PostMetric.post_url).label("post_url"),
                func.max(PostMetric.published_at).label("metric_published_at"),
            )
            .where(PostMetric.processed_post_id.isnot(None))
            .group_by(PostMetric.processed_post_id)
            .subquery()
        )

        stmt = (
            select(
                ProcessedPost,
                Channel,
                metric_subq.c.views,
                metric_subq.c.views_24h,
                metric_subq.c.button_clicks,
                metric_subq.c.post_url,
                metric_subq.c.metric_published_at,
            )
            .join(Channel, Channel.id == ProcessedPost.channel_id)
            .outerjoin(metric_subq, metric_subq.c.pp_id == ProcessedPost.id)
            .where(
                ProcessedPost.status == PostStatus.PUBLISHED.value,
                func.length(ProcessedPost.rewritten_text) >= 500,
            )
        )
        if channel_id is not None:
            stmt = stmt.where(ProcessedPost.channel_id == channel_id)
        if days is not None:
            since = datetime.now(UTC) - timedelta(days=days)
            pub_col = func.coalesce(
                ProcessedPost.published_at,
                metric_subq.c.metric_published_at,
                ProcessedPost.created_at,
            )
            stmt = stmt.where(pub_col >= since)

        score_expr = (
            func.coalesce(metric_subq.c.views, 0) * 1.0
            + func.coalesce(metric_subq.c.button_clicks, 0) * 6.0
        )
        stmt = stmt.order_by(
            desc(score_expr), desc(ProcessedPost.published_at), desc(ProcessedPost.id)
        ).limit(limit)

        rows = (await self._session.execute(stmt)).all()
        candidates: list[DistributionCandidateResponse] = []
        for (
            post,
            channel,
            views,
            views_24h,
            button_clicks,
            post_url,
            metric_pub_at,
        ) in rows:
            candidates.append(
                self._row_to_candidate(
                    post=post,
                    channel=channel,
                    views=int(views or 0),
                    views_24h=int(views_24h) if views_24h is not None else None,
                    button_clicks=int(button_clicks or 0),
                    post_url=post_url,
                    published_at=post.published_at or metric_pub_at,
                )
            )
        return candidates

    async def get_candidate(self, post_id: int) -> DistributionCandidateResponse:
        """Возвращает одного кандидата с текущими адаптациями и метриками."""
        post, channel, metrics = await self._load_post_bundle(post_id)
        return self._row_to_candidate(
            post=post,
            channel=channel,
            views=metrics["views"],
            views_24h=metrics["views_24h"],
            button_clicks=metrics["button_clicks"],
            post_url=metrics["post_url"],
            published_at=post.published_at or metrics["published_at"],
        )

    async def adapt_post(
        self,
        post_id: int,
        *,
        force: bool = False,
        channel_url: str | None = None,
    ) -> DistributionCandidateResponse:
        """Генерирует (или отдаёт из кэша) адаптации поста под Пикабу и Дзен."""
        post, channel, metrics = await self._load_post_bundle(post_id)
        meta = parse_article_meta(post.article_meta)

        if meta.external_adaptations and not force:
            try:
                PostExternalAdaptations.model_validate(meta.external_adaptations)
                return self._row_to_candidate(
                    post=post,
                    channel=channel,
                    views=metrics["views"],
                    views_24h=metrics["views_24h"],
                    button_clicks=metrics["button_clicks"],
                    post_url=metrics["post_url"],
                    published_at=post.published_at or metrics["published_at"],
                )
            except Exception:  # noqa: BLE001
                pass

        resolved_url = infer_channel_public_url(
            channel, metrics["post_url"], override_url=channel_url
        )
        clean_source = extract_clean_post_source_text(post)
        clean_title = strip_emojis_and_clean(
            post.article_title or clean_source.splitlines()[0][:120]
        )
        research_ctx = _format_research_snippets(post.research_sources)

        user_prompt = build_adaptation_user_prompt(
            title=clean_title,
            source_text=clean_source,
            research_context=research_ctx,
            channel_url=resolved_url,
        )
        settings = get_settings()
        raw_response = await self._client.chat_completion(
            system_prompt=_ADAPTATION_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=24000,
            temperature=0.65,
            model=settings.deepseek_model,
            json_mode=True,
        )
        parsed = _extract_json_object(raw_response)

        prev_pikabu_pub = False
        prev_pikabu_at: str | None = None
        prev_dzen_pub = False
        prev_dzen_at: str | None = None
        if isinstance(meta.external_adaptations, dict):
            pk_prev = meta.external_adaptations.get("pikabu")
            if isinstance(pk_prev, dict):
                prev_pikabu_pub = bool(pk_prev.get("published"))
                prev_pikabu_at = pk_prev.get("published_at")
            dz_prev = meta.external_adaptations.get("dzen")
            if isinstance(dz_prev, dict):
                prev_dzen_pub = bool(dz_prev.get("published"))
                prev_dzen_at = dz_prev.get("published_at")

        pikabu_payload = _normalize_platform_payload(
            parsed.get("pikabu") if isinstance(parsed.get("pikabu"), dict) else {},
            platform="pikabu",
            channel_url=resolved_url,
            fallback_title=clean_title,
        ).model_copy(
            update={"published": prev_pikabu_pub, "published_at": prev_pikabu_at}
        )
        dzen_payload = _normalize_platform_payload(
            parsed.get("dzen") if isinstance(parsed.get("dzen"), dict) else {},
            platform="dzen",
            channel_url=resolved_url,
            fallback_title=clean_title,
        ).model_copy(
            update={"published": prev_dzen_pub, "published_at": prev_dzen_at}
        )
        bundle = PostExternalAdaptations(
            channel_url=resolved_url,
            generated_at=datetime.now(UTC).isoformat(),
            pikabu=pikabu_payload,
            dzen=dzen_payload,
        )

        meta.external_adaptations = bundle.model_dump()
        post.article_meta = serialize_article_meta(meta)
        await self._session.commit()

        return self._row_to_candidate(
            post=post,
            channel=channel,
            views=metrics["views"],
            views_24h=metrics["views_24h"],
            button_clicks=metrics["button_clicks"],
            post_url=metrics["post_url"],
            published_at=post.published_at or metrics["published_at"],
        )

    async def save_adaptations(
        self,
        post_id: int,
        request: SaveAdaptationsRequest,
    ) -> DistributionCandidateResponse:
        """Сохраняет отредактированные пользователем тексты Пикабу и Дзена."""
        post, channel, metrics = await self._load_post_bundle(post_id)
        meta = parse_article_meta(post.article_meta)

        pikabu = request.pikabu.model_copy(
            update={
                "full_copy_text": compose_full_copy_text(
                    request.pikabu.lead,
                    request.pikabu.body_markdown,
                    request.pikabu.cta,
                    platform="pikabu",
                )
            }
        )
        dzen = request.dzen.model_copy(
            update={
                "full_copy_text": compose_full_copy_text(
                    request.dzen.lead,
                    request.dzen.body_markdown,
                    request.dzen.cta,
                    platform="dzen",
                )
            }
        )
        bundle = PostExternalAdaptations(
            channel_url=request.channel_url.strip() or DEFAULT_PARAGRAPH_MAX_URL,
            generated_at=datetime.now(UTC).isoformat(),
            pikabu=pikabu,
            dzen=dzen,
        )
        meta.external_adaptations = bundle.model_dump()
        post.article_meta = serialize_article_meta(meta)
        await self._session.commit()

        return self._row_to_candidate(
            post=post,
            channel=channel,
            views=metrics["views"],
            views_24h=metrics["views_24h"],
            button_clicks=metrics["button_clicks"],
            post_url=metrics["post_url"],
            published_at=post.published_at or metrics["published_at"],
        )

    async def set_platform_published(
        self,
        post_id: int,
        *,
        platform: str,
        published: bool,
    ) -> DistributionCandidateResponse:
        """Переключает статус «Выложено на Пикабу / в Дзен» для поста."""
        if platform not in ("pikabu", "dzen"):
            msg = f"Unsupported platform: {platform}"
            raise ValueError(msg)

        post, channel, metrics = await self._load_post_bundle(post_id)
        meta = parse_article_meta(post.article_meta)
        if not isinstance(meta.external_adaptations, dict):
            msg = "Сначала сгенерируйте адаптацию для этого поста"
            raise ValueError(msg)

        bundle = PostExternalAdaptations.model_validate(meta.external_adaptations)
        now_iso = datetime.now(UTC).isoformat() if published else None
        if platform == "pikabu":
            bundle = bundle.model_copy(
                update={
                    "pikabu": bundle.pikabu.model_copy(
                        update={"published": published, "published_at": now_iso}
                    )
                }
            )
        else:
            bundle = bundle.model_copy(
                update={
                    "dzen": bundle.dzen.model_copy(
                        update={"published": published, "published_at": now_iso}
                    )
                }
            )

        meta.external_adaptations = bundle.model_dump()
        post.article_meta = serialize_article_meta(meta)
        await self._session.commit()

        return self._row_to_candidate(
            post=post,
            channel=channel,
            views=metrics["views"],
            views_24h=metrics["views_24h"],
            button_clicks=metrics["button_clicks"],
            post_url=metrics["post_url"],
            published_at=post.published_at or metrics["published_at"],
        )

    async def _load_post_bundle(
        self, post_id: int
    ) -> tuple[ProcessedPost, Channel, dict[str, Any]]:
        stmt = (
            select(ProcessedPost, Channel)
            .join(Channel, Channel.id == ProcessedPost.channel_id)
            .where(ProcessedPost.id == post_id)
        )
        row = (await self._session.execute(stmt)).first()
        if row is None:
            msg = f"Post {post_id} not found"
            raise ValueError(msg)
        post, channel = row

        m_stmt = (
            select(
                func.max(PostMetric.views),
                func.max(PostMetric.views_24h),
                func.max(PostMetric.button_clicks),
                func.max(PostMetric.post_url),
                func.max(PostMetric.published_at),
            )
            .where(PostMetric.processed_post_id == post_id)
        )
        m_row = (await self._session.execute(m_stmt)).first()
        views, views_24h, button_clicks, post_url, m_pub = (
            m_row if m_row else (0, None, 0, None, None)
        )
        return (
            post,
            channel,
            {
                "views": int(views or 0),
                "views_24h": int(views_24h) if views_24h is not None else None,
                "button_clicks": int(button_clicks or 0),
                "post_url": post_url,
                "published_at": m_pub,
            },
        )

    def _row_to_candidate(
        self,
        *,
        post: ProcessedPost,
        channel: Channel,
        views: int,
        views_24h: int | None,
        button_clicks: int,
        post_url: str | None,
        published_at: datetime | None,
    ) -> DistributionCandidateResponse:
        meta = parse_article_meta(post.article_meta)
        clean_src = extract_clean_post_source_text(post)
        fallback_title = (
            clean_src.splitlines()[0][:120] if clean_src else f"Пост #{post.id}"
        )
        title = strip_emojis_and_clean(post.article_title or fallback_title)
        adaptations: PostExternalAdaptations | None = None
        if meta.external_adaptations:
            try:
                adaptations = PostExternalAdaptations.model_validate(
                    meta.external_adaptations
                )
            except Exception:  # noqa: BLE001
                adaptations = None

        viral_score = round(views * 1.0 + button_clicks * 6.0, 1)
        return DistributionCandidateResponse(
            post_id=post.id,
            channel_id=channel.id,
            channel_name=channel.name,
            title=title,
            category=meta.category or "article",
            published_at=published_at,
            post_url=post_url,
            cover_url=public_media_url(post.generated_image_url),
            views=views,
            views_24h=views_24h,
            button_clicks=button_clicks,
            viral_score=viral_score,
            source_excerpt=clean_src[:360],
            has_adaptations=adaptations is not None,
            pikabu_published=bool(adaptations and adaptations.pikabu.published),
            dzen_published=bool(adaptations and adaptations.dzen.published),
            adaptations=adaptations,
        )
