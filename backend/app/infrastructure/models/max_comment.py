"""Модель комментария к посту в канале MAX."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database import Base

if TYPE_CHECKING:
    from app.infrastructure.models.channel import Channel
    from app.infrastructure.models.processed_post import ProcessedPost


class MaxComment(Base):
    """Комментарий к посту в канале MAX и состояние ответа на него."""

    __tablename__ = "max_comments"
    __table_args__ = (
        UniqueConstraint("comment_mid", name="uq_max_comments_comment_mid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    processed_post_id: Mapped[int | None] = mapped_column(
        ForeignKey("processed_posts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    post_mid: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    comment_mid: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    parent_comment_mid: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True
    )
    seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    sender_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sender_is_bot: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_own_reply: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    parent_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # new | replied | ignored | deleted
    status: Mapped[str] = mapped_column(
        String(32), default="new", nullable=False, index=True
    )

    reply_comment_mid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reply_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    reply_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    ai_draft: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_draft_tone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    auto_reply_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    comment_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    channel: Mapped[Channel] = relationship("Channel")
    processed_post: Mapped[ProcessedPost | None] = relationship("ProcessedPost")
