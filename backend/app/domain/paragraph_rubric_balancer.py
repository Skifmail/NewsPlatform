"""Детерминированный балансировщик рубрик для канала «ПАРАГРАФ».

По данным аналитики 278 постов:
- ``everyday_object`` («физика привычных вещей») — 175% VR, 24 клика по кнопкам;
- ``error`` («инженерные ошибки и физические сбои») — 30.4% VR24, 10.8 клика;
- ``science`` («природные и физические загадки») — 27.4% VR24, 9.0 кликов;
- ``history`` («история и даты») — 25.9% VR24, 6.6 клика (при доле >30% сажает охват).

Модуль вычисляет следующую целевую рубрику по фактическим ``article_meta.category``
последних постов, чтобы модель не скатывалась в монотонную ``history``.
"""

from typing import Final

_RUBRIC_TARGETS: Final[tuple[tuple[str, float, str], ...]] = (
    (
        "everyday_object",
        0.30,
        "неожиданная физика, устройство и инженерный секрет привычной вещи вокруг нас "
        "(как дверь самолёта, сетка микроволновки, оранжевый чёрный ящик, зазоры рельсов)",
    ),
    (
        "error",
        0.30,
        "реальная инженерная ошибка, просчёт или технический сбой с понятным "
        "физическим механизмом и конкретными последствиями",
    ),
    (
        "science",
        0.25,
        "природная, физическая или биологическая загадка / парадокс с наблюдаемым "
        "механизмом и точными цифрами",
    ),
    (
        "history",
        0.15,
        "исторический парадокс или странное инженерное решение (НЕ календарная дата "
        "и НЕ сухой биографический очерк)",
    ),
)

_KNOWN_CATEGORIES: Final[frozenset[str]] = frozenset(
    key for key, _, _ in _RUBRIC_TARGETS
)


def select_next_paragraph_rubric(
    recent_categories: list[str],
) -> tuple[str, str, list[str]]:
    """Выбирает целевую рубрику и список временно запрещённых рубрик.

    Args:
        recent_categories: категории последних постов от новых к старым.

    Returns:
        tuple[str, str, list[str]]: (ключ целевой рубрики, описание, запрещённые).
    """
    cleaned = [
        c.strip().lower()
        for c in recent_categories
        if c and c.strip().lower() in _KNOWN_CATEGORIES
    ]
    window = cleaned[:6]
    last_four = cleaned[:4]

    blocked: list[str] = []
    if window:
        # Никогда не ставим одну и ту же рубрику два выпуска подряд.
        blocked.append(window[0])

    # Если history уже была хотя бы раз за последние 4 выпуска — блокируем её.
    if "history" in last_four and "history" not in blocked:
        blocked.append("history")

    for key, _, _ in _RUBRIC_TARGETS:
        if window.count(key) >= 2 and key not in blocked:
            blocked.append(key)

    n = max(len(window), 1)
    best_key, _, best_desc = _RUBRIC_TARGETS[0]
    best_deficit = -999.0
    for idx, (key, weight, desc) in enumerate(_RUBRIC_TARGETS):
        if key in blocked and len(blocked) < len(_RUBRIC_TARGETS):
            continue
        actual_share = window.count(key) / n if cleaned else 0.0
        # Небольшой приоритет по порядку _RUBRIC_TARGETS при равном дефиците.
        deficit = (weight - actual_share) - idx * 0.001
        if deficit > best_deficit:
            best_deficit = deficit
            best_key = key
            best_desc = desc

    return best_key, best_desc, blocked


def build_paragraph_rubric_directive(recent_categories: list[str]) -> str:
    """Формирует жёсткую инструкцию выбора рубрики для промпта идеации.

    Args:
        recent_categories: категории последних статей от новых к старым.

    Returns:
        str: текстовый блок для добавления к промпту (или пустая строка).
    """
    if not recent_categories:
        return ""
    target_key, target_desc, blocked = select_next_paragraph_rubric(recent_categories)
    recent_str = ", ".join(recent_categories[:6])
    blocked_filtered = [b for b in blocked if b != target_key]
    blocked_line = (
        f"\nЗАПРЕЩЕНО выбирать в этом выпуске рубрики: {', '.join(blocked_filtered)}."
        if blocked_filtered
        else ""
    )
    return (
        "БАЛАНС РУБРИК (обязательное правило редакции):\n"
        f"Последние выпуски канала имели рубрики (от новых к старым): {recent_str}.\n"
        f"ДЛЯ ЭТОГО ВЫПУСКА ОБЯЗАТЕЛЬНО ВЫБЕРИ ТЕМУ ИЗ РУБРИКИ «{target_key}»: "
        f"{target_desc}.{blocked_line}"
    )
