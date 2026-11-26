"""Проверки правил дополнительных публикаций до реализации."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.domain.supplements import (
    FACT_RULES,
    NEWS_RULES,
    SupplementError,
    due_kind,
    validate_decision,
    validate_text,
)
from app.services.supplement_service import publication_text


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        ("2026-09-14T14:59:00+00:00", None),
        ("2026-09-14T15:00:00+00:00", "fact"),
        ("2026-09-16T15:00:00+00:00", "news"),
        ("2026-09-18T15:00:00+00:00", "fact"),
        ("2026-09-15T15:00:00+00:00", None),
        ("2026-09-14T21:00:00+00:00", None),
    ],
)
def test_due_kind_when_schedule_boundary_should_select_local_day(
    at: str, expected: str | None
) -> None:
    """Проверяет расписание в московском часовом поясе."""
    assert due_kind(datetime.fromisoformat(at), "18:00", [0, 4], 2) == expected


@pytest.mark.parametrize("clock", ["25:00", "18:60", "9:00", "", "18:00:00"])
def test_due_kind_when_invalid_clock_should_raise(clock: str) -> None:
    """Отклоняет неоднозначное или некорректное время."""
    with pytest.raises(SupplementError):
        due_kind(datetime.now(UTC), clock, [0, 4], 2)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "<b>Факт</b>",
        "x" * 501,
        "Эйнштейн в 1926 году объяснил, почему чаинки собираются в центре дна.",
    ],
)
def test_validate_text_when_fact_invalid_should_raise(text: str) -> None:
    """Не пропускает пустой, длинный и заголовок без объяснения."""
    with pytest.raises(SupplementError):
        validate_text(text, "fact")


def test_validate_text_when_fact_has_explanation_should_allow() -> None:
    """Факт с причиной и следствием проходит проверку."""
    validate_text(
        "Если размешать чай, чаинки сбегаются к центру дна. Вращение жидкости "
        "сильнее у стенок, и обратный поток у дна несёт их внутрь. Та же физика "
        "закручивает изгибы рек.",
        "fact",
    )


def test_validate_text_when_decimal_should_keep_single_sentence() -> None:
    """Десятичная точка не разделяет предложения."""
    validate_text(
        "Измеренное значение составило 3.14 единицы. Исследователи повторили "
        "опыт трижды и получили такой же результат. Все три лаборатории "
        "подтвердили эту цифру без каких-либо поправок.",
        "fact",
    )


def test_validate_text_when_fact_is_expert_level_should_raise() -> None:
    """Не пропускает отклонённую редактором перегруженную формулировку."""
    with pytest.raises(SupplementError, match="простыми словами"):
        validate_text(
            "Физики из Университета Карнеги-Меллона обнаружили аномальный эффект "
            "Холла в плоскости низкоразмерной системы, показав, что электрический "
            "отклик возникает и при параллельном магнитном поле, что меняет "
            "столетнее представление. Опыт повторили в трёх лабораториях.",
            "fact",
        )


def test_validate_text_when_fact_is_plain_should_allow() -> None:
    """Пропускает короткий факт с понятным объяснением."""
    validate_text(
        "Утконос находит добычу с закрытыми глазами в мутной воде. Клюв "
        "улавливает слабые электрические сигналы мышц добычи. Так зверь "
        "охотится даже в полной темноте и тишине.",
        "fact",
    )


@pytest.mark.parametrize(
    ("state", "user", "version", "message"),
    [
        ("published", 7, 2, "mid"),
        ("awaiting", 8, 2, "mid"),
        ("awaiting", 7, 1, "mid"),
        ("awaiting", 7, 2, "other"),
    ],
)
def test_validate_decision_when_unauthorized_or_stale_should_raise(
    state: str, user: int, version: int, message: str
) -> None:
    """Защищает от чужого аккаунта, старой версии и повторного нажатия."""
    with pytest.raises(SupplementError):
        validate_decision(state, user, 7, version, 2, message, "mid")


def test_rules_ask_for_a_feeling_instead_of_a_disclaimer() -> None:
    """Финал не должен оставлять читателя с вопросом «и что?»."""
    assert "и что?" in NEWS_RULES
    assert "и что?" in FACT_RULES
    assert "ограничения" not in NEWS_RULES
    assert "это только модель" in NEWS_RULES
    assert "объясняет" in FACT_RULES
    assert "заголовок" in FACT_RULES


def test_publication_text_keeps_the_story_without_sources() -> None:
    """Ссылки остаются у редактора и не дописываются к тексту для читателя."""
    draft = SimpleNamespace(
        text="Тринадцать атомов повторили рождение частиц.",
        sources=[{"url": "https://example.org/paper", "title": "Статья"}],
    )
    assert publication_text(draft) == draft.text


def test_validate_decision_when_matching_review_should_allow() -> None:
    """Разрешает только актуальную карточку владельца."""
    validate_decision("awaiting", 7, 7, 2, 2, "mid", "mid")


@pytest.mark.parametrize("days,news", [([0, 0], 2), ([0, 7], 2), ([0, 2], 2)])
def test_due_kind_when_conflicting_days_should_raise(
    days: list[int], news: int
) -> None:
    """Не разрешает неоднозначные и выходящие за неделю дни."""
    with pytest.raises(SupplementError):
        due_kind(datetime.now(UTC), "18:00", days, news)
