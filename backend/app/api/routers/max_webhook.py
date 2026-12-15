"""Webhook MAX Bot API: callback-кнопки постов Параграфа.

Callers: FastAPI app (main.py). API: POST /api/webhooks/max.
Schemas: message_callback Update, post_metrics.button_clicks.
User instruction: implement expert recommendations for Параграф MAX —
interactive callback buttons with personal answer notification.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

import aiohttp
from fastapi import APIRouter, Header, HTTPException, Request, status
from loguru import logger

from app.api.deps import DbSession
from app.core.config import get_settings
from app.domain.article_meta import parse_article_meta
from app.domain.supplements import SupplementError
from app.infrastructure.publishers.max_keyboard import parse_callback_payload
from app.repositories.post_metrics_repository import PostMetricsRepository
from app.repositories.processed_post_repository import ProcessedPostRepository
from app.services.max_comments_service import MaxCommentsService
from app.services.supplement_webhook import handle_supplement_update, webhook_secret
from app.utils.max_api import get_max_api_base, max_client_session

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/max")
async def max_webhook(
    request: Request,
    session: DbSession,
    x_max_bot_api_secret: str | None = Header(None, alias="X-Max-Bot-Api-Secret"),
) -> dict[str, str]:
    """Принимает Update от MAX (message_callback и др.).

    Args:
        request: сырой HTTP-запрос.
        session: БД-сессия.
        x_max_bot_api_secret: секрет подписки (если настроен).

    Returns:
        dict: статус обработки.
    """
    settings = get_settings()
    expected = (getattr(settings, "max_webhook_secret", None) or "").strip()
    if expected and x_max_bot_api_secret != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="bad secret"
        )

    payload: dict[str, Any] = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid update")
    try:
        if await handle_supplement_update(session, payload, x_max_bot_api_secret):
            return {"status": "ok"}
    except SupplementError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    update_type = str(payload.get("update_type") or payload.get("type") or "")
    if update_type in {
        "comment_created",
        "comment_edited",
        "comment_removed",
        "comment_deleted",
    }:
        stored_secret = (await webhook_secret(session)).strip()
        if stored_secret and (
            not x_max_bot_api_secret
            or not secrets.compare_digest(stored_secret, x_max_bot_api_secret)
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="bad secret"
            )
        comment_row, should_auto = await MaxCommentsService(
            session
        ).ingest_webhook_update(payload)
        if should_auto and comment_row is not None:
            from app.tasks.max_comment_tasks import auto_reply_max_comment_task

            auto_reply_max_comment_task.delay(comment_row.id)
        return {"status": "ok", "update_type": update_type}

    if update_type != "message_callback":
        return {"status": "ignored", "update_type": update_type}

    callback = payload.get("callback") or {}
    callback_id = str(callback.get("callback_id") or "")
    cb_payload = str(callback.get("payload") or "")
    post_id, option_idx = parse_callback_payload(cb_payload)
    notification = "Спасибо! Ответ записан."

    if post_id is not None:
        post = await ProcessedPostRepository(session).get_by_id(post_id)
        if post is not None:
            meta = parse_article_meta(post.article_meta)
            options = meta.button_options or []
            if option_idx is not None and 0 <= option_idx < len(options):
                notification = f"Ваш выбор: {options[option_idx]}"
            await _increment_button_clicks(session, post.id, option_idx)
            await session.commit()

    if callback_id and settings.max_bot_token:
        await _answer_callback(settings.max_bot_token, callback_id, notification)

    return {"status": "ok"}


async def _increment_button_clicks(
    session: DbSession,
    processed_post_id: int,
    option_idx: int | None,
) -> None:
    """Увеличивает счётчик нажатий кнопок у метрик поста."""
    repo = PostMetricsRepository(session)
    metric = await repo.get_by_processed_post_id(processed_post_id)
    if metric is None:
        logger.debug(
            "MAX callback: no post_metric yet",
            processed_post_id=processed_post_id,
        )
        return
    metric.button_clicks = int(metric.button_clicks or 0) + 1
    if option_idx is not None:
        try:
            raw = metric.button_answers
            data: dict[str, int] = json.loads(raw) if raw else {}
            if not isinstance(data, dict):
                data = {}
        except Exception:  # noqa: BLE001
            data = {}
        key = str(option_idx)
        data[key] = int(data.get(key, 0) or 0) + 1
        metric.button_answers = json.dumps(data, ensure_ascii=False)
    await session.flush()


async def _answer_callback(token: str, callback_id: str, notification: str) -> None:
    """Отправляет персональный ответ на callback (не светит ответ всем)."""
    body = {"notification": notification[:200]}
    try:
        async with max_client_session() as http:
            async with http.post(
                f"{get_max_api_base()}/answers",
                params={"callback_id": callback_id},
                headers={"Authorization": token, "Content-Type": "application/json"},
                json=body,
            ) as resp:
                if resp.status >= 400:
                    raw = await resp.text()
                    logger.warning(
                        "MAX answer callback failed",
                        status=resp.status,
                        body=raw[:300],
                    )
    except aiohttp.ClientError as exc:
        logger.warning("MAX answer callback error", error=str(exc))
