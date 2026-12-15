"""Tests for deterministic Paragraph rubric balancing."""

from app.domain.paragraph_rubric_balancer import (
    build_paragraph_rubric_directive,
    select_next_paragraph_rubric,
)


def test_select_next_rubric_breaks_history_streak_with_everyday_object() -> None:
    target, desc, blocked = select_next_paragraph_rubric(
        ["history", "history", "history", "science", "history"]
    )
    assert target == "everyday_object"
    assert "привычной вещи" in desc
    assert "history" in blocked


def test_select_next_rubric_never_repeats_previous_category() -> None:
    target, _, blocked = select_next_paragraph_rubric(["everyday_object", "history"])
    assert "everyday_object" in blocked
    assert "history" in blocked
    assert target == "error"


def test_build_directive_mentions_target_and_blocked() -> None:
    text = build_paragraph_rubric_directive(["history", "error", "history"])
    assert "БАЛАНС РУБРИК" in text
    assert "everyday_object" in text
    assert "history" in text
