"""Tests for the quiz strategies, the factory and answer checking."""

from __future__ import annotations

import random

import pytest

from data_loader import Flashcard
from quiz_engine import (
    AdaptiveMode,
    LimitedMode,
    QuizMode,
    QuizSession,
    RandomMode,
    SequentialMode,
    available_modes,
    create_quiz_mode,
    is_correct,
    normalize_answer,
)


def drain(mode: QuizMode) -> list[Flashcard]:
    """Ask every card, answering all correctly, and return the order."""
    asked = []
    while (card := mode.next_card()) is not None:
        asked.append(card)
        mode.record_result(card, True)
    return asked


def test_quiz_mode_factory(cards: list[Flashcard]) -> None:
    """The factory returns the right strategy for each name."""
    assert isinstance(create_quiz_mode("sequential", cards), SequentialMode)
    assert isinstance(create_quiz_mode("random", cards), RandomMode)
    assert isinstance(create_quiz_mode("adaptive", cards), AdaptiveMode)
    assert isinstance(create_quiz_mode("  ADAPTIVE ", cards), AdaptiveMode)
    for name in available_modes():
        assert isinstance(create_quiz_mode(name, cards), QuizMode)


def test_quiz_mode_factory_unknown_name(cards: list[Flashcard]) -> None:
    """An unknown mode name is rejected with the list of valid names."""
    with pytest.raises(ValueError, match="sequential, random, adaptive"):
        create_quiz_mode("alphabetical", cards)


def test_quiz_mode_requires_cards() -> None:
    """A strategy cannot be built for an empty deck."""
    with pytest.raises(ValueError, match="at least one card"):
        SequentialMode([])


def test_sequential_mode_keeps_file_order(cards: list[Flashcard]) -> None:
    """Sequential mode asks every card once, in order."""
    assert drain(SequentialMode(cards)) == cards


def test_random_mode_is_a_permutation(cards: list[Flashcard]) -> None:
    """Random mode asks every card exactly once."""
    asked = drain(RandomMode(cards, rng=random.Random(1)))
    assert sorted(asked, key=lambda c: c.front) == cards


def test_random_mode_seed_is_repeatable() -> None:
    """The same seed gives the same order; the deck itself is not changed."""
    deck = [Flashcard(str(i), str(i)) for i in range(20)]
    first = drain(RandomMode(deck, rng=random.Random(42)))
    second = drain(RandomMode(deck, rng=random.Random(42)))
    assert first == second
    assert first != deck
    assert deck == [Flashcard(str(i), str(i)) for i in range(20)]


def test_adaptive_mode_behavior(cards: list[Flashcard]) -> None:
    """A missed card comes back before new cards, but not twice in a row."""
    api, cpu, dns = cards
    mode = AdaptiveMode(cards)

    assert mode.next_card() == api
    mode.record_result(api, False)  # miss API

    # API was just asked, so a new card comes first...
    assert mode.next_card() == cpu
    mode.record_result(cpu, True)

    # ...then the missed card is prioritised over the unseen DNS.
    assert mode.next_card() == api
    mode.record_result(api, True)  # now answered correctly

    assert mode.next_card() == dns
    mode.record_result(dns, True)
    assert mode.next_card() is None


def test_adaptive_mode_prioritises_most_missed(cards: list[Flashcard]) -> None:
    """With several missed cards, the one missed most often comes first."""
    api, cpu, dns = cards
    mode = AdaptiveMode(cards)
    for expected, correct in [(api, False), (cpu, False), (api, False)]:
        assert mode.next_card() == expected
        mode.record_result(expected, correct)
    # API has 2 misses, CPU has 1, but API was just asked -> CPU.
    assert mode.next_card() == cpu
    mode.record_result(cpu, True)
    assert mode.next_card() == api


def test_adaptive_mode_repeats_last_card_when_alone() -> None:
    """With one card left to review, it is asked again even if just asked."""
    only = Flashcard("Q", "A")
    mode = AdaptiveMode([only])
    assert mode.next_card() == only
    mode.record_result(only, False)
    assert mode.next_card() == only
    mode.record_result(only, True)
    assert mode.next_card() is None


def test_adaptive_mode_stops_at_max_questions(cards: list[Flashcard]) -> None:
    """A user who always answers wrong cannot loop forever."""
    mode = AdaptiveMode(cards)
    asked = 0
    while (card := mode.next_card()) is not None:
        mode.record_result(card, False)
        asked += 1
    assert asked == len(cards) * 3

    custom = AdaptiveMode(cards, max_questions=2)
    assert custom.next_card() is not None
    assert custom.next_card() is not None
    assert custom.next_card() is None


def test_adaptive_mode_rejects_bad_max_questions(cards: list[Flashcard]) -> None:
    """max_questions must be positive."""
    with pytest.raises(ValueError):
        AdaptiveMode(cards, max_questions=0)


def test_adaptive_mode_uses_prior_misses(cards: list[Flashcard]) -> None:
    """Cards missed in earlier sessions are asked first."""
    mode = AdaptiveMode(cards, prior_misses={cards[2].key: 5, cards[1].key: 1})
    assert [c.front for c in drain(mode)] == ["DNS", "CPU", "API"]


def test_adaptive_mode_handles_duplicate_cards() -> None:
    """Identical cards are tracked separately by position."""
    twin = Flashcard("Q", "A")
    mode = AdaptiveMode([twin, twin])
    assert len(drain(mode)) == 2


def test_adaptive_mode_ignores_result_for_other_card(cards: list[Flashcard]) -> None:
    """A result for a card that was not just asked changes nothing."""
    mode = AdaptiveMode(cards)
    mode.record_result(cards[0], False)  # nothing asked yet
    assert mode.next_card() == cards[0]
    mode.record_result(cards[2], False)  # wrong card
    mode.record_result(cards[0], True)
    assert drain(mode) == cards[1:]


def test_limited_mode_caps_any_mode(cards: list[Flashcard]) -> None:
    """The decorator stops after the limit and forwards results."""
    inner = AdaptiveMode(cards)
    limited = LimitedMode(inner, 2)
    first = limited.next_card()
    assert first == cards[0]
    limited.record_result(first, False)
    assert limited.next_card() == cards[1]
    assert limited.next_card() is None
    # The inner adaptive mode received the miss and still wants to review it.
    assert inner.next_card() == cards[0]


def test_limited_mode_larger_than_deck(cards: list[Flashcard]) -> None:
    """A limit bigger than the deck just asks every card."""
    assert drain(LimitedMode(SequentialMode(cards), 10)) == cards


def test_limited_mode_rejects_bad_limit(cards: list[Flashcard]) -> None:
    """The limit must be positive."""
    with pytest.raises(ValueError):
        LimitedMode(SequentialMode(cards), 0)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Domain Name System", True),
        ("domain name system", True),
        ("  DOMAIN   name system ", True),
        ("Domain Name", False),
        ("", False),
    ],
)
def test_is_correct_is_case_insensitive(answer: str, expected: bool) -> None:
    """Answers match regardless of case and extra spaces."""
    assert is_correct(answer, Flashcard("DNS", "Domain Name System")) is expected


def test_normalize_answer() -> None:
    """Normalisation lowercases and collapses spaces."""
    assert normalize_answer("  Hello\tWORLD ") == "hello world"


def test_session_summary_counts(cards: list[Flashcard]) -> None:
    """The summary counts answers and lists each missed term once."""
    session = QuizSession(SequentialMode(cards))
    session.submit_answer(cards[0], "wrong")
    session.submit_answer(cards[1], "central processing unit")
    session.submit_answer(cards[0], "still wrong")
    summary = session.summary()
    assert (summary.total, summary.correct, summary.incorrect) == (3, 1, 2)
    assert summary.missed_terms == ("API",)
    assert summary.accuracy == pytest.approx(33.333, rel=1e-3)
    assert session.miss_counts() == {"API -> Application Programming Interface": 2}


def test_empty_session_accuracy_is_zero(cards: list[Flashcard]) -> None:
    """No answers means 0% accuracy, not a division by zero."""
    assert QuizSession(SequentialMode(cards)).summary().accuracy == 0.0


def test_card_key_distinguishes_same_front() -> None:
    """Cards with the same front but different backs have different keys."""
    river = Flashcard("bank", "river edge")
    money = Flashcard("bank", "money place")
    assert river.key != money.key
    session = QuizSession(SequentialMode([river, money]))
    session.submit_answer(river, "x")
    session.submit_answer(money, "money place")
    assert session.miss_counts() == {"bank -> river edge": 1}
    # Saved history for one "bank" card only moves that card forward.
    mode = AdaptiveMode([money, river], prior_misses=session.miss_counts())
    assert mode.next_card() == river
