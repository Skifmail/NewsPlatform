"""REST API комментариев MAX, ИИ-генератора ответов и переключателя автоответа."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import AuthDep, DbSession
from app.api.schemas.max_comments import (
    CommentAiDraftStatusResponse,
    CommentReplyTone,
    CommentStatusFilter,
    GenerateCommentAiDraftRequest,
    MaxCommentItemResponse,
    MaxCommentSettingsResponse,
    MaxCommentsSummaryResponse,
    ReplyToMaxCommentRequest,
    SyncMaxCommentsResponse,
    ToggleCommentIgnoredRequest,
    UpdateMaxCommentSettingsRequest,
)
from app.infrastructure.database import async_session_factory
from app.services.max_comments_service import MaxCommentsService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/max-comments", tags=["max-comments"])


@dataclass
class _DraftJobState:
    status: str
    draft: str | None = None
    detail: str | None = None
    comment: MaxCommentItemResponse | None = None
    task: asyncio.Task[None] | None = None


_DRAFT_JOBS: dict[int, _DraftJobState] = {}


async def _run_ai_draft_background(
    comment_id: int,
    *,
    tone: CommentReplyTone,
    custom_hint: str | None,
) -> None:
    """Генерирует ИИ-ответ в фоне вне таймаутов Nginx и Traefik."""
    try:
        async with async_session_factory() as bg_session:
            item = await MaxCommentsService(bg_session).generate_ai_draft(
                comment_id,
                tone=tone,
                custom_hint=custom_hint,
            )
        _DRAFT_JOBS[comment_id] = _DraftJobState(
            status="completed",
            draft=item.ai_draft,
            comment=item,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "Ошибка фоновой ИИ-генерации ответа на комментарий #%s", comment_id
        )
        _DRAFT_JOBS[comment_id] = _DraftJobState(
            status="failed",
            detail=str(exc) or "Ошибка генерации ответа ИИ",
        )


@router.get("/summary", response_model=MaxCommentsSummaryResponse)
async def get_max_comments_summary(
    session: DbSession,
    _: AuthDep,
) -> MaxCommentsSummaryResponse:
    """Возвращает счётчик неотвеченных комментариев и статус автоответа."""
    return await MaxCommentsService(session).get_summary()


@router.get("/settings", response_model=MaxCommentSettingsResponse)
async def get_max_comments_settings(
    session: DbSession,
    _: AuthDep,
) -> MaxCommentSettingsResponse:
    """Возвращает настройки ручного/автоматического режима ответов."""
    return await MaxCommentsService(session).get_settings_state()


@router.put("/settings", response_model=MaxCommentSettingsResponse)
async def update_max_comments_settings(
    data: UpdateMaxCommentSettingsRequest,
    session: DbSession,
    _: AuthDep,
) -> MaxCommentSettingsResponse:
    """Включает или выключает автоответ ИИ и сохраняет тон ответа."""
    return await MaxCommentsService(session).update_settings(
        auto_reply_enabled=data.auto_reply_enabled,
        auto_reply_tone=data.auto_reply_tone,
    )


@router.post("/sync", response_model=SyncMaxCommentsResponse)
async def sync_max_comments(
    session: DbSession,
    _: AuthDep,
    channel_id: Annotated[int | None, Query()] = None,
    post_limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> SyncMaxCommentsResponse:
    """Загружает свежие и исторические комментарии из MAX по последним постам."""
    return await MaxCommentsService(session).sync_recent_comments(
        channel_id=channel_id,
        post_limit=post_limit,
        trigger_auto_for_fresh=False,
    )


@router.get("", response_model=list[MaxCommentItemResponse])
async def list_max_comments(
    session: DbSession,
    _: AuthDep,
    status: Annotated[CommentStatusFilter, Query()] = "all",
    channel_id: Annotated[int | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
) -> list[MaxCommentItemResponse]:
    """Возвращает список комментариев MAX с фильтрацией по статусу и каналу."""
    return await MaxCommentsService(session).list_comments(
        status_filter=status,
        channel_id=channel_id,
        limit=limit,
    )


@router.post(
    "/{comment_id}/ai-draft-async",
    response_model=CommentAiDraftStatusResponse,
    status_code=202,
)
async def start_comment_ai_draft_async(
    comment_id: int,
    data: GenerateCommentAiDraftRequest,
    session: DbSession,
    _: AuthDep,
) -> CommentAiDraftStatusResponse:
    """Запускает ИИ-генерацию черновика ответа в фоне без риска 504."""
    try:
        await MaxCommentsService(session).get_comment_item(comment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    existing = _DRAFT_JOBS.get(comment_id)
    if (
        existing
        and existing.status == "running"
        and existing.task
        and not existing.task.done()
    ):
        return CommentAiDraftStatusResponse(comment_id=comment_id, status="running")

    state = _DraftJobState(status="running")
    state.task = asyncio.create_task(
        _run_ai_draft_background(
            comment_id,
            tone=data.tone,
            custom_hint=data.custom_hint,
        )
    )
    _DRAFT_JOBS[comment_id] = state
    return CommentAiDraftStatusResponse(comment_id=comment_id, status="running")


@router.get(
    "/{comment_id}/ai-draft-status",
    response_model=CommentAiDraftStatusResponse,
)
async def get_comment_ai_draft_status(
    comment_id: int,
    session: DbSession,
    _: AuthDep,
) -> CommentAiDraftStatusResponse:
    """Возвращает статус фоновой ИИ-генерации ответа на комментарий."""
    state = _DRAFT_JOBS.get(comment_id)
    if state is not None:
        if state.status == "running" and state.task and not state.task.done():
            return CommentAiDraftStatusResponse(comment_id=comment_id, status="running")
        if state.status == "failed":
            return CommentAiDraftStatusResponse(
                comment_id=comment_id,
                status="failed",
                detail=state.detail,
            )
        if state.status == "completed" and state.comment is not None:
            return CommentAiDraftStatusResponse(
                comment_id=comment_id,
                status="completed",
                draft=state.draft,
                comment=state.comment,
            )

    try:
        item = await MaxCommentsService(session).get_comment_item(comment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return CommentAiDraftStatusResponse(
        comment_id=comment_id,
        status="completed" if item.ai_draft else "idle",
        draft=item.ai_draft,
        comment=item,
    )


@router.post("/{comment_id}/reply", response_model=MaxCommentItemResponse)
async def reply_to_max_comment(
    comment_id: int,
    data: ReplyToMaxCommentRequest,
    session: DbSession,
    _: AuthDep,
) -> MaxCommentItemResponse:
    """Публикует ручной (или отредактированный после ИИ) ответ в MAX."""
    try:
        return await MaxCommentsService(session).send_reply(
            comment_id, data.text, mode="manual"
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.patch("/{comment_id}/ignore", response_model=MaxCommentItemResponse)
async def toggle_max_comment_ignored(
    comment_id: int,
    data: ToggleCommentIgnoredRequest,
    session: DbSession,
    _: AuthDep,
) -> MaxCommentItemResponse:
    """Помечает комментарий как не требующий ответа или возвращает во входящие."""
    try:
        return await MaxCommentsService(session).set_ignored(
            comment_id, ignored=data.ignored
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{comment_id}")
async def delete_max_comment(
    comment_id: int,
    session: DbSession,
    _: AuthDep,
) -> dict[str, str]:
    """Удаляет комментарий в канале MAX."""
    try:
        await MaxCommentsService(session).delete_comment_in_max(comment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"status": "deleted"}
