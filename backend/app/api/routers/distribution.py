"""Роутер адаптации лучших постов под Пикабу и Яндекс Дзен."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import AuthDep, DbSession
from app.api.schemas.distribution import (
    AdaptPostRequest,
    AdaptTaskStatusResponse,
    DistributionCandidateResponse,
    SaveAdaptationsRequest,
    TogglePlatformPublishedRequest,
)
from app.infrastructure.database import async_session_factory
from app.services.external_adaptation_service import ExternalAdaptationService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/distribution", tags=["distribution"])


@dataclass
class _AdaptJobState:
    status: str
    detail: str | None = None
    candidate: DistributionCandidateResponse | None = None
    task: asyncio.Task[None] | None = None


_ADAPT_JOBS: dict[int, _AdaptJobState] = {}


async def _run_adaptation_background(
    post_id: int,
    *,
    force: bool,
    channel_url: str | None,
) -> None:
    """Выполняет AI-адаптацию в фоне вне таймаутов Nginx и Traefik."""
    try:
        async with async_session_factory() as bg_session:
            candidate = await ExternalAdaptationService(bg_session).adapt_post(
                post_id,
                force=force,
                channel_url=channel_url,
            )
        _ADAPT_JOBS[post_id] = _AdaptJobState(
            status="completed",
            candidate=candidate,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Фоновая адаптация поста #%s завершилась ошибкой", post_id)
        _ADAPT_JOBS[post_id] = _AdaptJobState(
            status="failed",
            detail=str(exc) or "Ошибка генерации адаптации",
        )


@router.get("/candidates", response_model=list[DistributionCandidateResponse])
async def list_distribution_candidates(
    session: DbSession,
    _: AuthDep,
    channel_id: int | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    limit: int = Query(default=60, ge=1, le=150),
) -> list[DistributionCandidateResponse]:
    """Возвращает топ опубликованных постов для внешнего посева."""
    return await ExternalAdaptationService(session).list_candidates(
        channel_id=channel_id,
        days=days,
        limit=limit,
    )


@router.post("/posts/{post_id}/adapt", response_model=DistributionCandidateResponse)
async def adapt_post_for_distribution(
    post_id: int,
    data: AdaptPostRequest,
    session: DbSession,
    _: AuthDep,
) -> DistributionCandidateResponse:
    """Генерирует адаптации поста под Пикабу и Яндекс Дзен."""
    try:
        return await ExternalAdaptationService(session).adapt_post(
            post_id,
            force=data.force,
            channel_url=data.channel_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/posts/{post_id}/adapt-async",
    response_model=AdaptTaskStatusResponse,
    status_code=202,
)
async def start_post_adaptation_async(
    post_id: int,
    data: AdaptPostRequest,
    session: DbSession,
    _: AuthDep,
) -> AdaptTaskStatusResponse:
    """Запускает AI-генерацию адаптации в фоне без риска 504 Gateway Timeout."""
    try:
        current = await ExternalAdaptationService(session).get_candidate(post_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if current.has_adaptations and not data.force:
        return AdaptTaskStatusResponse(
            post_id=post_id,
            status="completed",
            candidate=current,
        )

    existing = _ADAPT_JOBS.get(post_id)
    if (
        existing
        and existing.status == "running"
        and existing.task
        and not existing.task.done()
    ):
        return AdaptTaskStatusResponse(post_id=post_id, status="running")

    state = _AdaptJobState(status="running")
    state.task = asyncio.create_task(
        _run_adaptation_background(
            post_id,
            force=data.force,
            channel_url=data.channel_url,
        )
    )
    _ADAPT_JOBS[post_id] = state
    return AdaptTaskStatusResponse(post_id=post_id, status="running")


@router.get(
    "/posts/{post_id}/adapt-status",
    response_model=AdaptTaskStatusResponse,
)
async def get_post_adaptation_status(
    post_id: int,
    session: DbSession,
    _: AuthDep,
) -> AdaptTaskStatusResponse:
    """Возвращает статус фоновой генерации адаптации поста."""
    state = _ADAPT_JOBS.get(post_id)
    if state is not None:
        if state.status == "running" and state.task and not state.task.done():
            return AdaptTaskStatusResponse(post_id=post_id, status="running")
        if state.status == "failed":
            return AdaptTaskStatusResponse(
                post_id=post_id,
                status="failed",
                detail=state.detail,
            )
        if state.status == "completed" and state.candidate is not None:
            return AdaptTaskStatusResponse(
                post_id=post_id,
                status="completed",
                candidate=state.candidate,
            )

    try:
        candidate = await ExternalAdaptationService(session).get_candidate(post_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return AdaptTaskStatusResponse(
        post_id=post_id,
        status="completed" if candidate.has_adaptations else "idle",
        candidate=candidate,
    )


@router.put("/posts/{post_id}/adaptation", response_model=DistributionCandidateResponse)
async def save_post_distribution_adaptation(
    post_id: int,
    data: SaveAdaptationsRequest,
    session: DbSession,
    _: AuthDep,
) -> DistributionCandidateResponse:
    """Сохраняет ручные правки адаптации под Пикабу и Дзен."""
    try:
        return await ExternalAdaptationService(session).save_adaptations(post_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch(
    "/posts/{post_id}/published",
    response_model=DistributionCandidateResponse,
)
async def toggle_post_distribution_published(
    post_id: int,
    data: TogglePlatformPublishedRequest,
    session: DbSession,
    _: AuthDep,
) -> DistributionCandidateResponse:
    """Отмечает или снимает отметку о публикации материала на Пикабу / в Дзене."""
    try:
        return await ExternalAdaptationService(session).set_platform_published(
            post_id,
            platform=data.platform,
            published=data.published,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
