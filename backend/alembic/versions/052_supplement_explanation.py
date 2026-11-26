"""Короткий факт объясняет суть, а не остаётся заголовком.

Revision ID: 052
Revises: 051
"""

from typing import Final

import sqlalchemy as sa

from alembic import op

revision: str = "052"
down_revision: str = "051"
branch_labels: None = None
depends_on: None = None

_OLD_FACT_RULES: Final = (
    "Один самостоятельный факт, одно предложение из 12–22 слов. "
    "Одна ясная картина простыми словами. "
    "Предложение оставляет удивление или ощущение масштаба, а не вопрос «и что?»."
)
_NEW_FACT_RULES: Final = (
    "Один самостоятельный факт из двух-трёх коротких предложений, всего 24–50 слов. "
    "Первое предложение — конкретная удивительная картина или результат. "
    "Второе объясняет, почему это происходит: причина, механизм или следствие "
    "простыми словами. Не присылай один заголовок без объяснения: читатель "
    "должен понять суть за 10 секунд и удивиться. "
    "Одна мысль в предложении, термин сразу объясняется. "
    "Финал оставляет удивление или ощущение масштаба, а не вопрос «и что?»."
)


def upgrade() -> None:
    """Заменяет правила факта на история с объяснением."""
    configs = sa.table(
        "supplement_configs",
        sa.column("fact_rules", sa.Text()),
    )
    op.execute(
        configs.update()
        .where(configs.c.fact_rules == _OLD_FACT_RULES)
        .values(fact_rules=_NEW_FACT_RULES)
    )


def downgrade() -> None:
    """Возвращает прежние правила факта."""
    configs = sa.table(
        "supplement_configs",
        sa.column("fact_rules", sa.Text()),
    )
    op.execute(
        configs.update()
        .where(configs.c.fact_rules == _NEW_FACT_RULES)
        .values(fact_rules=_OLD_FACT_RULES)
    )
