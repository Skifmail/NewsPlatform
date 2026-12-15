"""Balance Paragraph rubrics, tighten post length, and drop pending history queue.

Revision ID: 054
Revises: 053
"""

import json
from typing import Final

import sqlalchemy as sa
from alembic import op

from app.domain.prompt_defaults import PROMPT_DEFAULTS

revision: str = "054"
down_revision: str = "053"
branch_labels: None = None
depends_on: None = None

_PROMPT_KEYS: Final[tuple[str, ...]] = (
    "ideation.system_paragraph",
    "ideation.paragraph_extra",
    "writing.paragraph_instructions",
)
_HASHTAG_START: Final[str] = "- hashtags"
_HASHTAG_END: Final[str] = "- title"


def upgrade() -> None:
    """Обновляет промпты баланса рубрик/длины и очищает pending-очередь канала 7."""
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
                """
                UPDATE prompt_templates
                SET template_text = :template_text,
                    updated_at = CURRENT_TIMESTAMP
                WHERE key = :key
                """
            ),
            {"key": key, "template_text": template},
        )

    # Убираем pending-элементы из topic_queue канала ПАРАГРАФ (МАКС), оставляя published
    # для антиповтора, чтобы канал сразу перешёл на сбалансированную авто-идеацию.
    rows = conn.execute(
        sa.text(
            "SELECT id, topic_queue FROM channels "
            "WHERE platform = 'max' AND lower(name) LIKE '%параграф%' "
            "AND topic_queue IS NOT NULL"
        )
    ).mappings().all()
    for row in rows:
        try:
            items = json.loads(row["topic_queue"])
        except (ValueError, TypeError):
            continue
        if not isinstance(items, list):
            continue
        kept = [item for item in items if item.get("status") == "published"]
        conn.execute(
            sa.text("UPDATE channels SET topic_queue = :q WHERE id = :id"),
            {"id": row["id"], "q": json.dumps(kept, ensure_ascii=False)},
        )


def downgrade() -> None:
    """No-op."""
    pass
