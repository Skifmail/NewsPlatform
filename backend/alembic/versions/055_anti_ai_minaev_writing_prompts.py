"""Anti-AI Discover/SEO writing prompts with Sergey Minaev editorial voice.

Revision ID: 055
Revises: 054
"""

import json
from typing import Final

import sqlalchemy as sa

from alembic import op
from app.domain.prompt_defaults import PROMPT_DEFAULTS

revision: str = "055"
down_revision: str = "054"
branch_labels: None = None
depends_on: None = None

_PROMPT_KEYS: Final[tuple[str, ...]] = (
    "writing.default",
    "writing.system_default",
    "writing.system_paragraph",
    "writing.paragraph_instructions",
)
_HASHTAG_START: Final[str] = "- hashtags"
_HASHTAG_END: Final[str] = "- title"


def upgrade() -> None:
    """Обновляет промпты написания статей на анти-ИИ подачу в духе Сергея Минаева."""
    conn = op.get_bind()

    for key in _PROMPT_KEYS:
        current = conn.execute(
            sa.text("SELECT template_text FROM prompt_templates WHERE key = :key"),
            {"key": key},
        ).scalar_one_or_none()
        if current is None:
            continue
        entry = PROMPT_DEFAULTS[key]
        template = entry.template_text
        if key == "writing.paragraph_instructions":
            start = current.find(_HASHTAG_START)
            end = current.find(_HASHTAG_END, start)
            if start >= 0 and end > start:
                new_start = template.index(_HASHTAG_START)
                new_end = template.index(_HASHTAG_END, new_start)
                template = (
                    template[:new_start] + current[start:end] + template[new_end:]
                )
        conn.execute(
            sa.text(
                "UPDATE prompt_templates SET template_text = :template, "
                "template_variables = :variables, updated_at = CURRENT_TIMESTAMP "
                "WHERE key = :key"
            ),
            {
                "key": key,
                "template": template,
                "variables": json.dumps(entry.template_variables),
            },
        )


def downgrade() -> None:
    """No-op."""
    pass
