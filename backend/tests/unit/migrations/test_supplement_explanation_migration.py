"""Проверка обновления правил короткого факта."""

import importlib.util
from pathlib import Path

from pytest_mock import MockerFixture
from sqlalchemy import create_engine, text


def test_upgrade_when_old_fact_rules_should_require_explanation(
    mocker: MockerFixture,
) -> None:
    """Меняет только прежние правила факта, не затрагивая пользовательские."""
    migration = (
        Path(__file__).resolve().parents[3]
        / "alembic/versions/052_supplement_explanation.py"
    )
    spec = importlib.util.spec_from_file_location("explanation_migration", migration)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE supplement_configs (channel_id INTEGER PRIMARY KEY, "
                "fact_rules TEXT)"
            )
        )
        for channel_id, value in [
            (7, module._OLD_FACT_RULES),
            (9, "Мои собственные правила"),
        ]:
            connection.execute(
                text(
                    "INSERT INTO supplement_configs (channel_id,fact_rules) "
                    "VALUES (:channel_id,:value)"
                ),
                {"channel_id": channel_id, "value": value},
            )
        mocker.patch.object(module.op, "execute", side_effect=connection.execute)
        module.upgrade()
        rows = dict(
            connection.execute(
                text("SELECT channel_id, fact_rules FROM supplement_configs")
            ).all()
        )
        assert rows[7] == module._NEW_FACT_RULES
        assert "объясняет" in rows[7]
        assert rows[9] == "Мои собственные правила"
        module.upgrade()
        assert (
            dict(
                connection.execute(
                    text("SELECT channel_id, fact_rules FROM supplement_configs")
                ).all()
            )
            == rows
        )
