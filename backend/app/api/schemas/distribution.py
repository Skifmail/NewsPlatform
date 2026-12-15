"""Схемы API для адаптации статей под внешние площадки (Пикабу и Дзен)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class PlatformAdaptationPayload(BaseModel):
    """Готовая адаптация поста под одну внешнюю площадку."""

    title: str = Field(..., description="Заголовок без эмодзи и кликбейта")
    lead: str = Field(..., description="Вводный абзац / лид")
    body_markdown: str = Field(
        ..., description="Основной текст с подзаголовками Markdown"
    )
    cta: str = Field(..., description="Нативная подпись со ссылкой на канал")
    tags: list[str] = Field(default_factory=list, description="Теги для площадки")
    full_copy_text: str = Field(
        default="", description="Собранный готовый текст для вставки в редактор"
    )
    published: bool = Field(
        default=False, description="Отметка о фактической публикации на площадке"
    )
    published_at: str | None = Field(
        default=None, description="ISO-время отметки о публикации на площадке"
    )


class PostExternalAdaptations(BaseModel):
    """Пакет адаптаций поста под Пикабу и Яндекс Дзен."""

    channel_url: str
    generated_at: str
    pikabu: PlatformAdaptationPayload
    dzen: PlatformAdaptationPayload


class DistributionCandidateResponse(BaseModel):
    """Пост-кандидат для внешнего посева (отсортирован по вовлечённости)."""

    post_id: int
    channel_id: int
    channel_name: str
    title: str
    category: str
    published_at: datetime | None = None
    post_url: str | None = None
    cover_url: str | None = None
    views: int = 0
    views_24h: int | None = None
    button_clicks: int = 0
    viral_score: float = 0.0
    source_excerpt: str = ""
    has_adaptations: bool = False
    pikabu_published: bool = False
    dzen_published: bool = False
    adaptations: PostExternalAdaptations | None = None


class AdaptPostRequest(BaseModel):
    """Запрос на генерацию адаптаций под Пикабу и Дзен."""

    force: bool = False
    channel_url: str | None = None


class SaveAdaptationsRequest(BaseModel):
    """Ручное сохранение отредактированных текстов Пикабу и Дзена."""

    channel_url: str
    pikabu: PlatformAdaptationPayload
    dzen: PlatformAdaptationPayload


class TogglePlatformPublishedRequest(BaseModel):
    """Переключение отметки «Выложено на Пикабу / в Дзен»."""

    platform: Literal["pikabu", "dzen"]
    published: bool


class AdaptTaskStatusResponse(BaseModel):
    """Статус фоновой генерации адаптаций поста под Пикабу и Дзен."""

    post_id: int
    status: Literal["idle", "running", "completed", "failed"]
    detail: str | None = None
    candidate: DistributionCandidateResponse | None = None
