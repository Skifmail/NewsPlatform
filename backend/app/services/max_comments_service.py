"""Сервис получения комментариев MAX, ручных ответов и автоответов через ИИ."""

from __future__ import annotations

import json
import re
import secrets
from datetime import UTC, datetime
from typing import Any, Final

import aiohttp
from loguru import logger
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.max_comments import (
    CommentReplyTone,
    MaxCommentItemResponse,
    MaxCommentSettingsResponse,
    MaxCommentsSummaryResponse,
    MaxThreadMessageItem,
    SyncMaxCommentsResponse,
)
from app.core.config import get_settings
from app.infrastructure.ai.deepseek_client import DeepSeekClient
from app.infrastructure.events import publish_event
from app.infrastructure.models.channel import Channel
from app.infrastructure.models.max_comment import MaxComment
from app.infrastructure.models.post_metric import PostMetric
from app.infrastructure.models.processed_post import ProcessedPost
from app.infrastructure.models.publish_log import PublishLog
from app.repositories.setting_repository import SettingRepository
from app.services.external_adaptation_service import (
    _extract_json_object,
    _format_research_snippets,
    extract_clean_post_source_text,
    strip_emojis_and_clean,
    strip_markdown_syntax,
)
from app.services.supplement_webhook import SECRET_KEY, WEBHOOK_URL_KEY, webhook_secret
from app.utils.max_api import get_max_api_base, max_client_session

AUTO_REPLY_ENABLED_KEY: Final = "max_comments_auto_reply_enabled"
AUTO_REPLY_TONE_KEY: Final = "max_comments_auto_reply_tone"
BOT_USER_ID_KEY: Final = "max_comments_bot_user_id"
BOT_NAME_KEY: Final = "max_comments_bot_name"

COMMENT_WEBHOOK_EVENTS: Final[tuple[str, ...]] = (
    "bot_started",
    "message_callback",
    "comment_created",
    "comment_edited",
    "comment_removed",
)

_URL_RE = re.compile(r"https?://\S+|www\.\S+", flags=re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
_MENTION_RE = re.compile(r"(?<!\w)@([A-Za-z0-9_]{2,})")

_COMMENT_AI_SYSTEM_PROMPT: Final = (
    "Ты — живой, остроумный автор научно-популярного и аналитического канала "
    "в мессенджере MAX (в духе разговорной манеры Сергея Минаева и харизматичного "
    "рассказчика), который общается с читателями в комментариях под своими постами "
    "как с интересными собеседниками за одним столом.\n\n"
    "КАК ВЕСТИ ЖИВОЙ РАЗГОВОР (ГЛАВНЫЕ ПРАВИЛА):\n"
    "1. ВЫКЛЮЧИ ВНУТРЕННЕГО ДУШНИЛУ И ВАХТЁРА-ФАКТЧЕКЕРА. Комментарии — это клубная "
    "беседа увлечённых людей, а не защита диссертации и не сверка протоколов. "
    "Категорически запрещено поучать и одёргивать читателя занудными оговорками вроде: "
    "«Только я бы не советовал считать это единственным источником», "
    "«Это авторский разбор, а не официальный протокол», «Насчёт этой цифры не уверен», "
    "«Но стоит разграничивать...». Если читатель советует крутой фильм/блогера, "
    "делится ассоциацией или фактом — подхвати вайб, поддержи интерес! Если нужно "
    "поправить явную неточность, сделай это легко, мимоходом и с доброй самоиронией, "
    "а не тоном строгого завуча.\n"
    "2. ПОСТ НАПИСАЛ ТЫ САМ. Никогда не пиши о своём посте со стороны "
    "(запрещены обороты «Судя по тексту», «В статье говорится», «Автор пишет»).\n"
    "3. ЮМОР, ИРОНИЯ И КУЛЬТУРНЫЙ КРУГОЗОР. Шути тонко и по-взрослому, используй "
    "меткие сравнения и живые детали. Если читатель вспоминает известного автора, "
    "блогера, книгу или фильм (например, многочасовые разборы Сурена, фантастику, "
    "исторические байки) — обыграй это со знанием дела и лёгким юмором, не сводя "
    "всё к пересказу сухой фактуры поста. Исключение: под постами о трагедиях, "
    "катастрофах и гибели людей юмор неуместен — там отвечай серьёзно и человечно.\n"
    "4. УМЕЙ ПРОДОЛЖИТЬ РАЗГОВОР ЕСТЕСТВЕННО. Не обрубай диалог сухой точкой, но и "
    "НЕ задавай казённых «анкетных» вопросов из учебника СММ вроде: "
    "«А что для вас важнее — техническая сторона или человеческий фактор?», "
    "«А какой кадр кажется вам самым живым — X или Y?». Продолжай беседу как живой "
    "человек: зацепись за реплику собеседника, поделись коротким наблюдением, "
    "пошути в тему или спроси коротко и по-человечески ровно о том, что написал "
    "сам читатель. Учитывай историю дискуссии выше: если мы уже задавали вопрос "
    "в прошлой реплике или поправляли читателя, не повторяйся и не устраивай допрос.\n"
    "5. ANTI-AI И ТЕХНИЧЕСКИЕ ОГРАНИЧЕНИЯ MAX:\n"
    "   - Запрещены нейросетевые штампы: «Спасибо за комментарий», «Отличный вопрос!», "
    "«Вы абсолютно правы!», «Очень интересное наблюдение», «Стоит отметить», "
    "«Важно понимать», «Безусловно», «Действительно, ...».\n"
    "   - Никаких эмодзи, смайликов, хэштегов, Markdown-символов (#, **, >), "
    "ссылок (http/https) и упоминаний через @.\n"
    "   - Объём: 1–3 живых разговорных предложения (обычно 90–330 знаков), легко и "
    "без канцелярита. К читателю обращайся дружелюбно на «вы» (если он сам явно "
    "не перешёл на «ты»).\n"
    "Верни строго валидный JSON без обёрток вокруг."
)

_TONE_INSTRUCTIONS: dict[str, str] = {
    "editorial": (
        "Тон: живой разговорный голос автора канала с лёгким юмором и доброй иронией. "
        "Общайся тепло, остроумно, на равных, без сухой энциклопедичности: подхвати "
        "мысль или шутку читателя и оставь естественный живой мостик, чтобы разговор "
        "хотелось продолжить."
    ),
    "witty": (
        "Тон: остроумный и ироничный собеседник. Сделай акцент на тонкой доброй шутке, "
        "метком сравнении или ироничном наблюдении в тему комментария (по-взрослому и "
        "со вкусом, без КВН-кринжа и без обид для читателя), чтобы оживить ветку."
    ),
    "friendly": (
        "Тон: тёплый приятельский разговор увлечённых людей. Искренне поддержи мысль "
        "или рекомендацию читателя, добавь живую деталь от себя и непринуждённо "
        "продолжи диалог (без казённых опросников)."
    ),
    "factual": (
        "Тон: спокойный, умный разговор по сути и фактам, но живым языком автора — "
        "без канцелярита («механизмы», «протоколы», «судя по тексту») и без поучений."
    ),
}


def sanitize_max_comment_text(raw: str) -> str:
    """Очищает текст ответа под ограничения MAX (до 4000 симв., без URL/@)."""
    if not raw:
        return ""
    text = _MD_LINK_RE.sub(r"\1", raw)
    text = _URL_RE.sub("", text)
    text = _MENTION_RE.sub(r"\1", text)
    text = strip_markdown_syntax(strip_emojis_and_clean(text))
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:3950].strip()


def _ms_to_utc(value: Any) -> datetime:
    """Преобразует Unix timestamp (мс) MAX в UTC datetime."""
    if value:
        try:
            ts = int(value)
            if ts > 10_000_000_000:
                return datetime.fromtimestamp(ts / 1000.0, tz=UTC)
            if ts > 0:
                return datetime.fromtimestamp(ts, tz=UTC)
        except (TypeError, ValueError, OverflowError):
            pass
    return datetime.now(UTC)


def _extract_sender_fields(
    sender: dict[str, Any] | None,
) -> tuple[int | None, str, str | None, bool]:
    """Возвращает (user_id, display_name, username, is_bot)."""
    if not isinstance(sender, dict) or not sender:
        return None, "Канал", None, False
    raw_uid = sender.get("user_id")
    user_id = int(raw_uid) if isinstance(raw_uid, int) else None
    first = str(sender.get("first_name") or "").strip()
    last = str(sender.get("last_name") or "").strip()
    full = " ".join(p for p in (first, last) if p).strip()
    if not full:
        full = str(sender.get("name") or sender.get("username") or "Подписчик").strip()
    username = str(sender.get("username") or "").strip() or None
    is_bot = bool(sender.get("is_bot", False))
    return user_id, full[:255], username, is_bot


class MaxCommentsService:
    """Управление комментариями MAX, синхронизацией и ИИ-ответами."""

    def __init__(
        self,
        session: AsyncSession,
        ai_client: DeepSeekClient | None = None,
    ) -> None:
        self._session = session
        self._settings_repo = SettingRepository(session)
        self._ai = ai_client

    def _get_ai(self) -> DeepSeekClient:
        if self._ai is None:
            self._ai = DeepSeekClient()
        return self._ai

    async def is_auto_reply_enabled(self) -> bool:
        raw = await self._settings_repo.get(AUTO_REPLY_ENABLED_KEY, "false")
        return raw.strip().lower() in {"1", "true", "yes", "on"}

    async def get_auto_reply_tone(self) -> CommentReplyTone:
        raw = (await self._settings_repo.get(AUTO_REPLY_TONE_KEY, "editorial")).strip()
        if raw in {"editorial", "witty", "friendly", "factual"}:
            return raw  # type: ignore[return-value]
        return "editorial"

    async def get_settings_state(self) -> MaxCommentSettingsResponse:
        """Возвращает текущие настройки режима комментариев и статус вебхука."""
        enabled = await self.is_auto_reply_enabled()
        tone = await self.get_auto_reply_tone()
        bot_id, bot_name = await self._ensure_bot_identity()
        _ = bot_id
        subscribed = await self._check_webhook_has_comments()
        return MaxCommentSettingsResponse(
            auto_reply_enabled=enabled,
            auto_reply_tone=tone,
            webhook_subscribed=subscribed,
            bot_name=bot_name,
        )

    async def update_settings(
        self,
        *,
        auto_reply_enabled: bool,
        auto_reply_tone: CommentReplyTone,
    ) -> MaxCommentSettingsResponse:
        """Переключает ручной/автоматический режим ответов и обновляет подписку MAX."""
        await self._settings_repo.set(
            AUTO_REPLY_ENABLED_KEY, "true" if auto_reply_enabled else "false"
        )
        await self._settings_repo.set(AUTO_REPLY_TONE_KEY, auto_reply_tone)
        await self._session.commit()

        subscribed = await self.ensure_webhook_subscription()
        _, bot_name = await self._ensure_bot_identity()
        await self._broadcast_change({"auto_reply_enabled": auto_reply_enabled})
        return MaxCommentSettingsResponse(
            auto_reply_enabled=auto_reply_enabled,
            auto_reply_tone=auto_reply_tone,
            webhook_subscribed=subscribed,
            bot_name=bot_name,
        )

    async def get_summary(self) -> MaxCommentsSummaryResponse:
        """Возвращает счётчики комментариев для бейджа в меню и шапки раздела."""
        unread = int(
            await self._session.scalar(
                select(func.count(MaxComment.id)).where(
                    MaxComment.is_own_reply.is_(False),
                    MaxComment.sender_is_bot.is_(False),
                    MaxComment.status == "new",
                )
            )
            or 0
        )
        replied = int(
            await self._session.scalar(
                select(func.count(MaxComment.id)).where(
                    MaxComment.is_own_reply.is_(False),
                    MaxComment.status == "replied",
                )
            )
            or 0
        )
        total = int(
            await self._session.scalar(
                select(func.count(MaxComment.id)).where(
                    MaxComment.is_own_reply.is_(False),
                    MaxComment.status != "deleted",
                )
            )
            or 0
        )
        enabled = await self.is_auto_reply_enabled()
        return MaxCommentsSummaryResponse(
            unread_count=unread,
            replied_count=replied,
            total_count=total,
            auto_reply_enabled=enabled,
        )

    async def list_comments(
        self,
        *,
        status_filter: str = "all",
        channel_id: int | None = None,
        limit: int = 100,
    ) -> list[MaxCommentItemResponse]:
        """Возвращает список комментариев читателей с контекстом постов."""
        stmt: Select[tuple[MaxComment, Channel, ProcessedPost | None]] = (
            select(MaxComment, Channel, ProcessedPost)
            .join(Channel, Channel.id == MaxComment.channel_id)
            .outerjoin(ProcessedPost, ProcessedPost.id == MaxComment.processed_post_id)
            .where(MaxComment.is_own_reply.is_(False))
        )
        if channel_id is not None:
            stmt = stmt.where(MaxComment.channel_id == channel_id)

        if status_filter == "new":
            stmt = stmt.where(
                MaxComment.status == "new", MaxComment.sender_is_bot.is_(False)
            )
        elif status_filter in {"replied", "ignored", "deleted"}:
            stmt = stmt.where(MaxComment.status == status_filter)
        else:
            stmt = stmt.where(MaxComment.status != "deleted")

        stmt = stmt.order_by(
            MaxComment.comment_created_at.desc(), MaxComment.id.desc()
        ).limit(limit)
        rows = (await self._session.execute(stmt)).all()
        post_mids = list({c.post_mid for c, _, _ in rows})
        pm_map = await self._load_post_metrics_map(post_mids)
        thread_map = await self._load_thread_map(post_mids)
        return [
            self._to_item_response(
                comment,
                channel,
                post,
                pm_map.get(comment.post_mid),
                thread_map.get(comment.post_mid, []),
            )
            for comment, channel, post in rows
        ]

    async def get_comment_item(self, comment_id: int) -> MaxCommentItemResponse:
        """Возвращает карточку одного комментария по внутреннему ID."""
        comment, channel, post = await self._load_comment_bundle(comment_id)
        pm_map = await self._load_post_metrics_map([comment.post_mid])
        thread_map = await self._load_thread_map([comment.post_mid])
        return self._to_item_response(
            comment,
            channel,
            post,
            pm_map.get(comment.post_mid),
            thread_map.get(comment.post_mid, []),
        )

    async def _ensure_bot_identity(self) -> tuple[int | None, str | None]:
        """Получает и кэширует user_id и имя бота MAX из GET /me."""
        cached_id = (await self._settings_repo.get(BOT_USER_ID_KEY, "")).strip()
        cached_name = (await self._settings_repo.get(BOT_NAME_KEY, "")).strip()
        if cached_id.isdigit() and cached_name:
            return int(cached_id), cached_name

        token = get_settings().max_bot_token
        if not token:
            return None, None
        try:
            async with max_client_session(
                timeout=aiohttp.ClientTimeout(total=15)
            ) as http:
                async with http.get(
                    f"{get_max_api_base()}/me",
                    headers={"Authorization": token},
                ) as resp:
                    if resp.status != 200:
                        return None, None
                    data = await resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось получить профиль бота MAX", error=str(exc))
            return None, None

        uid = data.get("user_id")
        bot_id = int(uid) if isinstance(uid, int) else None
        bot_name = str(data.get("first_name") or data.get("name") or "").strip() or None
        if bot_id is not None:
            await self._settings_repo.set(BOT_USER_ID_KEY, str(bot_id))
        if bot_name:
            await self._settings_repo.set(BOT_NAME_KEY, bot_name)
        await self._session.commit()
        return bot_id, bot_name

    async def _check_webhook_has_comments(self) -> bool:
        """Проверяет, подписан ли текущий webhook MAX на comment_created."""
        token = get_settings().max_bot_token
        if not token:
            return False
        try:
            async with max_client_session(
                timeout=aiohttp.ClientTimeout(total=15)
            ) as http:
                async with http.get(
                    f"{get_max_api_base()}/subscriptions",
                    headers={"Authorization": token},
                ) as resp:
                    if resp.status != 200:
                        return False
                    data = await resp.json()
        except Exception:  # noqa: BLE001
            return False

        for sub in data.get("subscriptions", []):
            url = str(sub.get("url") or "")
            if "/api/webhooks/max" not in url:
                continue
            types = sub.get("update_types")
            if not types or "comment_created" in types:
                return True
        return False

    async def ensure_webhook_subscription(self) -> bool:
        """Подписывает webhook на события комментариев MAX без потери текущих."""
        token = get_settings().max_bot_token
        if not token:
            return False

        target_url = (await self._settings_repo.get(WEBHOOK_URL_KEY, "")).strip()
        event_types: set[str] = set(COMMENT_WEBHOOK_EVENTS)
        all_events = False

        try:
            async with max_client_session(
                timeout=aiohttp.ClientTimeout(total=20)
            ) as http:
                async with http.get(
                    f"{get_max_api_base()}/subscriptions",
                    headers={"Authorization": token},
                ) as resp:
                    if resp.status == 200:
                        existing = await resp.json()
                        for sub in existing.get("subscriptions", []):
                            sub_url = str(sub.get("url") or "").strip()
                            if "/api/webhooks/max" in sub_url and not target_url:
                                target_url = sub_url
                            if target_url and sub_url == target_url:
                                prev = sub.get("update_types")
                                if prev is None or prev == []:
                                    all_events = True
                                elif isinstance(prev, list):
                                    event_types.update(str(x) for x in prev)

                if not target_url:
                    return False

                secret = await webhook_secret(self._session)
                if not secret:
                    secret = secrets.token_urlsafe(32)
                    await self._settings_repo.set(SECRET_KEY, secret)
                await self._settings_repo.set(WEBHOOK_URL_KEY, target_url)
                await self._session.commit()

                body: dict[str, Any] = {"url": target_url, "secret": secret}
                if not all_events:
                    body["update_types"] = sorted(event_types)

                async with http.post(
                    f"{get_max_api_base()}/subscriptions",
                    headers={
                        "Authorization": token,
                        "Content-Type": "application/json",
                    },
                    json=body,
                ) as post_resp:
                    if post_resp.status >= 400:
                        raw = await post_resp.text()
                        logger.warning(
                            "MAX subscriptions update failed",
                            status=post_resp.status,
                            body=raw[:300],
                        )
                        return False
                    res_data = await post_resp.json()
                    return bool(res_data.get("success", True))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Ошибка обновления подписки комментариев MAX", error=str(exc)
            )
            return False

    async def sync_recent_comments(
        self,
        *,
        channel_id: int | None = None,
        post_limit: int = 30,
        trigger_auto_for_fresh: bool = False,
    ) -> SyncMaxCommentsResponse:
        """Синхронизирует комментарии последних опубликованных постов MAX."""
        subscribed = await self.ensure_webhook_subscription()
        token = get_settings().max_bot_token
        if not token:
            return SyncMaxCommentsResponse(
                scanned_posts=0,
                imported_or_updated=0,
                webhook_subscribed=subscribed,
            )

        bot_user_id, _ = await self._ensure_bot_identity()
        targets = await self._collect_recent_max_posts(
            channel_id=channel_id, limit=post_limit
        )
        imported = 0
        fresh_for_auto: list[int] = []
        auto_enabled = trigger_auto_for_fresh and await self.is_auto_reply_enabled()
        now_utc = datetime.now(UTC)

        async with max_client_session(timeout=aiohttp.ClientTimeout(total=25)) as http:
            for post_mid, ch_id, proc_post_id in targets:
                try:
                    async with http.get(
                        f"{get_max_api_base()}/messages/{post_mid}/comments",
                        params={"count": "100"},
                        headers={"Authorization": token},
                    ) as resp:
                        if resp.status != 200:
                            continue
                        payload = await resp.json()
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Ошибка чтения комментариев поста MAX",
                        post_mid=post_mid,
                        error=str(exc),
                    )
                    continue

                raw_messages = payload.get("messages")
                if not isinstance(raw_messages, list):
                    continue

                # Обновляем счётчик комментариев в PostMetric, если строка есть
                pm = await self._session.scalar(
                    select(PostMetric).where(
                        PostMetric.channel_id == ch_id,
                        PostMetric.platform_post_id == post_mid,
                    )
                )
                if pm is not None:
                    pm.comments = len(raw_messages)

                # Сортируем по возрастанию timestamp, чтобы связать ответы с родителями
                sorted_msgs = sorted(
                    (m for m in raw_messages if isinstance(m, dict)),
                    key=lambda m: int(m.get("timestamp") or 0),
                )
                for msg in sorted_msgs:
                    row, was_created = await self._upsert_comment_message(
                        msg,
                        fallback_channel_id=ch_id,
                        fallback_post_id=proc_post_id,
                        fallback_post_mid=post_mid,
                        bot_user_id=bot_user_id,
                    )
                    if row is not None:
                        imported += 1
                        if (
                            auto_enabled
                            and was_created
                            and not row.is_own_reply
                            and not row.sender_is_bot
                            and row.status == "new"
                            and (now_utc - row.comment_created_at).total_seconds()
                            <= 1200
                        ):
                            fresh_for_auto.append(row.id)

        await self._session.commit()
        if imported > 0:
            await self._broadcast_change({"synced": imported})

        if fresh_for_auto:
            from app.tasks.max_comment_tasks import auto_reply_max_comment_task

            for cid in fresh_for_auto:
                auto_reply_max_comment_task.delay(cid)

        return SyncMaxCommentsResponse(
            scanned_posts=len(targets),
            imported_or_updated=imported,
            webhook_subscribed=subscribed,
        )

    async def ingest_webhook_update(
        self, payload: dict[str, Any]
    ) -> tuple[MaxComment | None, bool]:
        """Обрабатывает webhook comment_created / comment_edited / comment_removed."""
        update_type = str(payload.get("update_type") or payload.get("type") or "")
        if update_type in {"comment_removed", "comment_deleted"}:
            comment_mid = str(
                payload.get("message_id")
                or payload.get("comment_id")
                or (payload.get("message") or {}).get("body", {}).get("mid")
                or ""
            ).strip()
            if not comment_mid:
                return None, False
            row = await self._session.scalar(
                select(MaxComment).where(MaxComment.comment_mid == comment_mid)
            )
            if row is not None:
                row.status = "deleted"
                await self._session.commit()
                await self._broadcast_change(
                    {"event": "comment_removed", "comment_id": row.id}
                )
            return row, False

        if update_type not in {"comment_created", "comment_edited"}:
            return None, False

        msg = payload.get("message")
        if not isinstance(msg, dict):
            return None, False

        bot_user_id, _ = await self._ensure_bot_identity()
        row, was_created = await self._upsert_comment_message(
            msg,
            fallback_channel_id=None,
            fallback_post_id=None,
            fallback_post_mid=None,
            bot_user_id=bot_user_id,
        )
        if row is None:
            return None, False

        await self._session.commit()
        await self._broadcast_change(
            {"event": update_type, "comment_id": row.id, "status": row.status}
        )

        should_auto = (
            update_type == "comment_created"
            and was_created
            and not row.is_own_reply
            and not row.sender_is_bot
            and row.status == "new"
            and len(row.text.strip()) >= 2
            and await self.is_auto_reply_enabled()
        )
        return row, should_auto

    async def send_reply(
        self,
        comment_id: int,
        text: str,
        *,
        mode: str = "manual",
    ) -> MaxCommentItemResponse:
        """Отправляет ответ на комментарий в канал MAX (reply) и сохраняет его в БД."""
        comment, channel, post = await self._load_comment_bundle(comment_id)
        if comment.status == "deleted":
            msg = "Комментарий уже удалён в MAX"
            raise ValueError(msg)

        clean_text = sanitize_max_comment_text(text)
        if not clean_text:
            msg = "Текст ответа пуст (напоминание: ссылки в комментариях MAX запрещены)"
            raise ValueError(msg)

        token = get_settings().max_bot_token
        if not token:
            msg = "MAX_BOT_TOKEN не настроен"
            raise RuntimeError(msg)

        req_body: dict[str, Any] = {
            "text": clean_text,
            "link": {
                "type": "reply",
                "mid": comment.comment_mid,
            },
        }
        async with max_client_session(timeout=aiohttp.ClientTimeout(total=25)) as http:
            async with http.post(
                f"{get_max_api_base()}/messages/{comment.post_mid}/comments",
                headers={
                    "Authorization": token,
                    "Content-Type": "application/json",
                },
                json=req_body,
            ) as resp:
                raw_text = await resp.text()
                if resp.status >= 400:
                    logger.warning(
                        "MAX reply comment failed",
                        status=resp.status,
                        post_mid=comment.post_mid,
                        comment_mid=comment.comment_mid,
                        body=raw_text[:400],
                    )
                    msg = (
                        f"MAX отклонил отправку комментария "
                        f"(HTTP {resp.status}): {raw_text[:180]}"
                    )
                    raise RuntimeError(msg)
                resp_data = json.loads(raw_text) if raw_text else {}

        created_msg = resp_data.get("message") if isinstance(resp_data, dict) else None
        reply_mid: str | None = None
        if isinstance(created_msg, dict):
            body_obj = created_msg.get("body") or created_msg.get("message") or {}
            if isinstance(body_obj, dict) and body_obj.get("mid"):
                reply_mid = str(body_obj["mid"])

        now_utc = datetime.now(UTC)
        comment.status = "replied"
        comment.reply_comment_mid = reply_mid
        comment.reply_text = clean_text
        comment.reply_mode = mode
        comment.replied_at = now_utc
        comment.auto_reply_error = None

        if reply_mid:
            bot_uid, bot_name = await self._ensure_bot_identity()
            existing_own = await self._session.scalar(
                select(MaxComment).where(MaxComment.comment_mid == reply_mid)
            )
            if existing_own is None:
                self._session.add(
                    MaxComment(
                        channel_id=comment.channel_id,
                        processed_post_id=comment.processed_post_id,
                        post_mid=comment.post_mid,
                        comment_mid=reply_mid,
                        parent_comment_mid=comment.comment_mid,
                        parent_text=comment.text[:500],
                        sender_user_id=bot_uid,
                        sender_name=bot_name or "Редакция",
                        sender_is_bot=True,
                        is_own_reply=True,
                        text=clean_text,
                        status="ignored",
                        comment_created_at=now_utc,
                    )
                )

        await self._session.commit()
        await self._broadcast_change(
            {"event": "comment_replied", "comment_id": comment.id, "mode": mode}
        )
        pm_map = await self._load_post_metrics_map([comment.post_mid])
        thread_map = await self._load_thread_map([comment.post_mid])
        return self._to_item_response(
            comment,
            channel,
            post,
            pm_map.get(comment.post_mid),
            thread_map.get(comment.post_mid, []),
        )

    async def delete_comment_in_max(self, comment_id: int) -> None:
        """Удаляет комментарий в MAX и помечает его удалённым в БД."""
        comment, _, _ = await self._load_comment_bundle(comment_id)
        token = get_settings().max_bot_token
        if not token:
            msg = "MAX_BOT_TOKEN не настроен"
            raise RuntimeError(msg)

        async with max_client_session(timeout=aiohttp.ClientTimeout(total=20)) as http:
            async with http.delete(
                f"{get_max_api_base()}/messages/{comment.post_mid}/comments",
                params={"comment_id": comment.comment_mid},
                headers={"Authorization": token},
            ) as resp:
                if resp.status >= 400 and resp.status != 404:
                    raw_text = await resp.text()
                    msg = (
                        f"MAX отклонил удаление комментария "
                        f"(HTTP {resp.status}): {raw_text[:180]}"
                    )
                    raise RuntimeError(msg)

        comment.status = "deleted"
        await self._session.commit()
        await self._broadcast_change(
            {"event": "comment_deleted", "comment_id": comment.id}
        )

    async def set_ignored(
        self, comment_id: int, *, ignored: bool
    ) -> MaxCommentItemResponse:
        """Переводит комментарий в «Пропущено» или возвращает в «Ждут ответа»."""
        comment, channel, post = await self._load_comment_bundle(comment_id)
        if comment.status != "deleted":
            if ignored:
                comment.status = "ignored"
            elif comment.reply_text:
                comment.status = "replied"
            else:
                comment.status = "new"
            await self._session.commit()
            await self._broadcast_change(
                {"event": "comment_status", "comment_id": comment.id}
            )
        pm_map = await self._load_post_metrics_map([comment.post_mid])
        thread_map = await self._load_thread_map([comment.post_mid])
        return self._to_item_response(
            comment,
            channel,
            post,
            pm_map.get(comment.post_mid),
            thread_map.get(comment.post_mid, []),
        )

    async def generate_ai_draft(
        self,
        comment_id: int,
        *,
        tone: CommentReplyTone = "editorial",
        custom_hint: str | None = None,
    ) -> MaxCommentItemResponse:
        """Генерирует черновик ответа через ИИ по контексту поста и всей ветки."""
        comment, channel, post = await self._load_comment_bundle(comment_id)
        pm_map = await self._load_post_metrics_map([comment.post_mid])
        pm = pm_map.get(comment.post_mid)
        thread_map = await self._load_thread_map([comment.post_mid])
        thread_items = thread_map.get(comment.post_mid, [])

        post_title, post_source, research_ctx = await self._build_post_context(
            comment=comment, post=post, pm=pm
        )
        tone_rule = _TONE_INSTRUCTIONS.get(tone, _TONE_INSTRUCTIONS["editorial"])
        hint_block = (
            f"\nПОЖЕЛАНИЕ РЕДАКТОРА К ЭТОМУ ОТВЕТУ: {custom_hint.strip()}\n"
            if custom_hint and custom_hint.strip()
            else ""
        )
        discussion_block = self._format_discussion_for_prompt(
            thread_items, current_comment_id=comment.id
        )
        parent_block = (
            "ПРЯМАЯ ЦИТАТА РЕПЛИКИ, НА КОТОРУЮ ОТВЕТИЛ ЧИТАТЕЛЬ:\n"
            f"{comment.parent_text}\n\n"
            if comment.parent_text
            else ""
        )

        user_prompt = (
            f"КАНАЛ: {channel.name}\n"
            f"ЗАГОЛОВОК НАШЕГО ПОСТА: {post_title}\n\n"
            f"ТЕКСТ НАШЕГО ПОСТА:\n{post_source}\n\n"
            f"СПРАВОЧНЫЙ КОНТЕКСТ ИСТОЧНИКОВ ПОСТА (для ориентира, не для занудства):\n"
            f"{research_ctx}\n\n"
            f"ХРОНОЛОГИЯ ДИСКУССИИ ПОД ЭТИМ ПОСТОМ:\n{discussion_block}\n\n"
            f"{parent_block}"
            f"ИМЯ СОБЕСЕДНИКА: {comment.sender_name or 'Читатель'}\n"
            f"КОММЕНТАРИЙ, НА КОТОРЫЙ ОТВЕЧАЕМ СЕЙЧАС:\n{comment.text}\n"
            f"{hint_block}\n"
            f"ВЫБРАННЫЙ ТОН ОТВЕТА:\n{tone_rule}\n\n"
            "Напиши живой ответ от лица автора канала, который естественно "
            "продолжает этот разговор (1–3 предложения, с уместной иронией или шуткой, "
            "без душных поучений, без ссылок, без @упоминаний, без эмодзи).\n"
            'Верни строго JSON: {"reply_text": "..."}'
        )

        settings = get_settings()
        temp = 0.65 if tone == "factual" else 0.8
        raw = await self._get_ai().chat_completion(
            system_prompt=_COMMENT_AI_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=4000,
            temperature=temp,
            model=settings.deepseek_model,
            json_mode=True,
        )
        parsed = _extract_json_object(raw)
        draft = sanitize_max_comment_text(str(parsed.get("reply_text") or ""))
        if not draft:
            msg = "ИИ вернул пустой ответ"
            raise RuntimeError(msg)

        comment.ai_draft = draft
        comment.ai_draft_tone = tone
        await self._session.commit()
        return self._to_item_response(comment, channel, post, pm, thread_items)

    async def run_auto_reply_for_comment(
        self,
        comment_id: int,
        *,
        force_even_if_disabled: bool = False,
    ) -> MaxCommentItemResponse | None:
        """Выполняет умный автоответ ИИ с проверкой спама, токсичности и повторов."""
        if not force_even_if_disabled and not await self.is_auto_reply_enabled():
            logger.info(
                "Автоответ пропущен — переключатель автоответа выключен",
                comment_id=comment_id,
            )
            return None

        comment, channel, post = await self._load_comment_bundle(comment_id)
        if comment.status != "new" or comment.is_own_reply or comment.sender_is_bot:
            return None
        if len(comment.text.strip()) < 2:
            comment.auto_reply_error = "Пустой комментарий без текста"
            await self._session.commit()
            return None

        # Защита от пинг-понга (до 4 автоответов одному человеку под постом)
        if not force_even_if_disabled and comment.sender_user_id is not None:
            prior_auto_count = int(
                await self._session.scalar(
                    select(func.count(MaxComment.id)).where(
                        MaxComment.post_mid == comment.post_mid,
                        MaxComment.sender_user_id == comment.sender_user_id,
                        MaxComment.reply_mode == "auto",
                        MaxComment.id != comment.id,
                    )
                )
                or 0
            )
            if prior_auto_count >= 4:
                comment.auto_reply_error = (
                    "Лимит автоответов этому читателю под постом (4) достигнут — "
                    "оставлено для ручного ответа"
                )
                await self._session.commit()
                await self._broadcast_change(
                    {"event": "auto_reply_skipped", "comment_id": comment.id}
                )
                return None

        tone = await self.get_auto_reply_tone()
        tone_rule = _TONE_INSTRUCTIONS.get(tone, _TONE_INSTRUCTIONS["editorial"])
        pm_map = await self._load_post_metrics_map([comment.post_mid])
        pm = pm_map.get(comment.post_mid)
        thread_map = await self._load_thread_map([comment.post_mid])
        thread_items = thread_map.get(comment.post_mid, [])
        post_title, post_source, research_ctx = await self._build_post_context(
            comment=comment, post=post, pm=pm
        )
        discussion_block = self._format_discussion_for_prompt(
            thread_items, current_comment_id=comment.id
        )
        parent_block = (
            f"ПРЯМАЯ ЦИТАТА РЕПЛИКИ В ВЕТКЕ:\n{comment.parent_text}\n\n"
            if comment.parent_text
            else ""
        )

        user_prompt = (
            f"КАНАЛ: {channel.name}\n"
            f"ЗАГОЛОВОК НАШЕГО ПОСТА: {post_title}\n\n"
            f"ТЕКСТ НАШЕГО ПОСТА:\n{post_source}\n\n"
            f"СПРАВОЧНЫЙ КОНТЕКСТ ИСТОЧНИКОВ ПОСТА:\n{research_ctx}\n\n"
            f"ХРОНОЛОГИЯ ДИСКУССИИ ПОД ЭТИМ ПОСТОМ:\n{discussion_block}\n\n"
            f"{parent_block}"
            f"ИМЯ СОБЕСЕДНИКА: {comment.sender_name or 'Читатель'}\n"
            f"КОММЕНТАРИЙ, НА КОТОРЫЙ ОТВЕЧАЕМ СЕЙЧАС:\n{comment.text}\n\n"
            f"ВЫБРАННЫЙ ТОН ОТВЕТА:\n{tone_rule}\n\n"
            "ЗАДАЧА АВТООТВЕТЧИКА:\n"
            "1. Оцени, уместно ли отвечать автоматически от имени автора канала.\n"
            "   Ставь should_reply = false ТОЛЬКО если это: реклама/спам/криптоскам, "
            "прямые матерные оскорбления и троллинг без смысла, бессвязный набор "
            "символов или личный/юридический запрос владельцу канала.\n"
            "   Если это осмысленный комментарий, дополнение, шутка, совет или мнение "
            "— ставь should_reply = true и напиши живой человеческий ответ автора, "
            "который органично продолжает диалог (1–3 предложения, без душноты, "
            "без ссылок, без @упоминаний, без эмодзи, без ИИ-клише).\n"
            'Верни строго JSON: {"should_reply": true, '
            '"skip_reason": "", "reply_text": "..."}'
        )

        settings = get_settings()
        temp = 0.65 if tone == "factual" else 0.8
        try:
            raw = await self._get_ai().chat_completion(
                system_prompt=_COMMENT_AI_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                max_tokens=4000,
                temperature=temp,
                model=settings.deepseek_model,
                json_mode=True,
            )
            parsed = _extract_json_object(raw)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка генерации автоответа ИИ", comment_id=comment_id)
            comment.auto_reply_error = f"Ошибка ИИ: {str(exc)[:180]}"
            await self._session.commit()
            return None

        # Перепроверяем флаг перед отправкой на случай выключения тумблера
        await self._session.refresh(comment)
        if not force_even_if_disabled and not await self.is_auto_reply_enabled():
            return None
        if comment.status != "new":
            return None

        should_reply = bool(parsed.get("should_reply", False))
        reply_text = sanitize_max_comment_text(str(parsed.get("reply_text") or ""))
        if not should_reply or not reply_text:
            reason = str(
                parsed.get("skip_reason") or "Комментарий не требует автоответа"
            ).strip()
            comment.auto_reply_error = f"ИИ пропустил автоответ: {reason[:180]}"
            await self._session.commit()
            await self._broadcast_change(
                {"event": "auto_reply_skipped", "comment_id": comment.id}
            )
            return None

        comment.ai_draft = reply_text
        comment.ai_draft_tone = tone
        await self._session.flush()
        return await self.send_reply(comment.id, reply_text, mode="auto")

    async def _build_post_context(
        self,
        *,
        comment: MaxComment,
        post: ProcessedPost | None,
        pm: PostMetric | None,
    ) -> tuple[str, str, str]:
        """Собирает заголовок, чистый текст поста и проверенные источники."""
        if post is not None:
            clean_source = extract_clean_post_source_text(post)
            title = strip_emojis_and_clean(
                post.article_title
                or (clean_source.splitlines()[0][:120] if clean_source else "Пост")
            )
            research_ctx = _format_research_snippets(post.research_sources)
            return title, clean_source[:4500], research_ctx

        if pm is not None and pm.post_text:
            clean_pm = strip_emojis_and_clean(pm.post_text)
            first_line = clean_pm.splitlines()[0][:120] if clean_pm else "Пост в MAX"
            return first_line, clean_pm[:4500], "Дополнительные выдержки отсутствуют."

        fetched = await self._fetch_max_post_text(comment.post_mid)
        if fetched:
            clean_f = strip_emojis_and_clean(fetched)
            first_line = clean_f.splitlines()[0][:120] if clean_f else "Пост в MAX"
            return first_line, clean_f[:4500], "Дополнительные выдержки отсутствуют."

        return (
            f"Пост {comment.post_mid[-8:]}",
            "Текст исходного поста недоступен — отвечай нейтрально по сути реплики.",
            "Дополнительные выдержки отсутствуют.",
        )

    async def _fetch_max_post_text(self, post_mid: str) -> str | None:
        """Догружает текст поста напрямую из MAX API, если его нет в локальной БД."""
        token = get_settings().max_bot_token
        if not token:
            return None
        try:
            async with max_client_session(
                timeout=aiohttp.ClientTimeout(total=15)
            ) as http:
                async with http.get(
                    f"{get_max_api_base()}/messages",
                    params={"message_ids": post_mid},
                    headers={"Authorization": token},
                ) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.json()
                    msgs = data.get("messages") or []
                    if msgs and isinstance(msgs[0], dict):
                        body = msgs[0].get("body") or {}
                        if isinstance(body, dict) and body.get("text"):
                            return str(body["text"])
        except Exception:  # noqa: BLE001
            return None
        return None

    async def _collect_recent_max_posts(
        self,
        *,
        channel_id: int | None,
        limit: int,
    ) -> list[tuple[str, int, int | None]]:
        """Возвращает [(post_mid, channel_id, processed_post_id)] для MAX-каналов."""
        seen: dict[str, tuple[int, int | None]] = {}

        pm_stmt = (
            select(
                PostMetric.platform_post_id,
                PostMetric.channel_id,
                PostMetric.processed_post_id,
            )
            .join(Channel, Channel.id == PostMetric.channel_id)
            .where(Channel.platform == "max")
        )
        if channel_id is not None:
            pm_stmt = pm_stmt.where(PostMetric.channel_id == channel_id)
        pm_stmt = pm_stmt.order_by(
            PostMetric.published_at.desc().nullslast(), PostMetric.id.desc()
        ).limit(limit * 2)

        for mid, ch_id, proc_id in (await self._session.execute(pm_stmt)).all():
            if mid and mid not in seen:
                seen[str(mid)] = (int(ch_id), proc_id)
                if len(seen) >= limit:
                    break

        if len(seen) < limit:
            pl_stmt = (
                select(
                    PublishLog.platform_post_id,
                    PublishLog.channel_id,
                    PublishLog.processed_post_id,
                )
                .join(Channel, Channel.id == PublishLog.channel_id)
                .where(
                    Channel.platform == "max",
                    PublishLog.status == "success",
                    PublishLog.platform_post_id.is_not(None),
                )
            )
            if channel_id is not None:
                pl_stmt = pl_stmt.where(PublishLog.channel_id == channel_id)
            pl_stmt = pl_stmt.order_by(PublishLog.published_at.desc()).limit(limit * 2)
            for mid, ch_id, proc_id in (await self._session.execute(pl_stmt)).all():
                if mid and ch_id is not None and str(mid) not in seen:
                    seen[str(mid)] = (int(ch_id), proc_id)
                    if len(seen) >= limit:
                        break

        return [(mid, ch_id, proc_id) for mid, (ch_id, proc_id) in seen.items()]

    async def _resolve_post_target(
        self,
        *,
        post_mid: str,
        recipient_chat_id: int | None,
    ) -> tuple[int | None, int | None]:
        """Определяет (channel_id, processed_post_id) по post_mid или chat_id."""
        pm = await self._session.scalar(
            select(PostMetric).where(PostMetric.platform_post_id == post_mid)
        )
        if pm is not None:
            return pm.channel_id, pm.processed_post_id

        pl = await self._session.scalar(
            select(PublishLog)
            .where(
                PublishLog.platform_post_id == post_mid,
                PublishLog.channel_id.is_not(None),
            )
            .order_by(PublishLog.id.desc())
        )
        if pl is not None and pl.channel_id is not None:
            return pl.channel_id, pl.processed_post_id

        if recipient_chat_id is not None:
            ch = await self._session.scalar(
                select(Channel).where(
                    Channel.platform == "max",
                    Channel.platform_id == str(recipient_chat_id),
                )
            )
            if ch is not None:
                return ch.id, None

        return None, None

    async def _upsert_comment_message(
        self,
        msg: dict[str, Any],
        *,
        fallback_channel_id: int | None,
        fallback_post_id: int | None,
        fallback_post_mid: str | None,
        bot_user_id: int | None,
    ) -> tuple[MaxComment | None, bool]:
        """Создаёт или обновляет запись комментария из объекта CommentMessage."""
        recipient = (
            msg.get("recipient") if isinstance(msg.get("recipient"), dict) else {}
        )
        body = msg.get("body") if isinstance(msg.get("body"), dict) else {}
        if not body and isinstance(msg.get("message"), dict):
            body = msg["message"]

        comment_mid = str(body.get("mid") or "").strip()
        post_mid = str(recipient.get("post_id") or fallback_post_mid or "").strip()
        if not comment_mid or not post_mid:
            return None, False

        raw_chat_id = recipient.get("chat_id")
        chat_id = int(raw_chat_id) if isinstance(raw_chat_id, int) else None

        channel_id = fallback_channel_id
        processed_post_id = fallback_post_id
        if channel_id is None:
            channel_id, processed_post_id = await self._resolve_post_target(
                post_mid=post_mid, recipient_chat_id=chat_id
            )
        elif processed_post_id is None:
            _, processed_post_id = await self._resolve_post_target(
                post_mid=post_mid, recipient_chat_id=chat_id
            )

        if channel_id is None:
            logger.debug(
                "MAX comment skipped: unknown channel",
                post_mid=post_mid,
                chat_id=chat_id,
            )
            return None, False

        sender_raw = msg.get("sender") if isinstance(msg.get("sender"), dict) else None
        sender_uid, sender_name, sender_username, sender_is_bot = (
            _extract_sender_fields(sender_raw)
        )
        is_from_channel = sender_raw is None
        is_our_bot = bool(
            bot_user_id is not None
            and sender_uid is not None
            and sender_uid == bot_user_id
        )
        is_own = is_from_channel or is_our_bot

        link = msg.get("link") if isinstance(msg.get("link"), dict) else None
        parent_mid: str | None = None
        parent_text: str | None = None
        if link and str(link.get("type") or "") == "reply":
            linked_msg = link.get("message")
            if isinstance(linked_msg, dict):
                parent_mid = str(linked_msg.get("mid") or "").strip() or None
                parent_text = str(linked_msg.get("text") or "").strip()[:500] or None

        text = str(body.get("text") or "").strip()
        seq_raw = body.get("seq")
        seq = int(seq_raw) if isinstance(seq_raw, int) else None
        created_dt = _ms_to_utc(msg.get("timestamp"))

        existing = await self._session.scalar(
            select(MaxComment).where(MaxComment.comment_mid == comment_mid)
        )
        was_created = False
        if existing is None:
            initial_status = (
                "ignored" if (is_own or sender_is_bot or not text) else "new"
            )
            existing = MaxComment(
                channel_id=channel_id,
                processed_post_id=processed_post_id,
                post_mid=post_mid,
                comment_mid=comment_mid,
                parent_comment_mid=parent_mid,
                parent_text=parent_text,
                seq=seq,
                sender_user_id=sender_uid,
                sender_name=sender_name,
                sender_username=sender_username,
                sender_is_bot=sender_is_bot,
                is_own_reply=is_own,
                text=text,
                status=initial_status,
                comment_created_at=created_dt,
            )
            self._session.add(existing)
            await self._session.flush()
            was_created = True
        else:
            existing.text = text
            if processed_post_id and existing.processed_post_id is None:
                existing.processed_post_id = processed_post_id
            if parent_mid and not existing.parent_comment_mid:
                existing.parent_comment_mid = parent_mid
            if parent_text and not existing.parent_text:
                existing.parent_text = parent_text

        # Если это ответ бота или канала — отмечаем родительский комментарий отвеченным
        if is_own and parent_mid:
            parent_row = await self._session.scalar(
                select(MaxComment).where(MaxComment.comment_mid == parent_mid)
            )
            if parent_row is not None and parent_row.status != "deleted":
                parent_row.status = "replied"
                parent_row.reply_comment_mid = comment_mid
                parent_row.reply_text = text
                if not parent_row.reply_mode:
                    parent_row.reply_mode = "manual"
                if not parent_row.replied_at:
                    parent_row.replied_at = created_dt

        return existing, was_created

    async def _load_comment_bundle(
        self, comment_id: int
    ) -> tuple[MaxComment, Channel, ProcessedPost | None]:
        stmt = (
            select(MaxComment, Channel, ProcessedPost)
            .join(Channel, Channel.id == MaxComment.channel_id)
            .outerjoin(ProcessedPost, ProcessedPost.id == MaxComment.processed_post_id)
            .where(MaxComment.id == comment_id)
        )
        row = (await self._session.execute(stmt)).first()
        if row is None:
            msg = f"Комментарий #{comment_id} не найден"
            raise ValueError(msg)
        return row[0], row[1], row[2]

    async def _load_thread_map(
        self, post_mids: list[str]
    ) -> dict[str, list[MaxThreadMessageItem]]:
        """Загружает хронологическую историю реплик под постами."""
        if not post_mids:
            return {}
        rows = (
            await self._session.scalars(
                select(MaxComment)
                .where(
                    MaxComment.post_mid.in_(post_mids),
                    MaxComment.status != "deleted",
                )
                .order_by(MaxComment.comment_created_at.asc(), MaxComment.id.asc())
            )
        ).all()

        own_mids_by_post: dict[str, set[str]] = {}
        for r in rows:
            if r.is_own_reply:
                own_mids_by_post.setdefault(r.post_mid, set()).add(r.comment_mid)

        result: dict[str, list[MaxThreadMessageItem]] = {}
        for r in rows:
            if not r.text.strip():
                continue
            bucket = result.setdefault(r.post_mid, [])
            bucket.append(
                MaxThreadMessageItem(
                    id=r.id,
                    comment_mid=r.comment_mid,
                    sender_name=(
                        "Мы (автор канала)"
                        if r.is_own_reply
                        else (r.sender_name or "Читатель")
                    ),
                    is_own_reply=r.is_own_reply,
                    text=r.text,
                    created_at=r.comment_created_at,
                )
            )
            if (
                not r.is_own_reply
                and r.reply_text
                and (
                    not r.reply_comment_mid
                    or r.reply_comment_mid
                    not in own_mids_by_post.get(r.post_mid, set())
                )
            ):
                bucket.append(
                    MaxThreadMessageItem(
                        id=-r.id,
                        comment_mid=r.reply_comment_mid or f"reply-{r.id}",
                        sender_name="Мы (автор канала)",
                        is_own_reply=True,
                        text=r.reply_text,
                        created_at=r.replied_at or r.comment_created_at,
                    )
                )
        return result

    @staticmethod
    def _format_discussion_for_prompt(
        thread_items: list[MaxThreadMessageItem],
        *,
        current_comment_id: int,
    ) -> str:
        """Форматирует последние реплики дискуссии под постом для ИИ."""
        if not thread_items:
            return "Предыдущих комментариев под постом пока нет."
        recent = thread_items[-16:]
        lines: list[str] = []
        for idx, item in enumerate(recent, start=1):
            marker = (
                " (<- ТЕКУЩАЯ РЕПЛИКА, НА КОТОРУЮ ОТВЕЧАЕМ)"
                if item.id == current_comment_id
                else ""
            )
            role = (
                "Мы (автор канала)"
                if item.is_own_reply
                else f"Читатель {item.sender_name}"
            )
            lines.append(f"{idx}. [{role}]{marker}: {item.text}")
        return "\n".join(lines)

    async def _load_post_metrics_map(
        self, post_mids: list[str]
    ) -> dict[str, PostMetric]:
        if not post_mids:
            return {}
        rows = (
            await self._session.scalars(
                select(PostMetric).where(PostMetric.platform_post_id.in_(post_mids))
            )
        ).all()
        return {r.platform_post_id: r for r in rows}

    def _to_item_response(
        self,
        comment: MaxComment,
        channel: Channel,
        post: ProcessedPost | None,
        pm: PostMetric | None,
        thread_comments: list[MaxThreadMessageItem] | None = None,
    ) -> MaxCommentItemResponse:
        if post is not None:
            clean_source = extract_clean_post_source_text(post)
            title = strip_emojis_and_clean(
                post.article_title
                or (
                    clean_source.splitlines()[0][:110]
                    if clean_source
                    else f"Пост #{post.id}"
                )
            )
            excerpt = clean_source[:360]
        elif pm is not None and pm.post_text:
            clean_pm = strip_emojis_and_clean(pm.post_text)
            title = clean_pm.splitlines()[0][:110] if clean_pm else "Пост в MAX"
            excerpt = clean_pm[:360]
        else:
            title = f"Пост MAX ({comment.post_mid[-8:]})"
            excerpt = ""

        return MaxCommentItemResponse(
            id=comment.id,
            channel_id=channel.id,
            channel_name=channel.name,
            processed_post_id=comment.processed_post_id,
            post_mid=comment.post_mid,
            post_title=title,
            post_excerpt=excerpt,
            post_url=pm.post_url if pm is not None else None,
            comment_mid=comment.comment_mid,
            parent_comment_mid=comment.parent_comment_mid,
            parent_text=comment.parent_text,
            sender_user_id=comment.sender_user_id,
            sender_name=comment.sender_name or "Подписчик",
            sender_username=comment.sender_username,
            sender_is_bot=comment.sender_is_bot,
            is_own_reply=comment.is_own_reply,
            text=comment.text,
            status=comment.status,
            reply_comment_mid=comment.reply_comment_mid,
            reply_text=comment.reply_text,
            reply_mode=comment.reply_mode,
            replied_at=comment.replied_at,
            ai_draft=comment.ai_draft,
            ai_draft_tone=comment.ai_draft_tone,
            auto_reply_error=comment.auto_reply_error,
            comment_created_at=comment.comment_created_at,
            thread_comments=thread_comments or [],
        )

    async def _broadcast_change(self, payload: dict[str, object]) -> None:
        try:
            await publish_event("max_comment", payload)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Redis broadcast skipped", error=str(exc))
