"""Quiz logic: question-ordering strategies, a factory, and the session.

Design patterns used here:

* **Strategy** - :class:`QuizMode` is the abstract strategy that decides which
  card comes next. :class:`SequentialMode`, :class:`RandomMode` and
  :class:`AdaptiveMode` are interchangeable concrete strategies, so the quiz
  loop never needs ``if mode == ...`` branches.
* **Factory** - :func:`create_quiz_mode` builds the right strategy from the
  name given on the command line, using a registry of mode classes.
* **Decorator** - :class:`LimitedMode` wraps any mode to cap the number of
  questions (``--limit``) without changing the modes themselves.

This module does no printing or reading of input; the quiz loop talks to the
user only through the :class:`QuizUI` protocol, which keeps the logic testable.
"""

from __future__ import annotations

import logging
import random
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Protocol

from data_loader import Flashcard

logger = logging.getLogger(__name__)

EXIT_COMMAND = "exit"
ADAPTIVE_MAX_QUESTIONS_FACTOR = 3


def normalize_answer(text: str) -> str:
    """Normalise an answer for comparison.

    Comparison ignores case, leading/trailing spaces and repeated inner spaces,
    so ``"  Domain   name System"`` matches ``"Domain Name System"``.

    Args:
        text: Raw text typed by the user or stored on a card.

    Returns:
        The normalised text.
    """
    return " ".join(text.split()).casefold()


def is_correct(answer: str, card: Flashcard) -> bool:
    """Return ``True`` if ``answer`` matches the card's back (case-insensitive).

    Args:
        answer: What the user typed.
        card: The card being asked.

    Returns:
        Whether the answer is correct.
    """
    return normalize_answer(answer) == normalize_answer(card.back)


# --------------------------------------------------------------------------
# Strategy pattern: how the next card is chosen
# --------------------------------------------------------------------------


class QuizMode(ABC):
    """Abstract strategy that decides the order in which cards are asked."""

    name: ClassVar[str] = ""

    def __init__(self, cards: Sequence[Flashcard]) -> None:
        """Store a copy of the deck.

        Args:
            cards: The cards to quiz on. Must not be empty.

        Raises:
            ValueError: If ``cards`` is empty.
        """
        if not cards:
            raise ValueError("A quiz needs at least one card.")
        self._cards: list[Flashcard] = list(cards)

    @abstractmethod
    def next_card(self) -> Flashcard | None:
        """Return the next card to ask, or ``None`` when the quiz is over."""

    def record_result(self, card: Flashcard, correct: bool) -> None:
        """Tell the strategy how the last card went.

        The default does nothing; strategies that adapt override it.

        Args:
            card: The card that was just answered.
            correct: Whether the answer was correct.
        """


class SequentialMode(QuizMode):
    """Ask every card once, in file order."""

    name = "sequential"

    def __init__(self, cards: Sequence[Flashcard]) -> None:
        """Start at the first card.

        Args:
            cards: The cards to quiz on.
        """
        super().__init__(cards)
        self._position = 0

    def next_card(self) -> Flashcard | None:
        """Return the next card in order, or ``None`` after the last one."""
        if self._position >= len(self._cards):
            return None
        card = self._cards[self._position]
        self._position += 1
        return card


class RandomMode(QuizMode):
    """Ask every card once, in a shuffled order."""

    name = "random"

    def __init__(
        self, cards: Sequence[Flashcard], rng: random.Random | None = None
    ) -> None:
        """Shuffle a copy of the deck.

        Args:
            cards: The cards to quiz on.
            rng: Random generator; pass a seeded one for repeatable order.
        """
        super().__init__(cards)
        self._order: list[Flashcard] = list(self._cards)
        (rng or random.Random()).shuffle(self._order)
        self._position = 0

    def next_card(self) -> Flashcard | None:
        """Return the next shuffled card, or ``None`` after the last one."""
        if self._position >= len(self._order):
            return None
        card = self._order[self._position]
        self._position += 1
        return card


class AdaptiveMode(QuizMode):
    """Prioritise the cards the user gets wrong.

    Rules:

    1. A missed card goes into a "to review" pool. Whenever the pool is not
       empty, the card in it with the most misses is asked next.
    2. The same card is never asked twice in a row while another card is
       available, so the user cannot just retype the answer they were shown.
    3. A card leaves the pool once it is answered correctly.
    4. Cards with more misses in earlier sessions (``prior_misses``, keyed by
       :attr:`Flashcard.key`) are asked
       first among the cards not seen yet.
    5. The quiz ends when every card has been answered correctly once, or
       after ``max_questions`` questions so it can never loop forever.

    Cards are tracked by their position in the deck, so two identical cards
    are still treated as separate cards.
    """

    name = "adaptive"

    def __init__(
        self,
        cards: Sequence[Flashcard],
        prior_misses: Mapping[str, int] | None = None,
        max_questions: int | None = None,
    ) -> None:
        """Order unseen cards and set the question limit.

        Args:
            cards: The cards to quiz on.
            prior_misses: Misses per :attr:`Flashcard.key` from earlier sessions.
            max_questions: Upper bound on questions. Defaults to three times
                the deck size.

        Raises:
            ValueError: If ``max_questions`` is lower than 1.
        """
        super().__init__(cards)
        if max_questions is not None and max_questions < 1:
            raise ValueError("max_questions must be at least 1.")
        history = prior_misses or {}
        # sorted() is stable, so cards with equal history keep file order.
        ordered = sorted(
            range(len(self._cards)),
            key=lambda i: -history.get(self._cards[i].key, 0),
        )
        self._unseen: deque[int] = deque(ordered)
        self._to_review: dict[int, int] = {}
        self._last_index: int | None = None
        self._asked = 0
        self._max_questions = max_questions or (
            len(self._cards) * ADAPTIVE_MAX_QUESTIONS_FACTOR
        )

    def next_card(self) -> Flashcard | None:
        """Return the most-missed card to review, else the next unseen card."""
        if self._asked >= self._max_questions:
            return None
        index = self._choose_index()
        if index is None:
            return None
        self._last_index = index
        self._asked += 1
        return self._cards[index]

    def _choose_index(self) -> int | None:
        """Pick the deck position of the next card, following the class rules."""
        candidates = [i for i in self._to_review if i != self._last_index]
        if candidates:
            # max() keeps the first of equal counts: the earliest missed card.
            return max(candidates, key=lambda i: self._to_review[i])
        if self._unseen:
            return self._unseen.popleft()
        if self._to_review:
            # Only the card just asked is left, so ask it again.
            return next(iter(self._to_review))
        return None

    def record_result(self, card: Flashcard, correct: bool) -> None:
        """Update the review pool for the card that was just asked.

        Args:
            card: The card that was just answered.
            correct: Whether the answer was correct.
        """
        index = self._last_index
        if index is None or self._cards[index] != card:
            logger.debug("Ignoring result for a card that was not just asked.")
            return
        if correct:
            self._to_review.pop(index, None)
        else:
            self._to_review[index] = self._to_review.get(index, 0) + 1


class LimitedMode(QuizMode):
    """Decorator that stops any other mode after a number of questions.

    It wraps a :class:`QuizMode` and forwards every call to it, adding only
    the limit. This is the **Decorator** pattern: ``--limit`` works with every
    mode without changing any of them.
    """

    name = "limited"

    def __init__(self, inner: QuizMode, limit: int) -> None:
        """Wrap ``inner`` so it asks at most ``limit`` questions.

        Args:
            inner: The mode to wrap.
            limit: Maximum number of questions (at least 1).

        Raises:
            ValueError: If ``limit`` is lower than 1.
        """
        if limit < 1:
            raise ValueError("The question limit must be at least 1.")
        # The inner mode already holds the cards; no need to call super().
        self._inner = inner
        self._limit = limit
        self._asked = 0

    def next_card(self) -> Flashcard | None:
        """Return the inner mode's next card until the limit is reached."""
        if self._asked >= self._limit:
            return None
        card = self._inner.next_card()
        if card is not None:
            self._asked += 1
        return card

    def record_result(self, card: Flashcard, correct: bool) -> None:
        """Forward the result to the inner mode.

        Args:
            card: The card that was just answered.
            correct: Whether the answer was correct.
        """
        self._inner.record_result(card, correct)


# --------------------------------------------------------------------------
# Factory pattern: build a strategy from its name
# --------------------------------------------------------------------------

MODE_REGISTRY: dict[str, type[QuizMode]] = {
    SequentialMode.name: SequentialMode,
    RandomMode.name: RandomMode,
    AdaptiveMode.name: AdaptiveMode,
}


def available_modes() -> list[str]:
    """Return the names of all quiz modes, for argparse ``choices``."""
    return list(MODE_REGISTRY)


def create_quiz_mode(
    name: str,
    cards: Sequence[Flashcard],
    *,
    rng: random.Random | None = None,
    prior_misses: Mapping[str, int] | None = None,
    max_questions: int | None = None,
) -> QuizMode:
    """Build the quiz strategy called ``name``.

    Options that a mode does not use are ignored, so callers can always pass
    everything they have.

    Args:
        name: One of :func:`available_modes` (case-insensitive).
        cards: The deck to quiz on.
        rng: Random generator for :class:`RandomMode`.
        prior_misses: Earlier misses per card key, for :class:`AdaptiveMode`.
        max_questions: Question cap for :class:`AdaptiveMode`.

    Returns:
        A ready-to-use :class:`QuizMode`.

    Raises:
        ValueError: If ``name`` is not a known mode or ``cards`` is empty.
    """
    key = name.strip().lower()
    mode_class = MODE_REGISTRY.get(key)
    if mode_class is None:
        valid = ", ".join(available_modes())
        raise ValueError(f"Unknown quiz mode '{name}'. Choose one of: {valid}.")
    logger.info("Creating %s quiz mode for %d cards", key, len(cards))
    if mode_class is RandomMode:
        return RandomMode(cards, rng=rng)
    if mode_class is AdaptiveMode:
        return AdaptiveMode(
            cards, prior_misses=prior_misses, max_questions=max_questions
        )
    return mode_class(cards)


# --------------------------------------------------------------------------
# Session: answers, statistics and the quiz loop
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class AnswerRecord:
    """The outcome of one question.

    Attributes:
        card: The card that was asked.
        given: What the user typed.
        correct: Whether it matched the card's back.
    """

    card: Flashcard
    given: str
    correct: bool


@dataclass(frozen=True)
class SessionSummary:
    """End-of-session statistics.

    Attributes:
        total: Number of questions answered.
        correct: Number answered correctly.
        missed_terms: Fronts of cards missed at least once, in first-miss order.
        interrupted: ``True`` if the user quit before the quiz ended.
    """

    total: int
    correct: int
    missed_terms: tuple[str, ...]
    interrupted: bool = False

    @property
    def incorrect(self) -> int:
        """Number of questions answered incorrectly."""
        return self.total - self.correct

    @property
    def accuracy(self) -> float:
        """Percentage of correct answers (0.0 when nothing was answered)."""
        if self.total == 0:
            return 0.0
        return 100.0 * self.correct / self.total


@dataclass
class QuizSession:
    """Runs one quiz over a deck using a :class:`QuizMode` strategy.

    Attributes:
        mode: The strategy that picks the next card.
        records: Every answer given so far, in order.
        interrupted: Set when the user quits early.
    """

    mode: QuizMode
    records: list[AnswerRecord] = field(default_factory=list)
    interrupted: bool = False

    def next_card(self) -> Flashcard | None:
        """Return the next card from the strategy, or ``None`` when done."""
        return self.mode.next_card()

    def submit_answer(self, card: Flashcard, answer: str) -> AnswerRecord:
        """Check an answer, store it and inform the strategy.

        Args:
            card: The card that was asked.
            answer: What the user typed.

        Returns:
            The stored :class:`AnswerRecord`.
        """
        record = AnswerRecord(card=card, given=answer, correct=is_correct(answer, card))
        self.records.append(record)
        self.mode.record_result(card, record.correct)
        logger.debug("Answer for %r correct=%s", card.front, record.correct)
        return record

    def summary(self) -> SessionSummary:
        """Build the statistics for the answers given so far."""
        missed: dict[str, None] = {}
        for record in self.records:
            if not record.correct:
                missed.setdefault(record.card.front, None)
        return SessionSummary(
            total=len(self.records),
            correct=sum(1 for record in self.records if record.correct),
            missed_terms=tuple(missed),
            interrupted=self.interrupted,
        )

    def miss_counts(self) -> dict[str, int]:
        """Return how many times each card was missed, by :attr:`Flashcard.key`."""
        counts: dict[str, int] = {}
        for record in self.records:
            if not record.correct:
                counts[record.card.key] = counts.get(record.card.key, 0) + 1
        return counts


class QuizUI(Protocol):
    """What the quiz loop needs from a user interface."""

    def show_question(self, number: int, card: Flashcard) -> None:
        """Display question ``number`` (1-based) showing the card's front."""

    def ask_answer(self) -> str:
        """Read one answer. May raise ``KeyboardInterrupt`` or ``EOFError``."""

    def show_feedback(self, record: AnswerRecord) -> None:
        """Tell the user whether the answer was right."""

    def show_message(self, text: str) -> None:
        """Display an informational message."""


def run_quiz(session: QuizSession, ui: QuizUI) -> SessionSummary:
    """Play the quiz until the deck is done or the user quits.

    Typing ``exit`` (any case), pressing Ctrl+C or closing input (Ctrl+D)
    ends the quiz early; the answers given so far are still summarised.
    If the card's own answer is "exit", typing it answers the card instead
    (Ctrl+C still quits). A blank answer is not scored; the card is asked again.

    Args:
        session: The session to play.
        ui: Where questions are shown and answers read.

    Returns:
        The session summary.
    """
    number = 0
    try:
        while (card := session.next_card()) is not None:
            number += 1
            ui.show_question(number, card)
            answer = ui.ask_answer()
            while not answer.strip():
                ui.show_message('Please type an answer (or "exit" to stop).')
                answer = ui.ask_answer()
            typed = normalize_answer(answer)
            if typed == EXIT_COMMAND and typed != normalize_answer(card.back):
                session.interrupted = True
                ui.show_message("Exiting the quiz. Here is how you did so far.")
                break
            ui.show_feedback(session.submit_answer(card, answer))
    except (KeyboardInterrupt, EOFError):
        session.interrupted = True
        ui.show_message("\nQuiz interrupted. Here is how you did so far.")
    return session.summary()
