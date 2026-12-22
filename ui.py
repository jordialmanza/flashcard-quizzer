"""Terminal user interface: coloured feedback and summary tables.

All input and output go through injectable callables, so tests can drive the
interface without a real terminal.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Sequence
from typing import TextIO

from data_loader import Flashcard
from quiz_engine import AnswerRecord, SessionSummary
from stats import SessionHistoryEntry

GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
BOLD = "\033[1m"
RESET = "\033[0m"

HISTORY_CELL_WIDTH = 40


def shorten(text: str, width: int) -> str:
    """Cut ``text`` to ``width`` characters, ending with "..." if it was cut.

    Args:
        text: The text to shorten.
        width: Maximum length (at least 4).

    Returns:
        The text, shortened if needed.
    """
    if len(text) <= width:
        return text
    return text[: width - 3].rstrip() + "..."


def supports_color(stream: TextIO, environ: dict[str, str] | None = None) -> bool:
    """Decide whether ANSI colours should be used on ``stream``.

    Colours are off when the ``NO_COLOR`` environment variable is set
    (see https://no-color.org) or when the output is not a terminal, for
    example when it is redirected to a file.

    Args:
        stream: The output stream.
        environ: Environment to check; defaults to ``os.environ``.

    Returns:
        Whether to print colour codes.
    """
    env = os.environ if environ is None else environ
    if "NO_COLOR" in env:
        return False
    isatty = getattr(stream, "isatty", None)
    return bool(isatty and isatty())


def format_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Render rows as a plain-text table with ``+---+`` borders.

    Args:
        headers: Column titles.
        rows: Table rows; each must have one cell per header.

    Returns:
        The table as a multi-line string (no trailing newline).
    """
    widths = [len(header) for header in headers]
    for row in rows:
        for column, cell in enumerate(row):
            widths[column] = max(widths[column], len(cell))

    def line(cells: Sequence[str]) -> str:
        padded = (cell.ljust(width) for cell, width in zip(cells, widths))
        return "| " + " | ".join(padded) + " |"

    border = "+" + "+".join("-" * (width + 2) for width in widths) + "+"
    body = [line(row) for row in rows]
    return "\n".join([border, line(headers), border, *body, border])


def format_summary(summary: SessionSummary) -> str:
    """Build the end-of-session table: totals, accuracy and missed terms.

    Args:
        summary: The session statistics.

    Returns:
        The rendered table.
    """
    rows = [
        ["Total questions", str(summary.total)],
        ["Correct", str(summary.correct)],
        ["Incorrect", str(summary.incorrect)],
        ["Accuracy", f"{summary.accuracy:.1f}%"],
    ]
    missed = list(summary.missed_terms) or ["(none)"]
    rows.append(["Missed terms", missed[0]])
    rows.extend(["", term] for term in missed[1:])
    return format_table(["Session summary", ""], rows)


def format_history(entries: Sequence[SessionHistoryEntry]) -> str:
    """Build the table shown by ``--stats``: one row per saved session.

    Args:
        entries: Saved sessions, oldest first.

    Returns:
        The rendered table, or a short message if there is no history.
    """
    if not entries:
        return "No saved statistics yet. Play a quiz first."
    rows = [
        [
            entry.timestamp[:16].replace("T", " "),
            entry.deck_name,
            entry.mode,
            str(entry.total),
            f"{entry.accuracy:.1f}%",
            shorten(", ".join(entry.missed_terms) or "-", HISTORY_CELL_WIDTH),
        ]
        for entry in entries
    ]
    answered = sum(entry.total for entry in entries)
    correct = sum(entry.correct for entry in entries)
    overall = 100.0 * correct / answered if answered else 0.0
    table = format_table(
        ["Date", "Deck", "Mode", "Questions", "Accuracy", "Missed"], rows
    )
    return (
        f"{table}\nSessions: {len(entries)}  Questions: {answered}  "
        f"Overall accuracy: {overall:.1f}%"
    )


class ConsoleUI:
    """Text interface for the quiz; implements ``quiz_engine.QuizUI``."""

    def __init__(
        self,
        input_func: Callable[[str], str] = input,
        output: TextIO | None = None,
        use_color: bool | None = None,
        reveal_answers: bool = True,
    ) -> None:
        """Set up input, output and colour handling.

        Args:
            input_func: Function that shows a prompt and returns a line.
            output: Stream to write to; defaults to ``sys.stdout``.
            use_color: Force colours on or off; ``None`` auto-detects.
            reveal_answers: Show the right answer after a wrong one.
        """
        self._input = input_func
        self._out = output if output is not None else sys.stdout
        self._color = supports_color(self._out) if use_color is None else use_color
        self._reveal = reveal_answers

    def _paint(self, text: str, *codes: str) -> str:
        """Wrap ``text`` in ANSI codes when colours are on."""
        if not self._color or not codes:
            return text
        return "".join(codes) + text + RESET

    def _write(self, text: str = "") -> None:
        """Write one line to the output stream."""
        print(text, file=self._out)

    def show_welcome(self, deck_name: str, card_count: int, mode: str) -> None:
        """Print the banner shown before the first question.

        Args:
            deck_name: Name of the deck file.
            card_count: Number of cards in the deck.
            mode: Quiz mode name.
        """
        self._write(self._paint("Flashcard Quizzer", BOLD))
        self._write(f"Deck: {deck_name} ({card_count} cards) | Mode: {mode}")
        self._write(
            'Type your answer and press Enter. Type "exit" or press ' "Ctrl+C to stop."
        )

    def show_question(self, number: int, card: Flashcard) -> None:
        """Print the question number and the card's front.

        Args:
            number: 1-based question number.
            card: The card being asked.
        """
        self._write()
        self._write(self._paint(f"Q{number}: ", BOLD) + card.front)

    def ask_answer(self) -> str:
        """Read the user's answer.

        Returns:
            The text typed by the user.
        """
        return self._input("> ")

    def show_feedback(self, record: AnswerRecord) -> None:
        """Print green "Correct!" or red "Incorrect" (with the right answer
        unless revealing is turned off).

        Args:
            record: The answer that was just checked.
        """
        if record.correct:
            self._write(self._paint("Correct!", GREEN, BOLD))
        elif self._reveal:
            self._write(
                self._paint("Incorrect.", RED, BOLD)
                + f" The answer is: {record.card.back}"
            )
        else:
            self._write(self._paint("Incorrect.", RED, BOLD))

    def show_message(self, text: str) -> None:
        """Print an informational message.

        Args:
            text: The message.
        """
        self._write(text)

    def show_warning(self, text: str) -> None:
        """Print a warning in yellow.

        Args:
            text: The warning.
        """
        self._write(self._paint(text, YELLOW))

    def show_summary(self, summary: SessionSummary) -> None:
        """Print the end-of-session summary table.

        Args:
            summary: The session statistics.
        """
        self._write()
        self._write(format_summary(summary))
