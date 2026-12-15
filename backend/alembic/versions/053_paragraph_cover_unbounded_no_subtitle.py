"""Switch cover generation to OpenRouter FLUX 3 Image Klein (1K) and remove text from Paragraph covers.

Revision ID: 053
Revises: 052
"""

import sqlalchemy as sa
from alembic import op

from app.domain.prompt_defaults import PROMPT_DEFAULTS

revision: str = "053"
down_revision: str = "052"
branch_labels: None = None
depends_on: None = None

_SETTINGS_OVERRIDES = {
    "cover_image_provider": "openrouter",
    "openrouter_image_model": "black-forest-labs/flux-3-image-klein",
    "openrouter_image_resolution": "1K",
}


def upgrade() -> None:
    """Обновляет шаблон image.cover_prompt и переключает генератор обложек на FLUX Klein 1K."""
    conn = op.get_bind()
    entry = PROMPT_DEFAULTS["image.cover_prompt"]
    conn.execute(
        sa.text(
            """
            UPDATE prompt_templates
            SET name = :name,
                description = :description,
                template_text = :template_text,
                channel_scope = :channel_scope,
                updated_at = NOW()
            WHERE key = :key
            """
        ),
        {
            "key": entry.key,
            "name": entry.name,
            "description": entry.description,
            "template_text": entry.template_text,
            "channel_scope": entry.channel_scope,
        },
    )

    for key, value in _SETTINGS_OVERRIDES.items():
        conn.execute(
            sa.text(
                """
                INSERT INTO settings (key, value)
                VALUES (:key, :value)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """
            ),
            {"key": key, "value": value},
        )


def downgrade() -> None:
    """No-op: settings and prompt can be adjusted in the admin panel."""
    pass
