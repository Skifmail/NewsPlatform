"""Pydantic-схемы API комментариев MAX, ручных и автоматических ИИ-ответов."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

CommentReplyTone = Literal["editorial", "witty", "friendly", "factual"]
CommentStatusFilter = Literal["new", "replied", "ignored", "deleted", "all"]


class MaxThreadMessageItem(BaseModel):
    """Одна реплика в общей ветке обсуждения под постом MAX."""

    id: int
    comment_mid: str
    sender_name: str
    is_own_reply: bool = False
    text: str
    created_at: datetime


class MaxCommentSettingsResponse(BaseModel):
    """Настройки режима работы с комментариями MAX."""

    auto_reply_enabled: bool = Field(
        default=False,
        description="Включён ли автоматический ИИ-ответ на новые комментарии",
    )
    auto_reply_tone: CommentReplyTone = Field(
        default="editorial",
        description="Тон автоматического ответа по умолчанию",
    )
    webhook_subscribed: bool = Field(
        default=False,
        description="Подписан ли Webhook MAX на события комментариев",
    )
    bot_name: str | None = Field(
        default=None,
        description="Имя бота-администратора, от имени которого отправляются ответы",
    )


class UpdateMaxCommentSettingsRequest(BaseModel):
    """Запрос обновления режима автоответа и тона ИИ."""

    auto_reply_enabled: bool
    auto_reply_tone: CommentReplyTone = "editorial"


class MaxCommentsSummaryResponse(BaseModel):
    """Сводка для бейджа в сайдбаре и шапки страницы."""

    unread_count: int = 0
    replied_count: int = 0
    total_count: int = 0
    auto_reply_enabled: bool = False


class MaxCommentItemResponse(BaseModel):
    """Карточка одного комментария MAX с контекстом поста и ответом."""

    id: int
    channel_id: int
    channel_name: str
    processed_post_id: int | None = None
    post_mid: str
    post_title: str
    post_excerpt: str = ""
    post_url: str | None = None

    comment_mid: str
    parent_comment_mid: str | None = None
    parent_text: str | None = None

    sender_user_id: int | None = None
    sender_name: str
    sender_username: str | None = None
    sender_is_bot: bool = False
    is_own_reply: bool = False

    text: str
    status: str

    reply_comment_mid: str | None = None
    reply_text: str | None = None
    reply_mode: str | None = None
    replied_at: datetime | None = None

    ai_draft: str | None = None
    ai_draft_tone: str | None = None
    auto_reply_error: str | None = None

    comment_created_at: datetime
    thread_comments: list[MaxThreadMessageItem] = Field(default_factory=list)


class ReplyToMaxCommentRequest(BaseModel):
    """Ручная отправка ответа на комментарий в MAX."""

    text: str = Field(..., min_length=1, max_length=4000)


class GenerateCommentAiDraftRequest(BaseModel):
    """Запрос генерации черновика ответа через ИИ."""

    tone: CommentReplyTone = "editorial"
    custom_hint: str | None = Field(default=None, max_length=500)


class CommentAiDraftStatusResponse(BaseModel):
    """Статус фоновой ИИ-генерации черновика ответа."""

    comment_id: int
    status: Literal["idle", "running", "completed", "failed"]
    draft: str | None = None
    detail: str | None = None
    comment: MaxCommentItemResponse | None = None


class ToggleCommentIgnoredRequest(BaseModel):
    """Скрытие/возврат комментария из очереди на ответ."""

    ignored: bool


class SyncMaxCommentsResponse(BaseModel):
    """Результат синхронизации комментариев из MAX API."""

    scanned_posts: int
    imported_or_updated: int
    webhook_subscribed: bool
