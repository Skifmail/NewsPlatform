"""Роутер адаптации лучших постов под Пикабу и Яндекс Дзен."""

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import AuthDep, DbSession
from app.api.schemas.distribution import (
    AdaptPostRequest,
    DistributionCandidateResponse,
    SaveAdaptationsRequest,
    TogglePlatformPublishedRequest,
)
from app.services.external_adaptation_service import ExternalAdaptationService

router = APIRouter(prefix="/distribution", tags=["distribution"])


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


@router.patch("/posts/{post_id}/published", response_model=DistributionCandidateResponse)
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
