"""Проверка миграции 055: анти-ИИ промпты написания в духе Сергея Минаева."""

import importlib.util
from pathlib import Path

from pytest_mock import MockerFixture
from sqlalchemy import create_engine, text


def test_upgrade_055_updates_writing_prompts_and_preserves_custom_hashtags(
    mocker: MockerFixture,
) -> None:
    """Обновляет 4 промпта написания, сохраняя кастомный блок хэштегов."""
    migration = (
        Path(__file__).resolve().parents[3]
        / "alembic/versions/055_anti_ai_minaev_writing_prompts.py"
    )
    spec = importlib.util.spec_from_file_location("minaev_migration", migration)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = create_engine("sqlite://")
    custom_hashtags = "- hashtags — кастомный набор #тест\n"
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE prompt_templates (key TEXT PRIMARY KEY, "
                "template_text TEXT, template_variables TEXT, updated_at TIMESTAMP)"
            )
        )
        rows_seed = [
            ("writing.default", "Старый шаблон статьи"),
            ("writing.system_default", "Старый system default"),
            ("writing.system_paragraph", "Старый system paragraph"),
            (
                "writing.paragraph_instructions",
                f"До\n{custom_hashtags}- title — старый заголовок",
            ),
            ("writing.postcard", "Открытки не трогать"),
        ]
        for key, tpl in rows_seed:
            connection.execute(
                text(
                    "INSERT INTO prompt_templates (key, template_text) "
                    "VALUES (:key, :tpl)"
                ),
                {"key": key, "tpl": tpl},
            )
        mocker.patch.object(module.op, "get_bind", return_value=connection)
        module.upgrade()
        rows = dict(
            connection.execute(
                text("SELECT key, template_text FROM prompt_templates")
            ).fetchall()
        )
        assert rows["writing.postcard"] == "Открытки не трогать"
        assert "Минаева" in rows["writing.default"]
        assert "ANTI AI RULES" in rows["writing.default"]
        assert "Минаева" in rows["writing.system_default"]
        assert "Минаева" in rows["writing.system_paragraph"]
        assert "Минаева" in rows["writing.paragraph_instructions"]
        assert custom_hashtags in rows["writing.paragraph_instructions"]
