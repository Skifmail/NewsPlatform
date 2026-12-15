"""Create max_comments table for MAX channel comments and AI/manual replies.

Revision ID: 056
Revises: 055
"""

import sqlalchemy as sa

from alembic import op

revision: str = "056"
down_revision: str = "055"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    """Создаёт таблицу max_comments."""
    op.create_table(
        "max_comments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("channel_id", sa.Integer(), nullable=False),
        sa.Column("processed_post_id", sa.Integer(), nullable=True),
        sa.Column("post_mid", sa.String(length=255), nullable=False),
        sa.Column("comment_mid", sa.String(length=255), nullable=False),
        sa.Column("parent_comment_mid", sa.String(length=255), nullable=True),
        sa.Column("seq", sa.BigInteger(), nullable=True),
        sa.Column("sender_user_id", sa.BigInteger(), nullable=True),
        sa.Column("sender_name", sa.String(length=255), nullable=True),
        sa.Column("sender_username", sa.String(length=255), nullable=True),
        sa.Column(
            "sender_is_bot",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_own_reply",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("parent_text", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="new"),
        sa.Column("reply_comment_mid", sa.String(length=255), nullable=True),
        sa.Column("reply_text", sa.Text(), nullable=True),
        sa.Column("reply_mode", sa.String(length=16), nullable=True),
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_draft", sa.Text(), nullable=True),
        sa.Column("ai_draft_tone", sa.String(length=32), nullable=True),
        sa.Column("auto_reply_error", sa.Text(), nullable=True),
        sa.Column(
            "comment_created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["processed_post_id"], ["processed_posts.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("comment_mid", name="uq_max_comments_comment_mid"),
    )
    op.create_index("ix_max_comments_channel_id", "max_comments", ["channel_id"])
    op.create_index(
        "ix_max_comments_processed_post_id", "max_comments", ["processed_post_id"]
    )
    op.create_index("ix_max_comments_post_mid", "max_comments", ["post_mid"])
    op.create_index("ix_max_comments_comment_mid", "max_comments", ["comment_mid"])
    op.create_index(
        "ix_max_comments_parent_comment_mid", "max_comments", ["parent_comment_mid"]
    )
    op.create_index("ix_max_comments_status", "max_comments", ["status"])
    op.create_index(
        "ix_max_comments_comment_created_at", "max_comments", ["comment_created_at"]
    )


def downgrade() -> None:
    """Удаляет таблицу max_comments."""
    op.drop_table("max_comments")
