"""Tests for the console interface and table rendering."""

from __future__ import annotations

import io

from data_loader import Flashcard
from quiz_engine import AnswerRecord, SessionSummary
from stats import SessionHistoryEntry
from ui import (
    BOLD,
    GREEN,
    RED,
    RESET,
    ConsoleUI,
    format_history,
    format_summary,
    format_table,
    shorten,
    supports_color,
)

CARD = Flashcard("DNS", "Domain Name System")


class FakeTTY(io.StringIO):
    """A text stream that claims to be a terminal."""

    def isatty(self) -> bool:
        """Pretend to be interactive."""
        return True


def test_feedback_is_green_or_red_when_colour_is_on() -> None:
    """Correct answers are green, incorrect ones red."""
    out = io.StringIO()
    ui = ConsoleUI(output=out, use_color=True)
    ui.show_feedback(AnswerRecord(CARD, "domain name system", True))
    ui.show_feedback(AnswerRecord(CARD, "nope", False))
    text = out.getvalue()
    correct_line, wrong_line = text.splitlines()
    assert correct_line == f"{GREEN}{BOLD}Correct!{RESET}"
    assert wrong_line.startswith(f"{RED}{BOLD}Incorrect.{RESET}")
    assert wrong_line.endswith("The answer is: Domain Name System")
    assert RED not in correct_line and GREEN not in wrong_line


def test_no_colour_codes_when_disabled() -> None:
    """With colour off the output is plain text."""
    out = io.StringIO()
    ui = ConsoleUI(output=out, use_color=False)
    ui.show_welcome("deck.json", 3, "random")
    ui.show_question(1, CARD)
    ui.show_feedback(AnswerRecord(CARD, "x", False))
    ui.show_warning("careful")
    assert "\033[" not in out.getvalue()
    assert "Deck: deck.json (3 cards) | Mode: random" in out.getvalue()
    assert "Q1: DNS" in out.getvalue()


def test_ask_answer_uses_input_function() -> None:
    """Answers come from the injected input function with a "> " prompt."""
    prompts: list[str] = []

    def fake_input(prompt: str) -> str:
        prompts.append(prompt)
        return "typed"

    assert ConsoleUI(fake_input, output=io.StringIO()).ask_answer() == "typed"
    assert prompts == ["> "]


def test_supports_color_rules() -> None:
    """Colour needs a terminal and no NO_COLOR variable."""
    assert supports_color(FakeTTY(), environ={}) is True
    assert supports_color(FakeTTY(), environ={"NO_COLOR": ""}) is False
    assert supports_color(io.StringIO(), environ={}) is False


def test_console_ui_autodetects_colour() -> None:
    """use_color=None follows supports_color()."""
    out = FakeTTY()
    ConsoleUI(output=out).show_warning("hi")
    # NO_COLOR is set for all tests by conftest, so no colour is used.
    assert out.getvalue() == "hi\n"


def test_format_table_aligns_columns() -> None:
    """Columns are padded to the widest cell."""
    table = format_table(["A", "Long header"], [["xxxx", "1"]])
    lines = table.splitlines()
    assert lines[0] == "+------+-------------+"
    assert lines[1] == "| A    | Long header |"
    assert lines[3] == "| xxxx | 1           |"
    assert len({len(line) for line in lines}) == 1


def test_format_summary_lists_each_missed_term() -> None:
    """Every missed term gets its own row; none shows "(none)"."""
    text = format_summary(SessionSummary(4, 2, ("API", "DNS")))
    assert "| Accuracy        | 50.0%" in text
    assert "| Missed terms    | API" in text
    assert "|                 | DNS" in text
    perfect = format_summary(SessionSummary(2, 2, ()))
    assert "(none)" in perfect


def test_format_history_totals_and_truncation() -> None:
    """History shows one row per session, totals and shortened cells."""
    entries = [
        SessionHistoryEntry(
            "2026-01-02T10:30:00+00:00",
            "/x/deck.json",
            "random",
            4,
            3,
            ("A" * 60,),
            False,
        ),
        SessionHistoryEntry(
            "2026-01-03T11:00:00+00:00", "/x/deck.json", "adaptive", 0, 0, (), True
        ),
    ]
    text = format_history(entries)
    assert "2026-01-02 10:30" in text
    assert "deck.json" in text and "/x/" not in text
    assert "..." in text and "A" * 60 not in text
    assert "Sessions: 2  Questions: 4  Overall accuracy: 75.0%" in text
    assert format_history([]).startswith("No saved statistics")


def test_shorten() -> None:
    """Short text is unchanged; long text ends with an ellipsis."""
    assert shorten("abc", 5) == "abc"
    assert shorten("abcdefgh", 6) == "abc..."
