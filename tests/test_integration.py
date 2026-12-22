"""End-to-end tests: the whole app driven through ``main()`` and ``run_quiz``."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from data_loader import Flashcard
from main import main
from quiz_engine import QuizSession, SequentialMode, run_quiz
from tests.conftest import scripted_input
from ui import ConsoleUI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WriteDeck = Callable[..., Path]
DECK = [
    {"front": "API", "back": "Application Programming Interface"},
    {"front": "CPU", "back": "Central Processing Unit"},
    {"front": "DNS", "back": "Domain Name System"},
]


def run_app(args: list[str], answers: list[str]) -> tuple[int, str, str]:
    """Run ``main()`` with scripted answers; return (code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = main(args, input_func=scripted_input(answers), output=out, error_stream=err)
    return code, out.getvalue(), err.getvalue()


def test_full_session(write_deck: WriteDeck, isolated_stats: Path) -> None:
    """Three answers (two right, one wrong) give the right stats everywhere."""
    deck = write_deck(DECK)
    code, out, _ = run_app(
        ["-f", str(deck)],
        ["application programming interface", "Wrong answer", "DOMAIN NAME SYSTEM"],
    )

    assert code == 0
    assert out.count("Correct!") == 2
    assert "Incorrect. The answer is: Central Processing Unit" in out
    assert "| Total questions | 3" in out
    assert "| Correct         | 2" in out
    assert "| Accuracy        | 66.7%" in out
    assert "| Missed terms    | CPU" in out

    saved = json.loads(isolated_stats.read_text(encoding="utf-8"))
    session = saved["sessions"][0]
    assert (session["total"], session["correct"]) == (3, 2)
    assert session["missed_terms"] == ["CPU"]
    assert session["interrupted"] is False
    assert saved["card_misses"][str(deck.resolve())] == {
        "CPU -> Central Processing Unit": 1
    }


def test_run_quiz_with_console_ui(cards: list[Flashcard]) -> None:
    """run_quiz plays a session through ConsoleUI without main()."""
    out = io.StringIO()
    ui = ConsoleUI(scripted_input(["x", "y", "z"]), output=out, use_color=False)
    summary = run_quiz(QuizSession(SequentialMode(cards)), ui)
    assert summary.total == 3
    assert summary.correct == 0
    assert summary.missed_terms == ("API", "CPU", "DNS")


def test_exit_command_stops_early(write_deck: WriteDeck) -> None:
    """Typing "exit" (any case) ends the quiz and still shows the summary."""
    deck = write_deck(DECK)
    code, out, _ = run_app(
        ["-f", str(deck)], ["Application Programming Interface", "  EXIT "]
    )
    assert code == 0
    assert "Exiting the quiz" in out
    assert "| Total questions | 1" in out
    assert "| Accuracy        | 100.0%" in out


@pytest.mark.parametrize("error", [KeyboardInterrupt, EOFError])
def test_ctrl_c_and_ctrl_d_quit_gracefully(
    write_deck: WriteDeck, error: type[BaseException]
) -> None:
    """Ctrl+C or Ctrl+D during a question ends cleanly with a summary."""
    deck = write_deck(DECK)
    answers = iter(["Application Programming Interface"])

    def interrupting_input(prompt: str = "") -> str:
        for answer in answers:
            return answer
        raise error

    out, err = io.StringIO(), io.StringIO()
    code = main(["-f", str(deck)], interrupting_input, out, err)
    assert code == 0
    assert "Quiz interrupted" in out.getvalue()
    assert "| Total questions | 1" in out.getvalue()
    assert "Traceback" not in err.getvalue()


def test_adaptive_game_repeats_missed_card(write_deck: WriteDeck) -> None:
    """In adaptive mode a missed card is asked again until it is right."""
    deck = write_deck(DECK)
    code, out, _ = run_app(
        ["-m", "adaptive", "-f", str(deck)],
        [
            "nope",  # API wrong
            "Central Processing Unit",
            "Application Programming Interface",  # API again, right
            "Domain Name System",
        ],
    )
    assert code == 0
    assert out.count("Q1: API") == 1
    assert "Q3: API" in out
    assert "| Total questions | 4" in out
    assert "Quiz interrupted" not in out


def test_adaptive_uses_saved_history(write_deck: WriteDeck) -> None:
    """A card missed in a previous session is asked first next time."""
    deck = write_deck(DECK)
    run_app(["-f", str(deck)], ["a", "b", "wrong"])  # misses API, CPU, DNS
    run_app(
        ["-f", str(deck), "-n", "3"],
        ["Application Programming Interface", "Central Processing Unit", "x"],
    )
    # DNS now has 2 misses, the others 1.
    _, out, _ = run_app(["-m", "adaptive", "-f", str(deck), "-n", "1"], ["x"])
    assert "Q1: DNS" in out


def test_limit_and_seed(write_deck: WriteDeck) -> None:
    """--limit caps the questions; --seed makes random order repeatable."""
    deck = write_deck(DECK)
    args = ["-m", "random", "--seed", "3", "-n", "2", "--no-save", "-f", str(deck)]
    _, first, _ = run_app(args, ["a", "b", "c"])
    _, second, _ = run_app(args, ["a", "b", "c"])
    assert "| Total questions | 2" in first
    assert first == second


def test_missing_file_is_friendly() -> None:
    """A missing deck prints one clear line and exits with code 1."""
    code, out, err = run_app(["-f", "does/not/exist.json"], [])
    assert code == 1
    assert err.strip() == "Error: File not found: does/not/exist.json"
    assert out == ""


def test_malformed_deck_is_friendly(tmp_path: Path) -> None:
    """Broken JSON never produces a traceback."""
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    code, _, err = run_app(["-f", str(bad)], [])
    assert code == 1
    assert err.startswith("Error: Invalid JSON")
    assert "Traceback" not in err


def test_file_is_required_without_stats(capsys: pytest.CaptureFixture[str]) -> None:
    """Without -f (and without --stats) argparse explains the problem."""
    with pytest.raises(SystemExit) as exc:
        run_app([], [])
    assert exc.value.code == 2
    assert "-f/--file option is required" in capsys.readouterr().err


def test_invalid_mode_and_limit(capsys: pytest.CaptureFixture[str]) -> None:
    """Bad option values are rejected by argparse with exit code 2."""
    with pytest.raises(SystemExit):
        run_app(["-m", "nope", "-f", "x.json"], [])
    with pytest.raises(SystemExit):
        run_app(["-n", "0", "-f", "x.json"], [])
    with pytest.raises(SystemExit):
        run_app(["-n", "ten", "-f", "x.json"], [])
    err = capsys.readouterr().err
    assert "invalid choice" in err
    assert "must be at least 1" in err
    assert "not a whole number" in err


def test_mode_is_case_insensitive(write_deck: WriteDeck) -> None:
    """-m ADAPTIVE works like -m adaptive."""
    deck = write_deck(DECK)
    code, out, _ = run_app(["-m", "ADAPTIVE", "-f", str(deck), "--no-save"], ["exit"])
    assert code == 0
    assert "Mode: adaptive" in out


def test_stats_flag_shows_history(write_deck: WriteDeck) -> None:
    """--stats lists saved sessions, optionally for one deck."""
    deck = write_deck(DECK)
    other = write_deck(DECK, "other.json")
    code, out, _ = run_app(["--stats"], [])
    assert code == 0
    assert "No saved statistics yet" in out

    run_app(["-f", str(deck)], ["Application Programming Interface", "x", "y"])
    run_app(["-f", str(other)], ["exit"])  # nothing answered -> not saved
    _, out, _ = run_app(["--stats"], [])
    assert "deck.json" in out
    assert "Sessions: 1  Questions: 3  Overall accuracy: 33.3%" in out

    _, out, _ = run_app(["--stats", "-f", str(other)], [])
    assert "No saved statistics yet" in out


def test_no_save_skips_statistics(write_deck: WriteDeck, isolated_stats: Path) -> None:
    """--no-save leaves the statistics file untouched."""
    deck = write_deck(DECK)
    run_app(["-f", str(deck), "--no-save"], ["a", "b", "c"])
    assert not isolated_stats.exists()


def test_custom_stats_file(write_deck: WriteDeck, tmp_path: Path) -> None:
    """--stats-file stores statistics where the user asks."""
    deck = write_deck(DECK)
    target = tmp_path / "mine.json"
    run_app(["-f", str(deck), "--stats-file", str(target)], ["a", "b", "c"])
    assert json.loads(target.read_text(encoding="utf-8"))["sessions"]


def test_unwritable_stats_only_warns(write_deck: WriteDeck, tmp_path: Path) -> None:
    """If statistics cannot be saved the quiz still finishes normally."""
    deck = write_deck(DECK)
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    code, out, _ = run_app(
        ["-f", str(deck), "--stats-file", str(blocker / "stats.json")], ["a"]
    )
    assert code == 0
    assert "Statistics were not saved" in out


def test_export_csv(write_deck: WriteDeck, tmp_path: Path) -> None:
    """--export writes one CSV row per answer."""
    deck = write_deck(DECK)
    target = tmp_path / "out" / "results.csv"
    _, out, _ = run_app(
        ["-f", str(deck), "--export", str(target)],
        ["Application Programming Interface", "=1+1", "x"],
    )
    assert f"Answers exported to {target}" in out
    with target.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["question", "front", "expected", "given", "correct"]
    assert rows[1] == [
        "1",
        "API",
        "Application Programming Interface",
        "Application Programming Interface",
        "yes",
    ]
    assert rows[2][3] == "'=1+1"  # formula neutralised
    assert len(rows) == 4


def test_export_failure_only_warns(write_deck: WriteDeck, tmp_path: Path) -> None:
    """A failed export is reported but is not fatal."""
    deck = write_deck(DECK)
    code, out, _ = run_app(["-f", str(deck), "--export", str(tmp_path)], ["exit"])
    assert code == 0
    assert "Export failed" in out


def test_log_file(write_deck: WriteDeck, tmp_path: Path) -> None:
    """--log-file records what happened; -v adds debug lines."""
    deck = write_deck(DECK)
    log = tmp_path / "quiz.log"
    run_app(["-f", str(deck), "--log-file", str(log), "-v"], ["a", "exit"])
    text = log.read_text(encoding="utf-8")
    assert "Loaded 3 cards" in text
    assert "DEBUG" in text


def test_bad_log_file(write_deck: WriteDeck, tmp_path: Path) -> None:
    """An unusable log path is a friendly error."""
    deck = write_deck(DECK)
    code, _, err = run_app(
        ["-f", str(deck), "--log-file", str(tmp_path / "no" / "dir" / "x.log")], []
    )
    assert code == 1
    assert err.startswith("Error: cannot open log file")


def test_interrupt_outside_quiz(
    write_deck: WriteDeck, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl+C while loading (outside a question) exits with code 130."""
    deck = write_deck(DECK)

    def boom(path: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("main.load_flashcards", boom)
    code, _, err = run_app(["-f", str(deck)], [])
    assert code == 130
    assert "Goodbye" in err


def test_help_lists_every_flag() -> None:
    """`python main.py --help` runs as a real process and lists all flags."""
    result = subprocess.run(
        [sys.executable, "main.py", "--help"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    for flag in [
        "-f",
        "--file",
        "-m",
        "--mode",
        "--stats",
        "--limit",
        "--seed",
        "--no-reveal",
        "--export",
        "--stats-file",
        "--no-save",
        "--no-color",
        "--log-file",
        "--verbose",
        "--version",
    ]:
        assert flag in result.stdout


def test_real_process_plays_bundled_deck(isolated_stats: Path) -> None:
    """The acceptance command plays a full adaptive game from stdin."""
    answers = "\n".join(
        ["def", "len", "for", "bool", "except", "int", "dict", "import"]
    )
    result = subprocess.run(
        [sys.executable, "main.py", "-m", "adaptive", "-f", "data/python_basics.json"],
        cwd=PROJECT_ROOT,
        input=answers + "\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Session summary" in result.stdout
    assert "Traceback" not in result.stderr


def test_card_whose_answer_is_exit(write_deck: WriteDeck) -> None:
    """If the answer itself is "exit", typing it answers the card."""
    deck = write_deck(
        [{"front": "Command to leave", "back": "exit"}, {"front": "b", "back": "b"}]
    )
    code, out, _ = run_app(["-f", str(deck), "--no-save"], ["EXIT", "exit"])
    assert code == 0
    assert "Correct!" in out
    assert "| Total questions | 1" in out  # the second "exit" quit the quiz


def test_blank_answer_is_asked_again(write_deck: WriteDeck) -> None:
    """Pressing Enter by accident does not count as a wrong answer."""
    deck = write_deck(DECK[:1])
    _, out, _ = run_app(
        ["-f", str(deck), "--no-save"], ["", "   ", "application programming interface"]
    )
    assert out.count("Please type an answer") == 2
    assert "| Total questions | 1" in out
    assert "| Accuracy        | 100.0%" in out


def test_export_with_invalid_characters(write_deck: WriteDeck, tmp_path: Path) -> None:
    """An answer with an undecodable byte is exported instead of crashing."""
    deck = write_deck(DECK[:1])
    target = tmp_path / "r.csv"
    code, out, _ = run_app(
        ["-f", str(deck), "--no-save", "--export", str(target)], ["bad\udcff"]
    )
    assert code == 0
    assert "Answers exported" in out
    assert "bad\\udcff" in target.read_text(encoding="utf-8")


def test_stats_file_that_is_a_directory(write_deck: WriteDeck, tmp_path: Path) -> None:
    """A folder given as --stats-file is never renamed or replaced."""
    deck = write_deck(DECK[:1])
    folder = tmp_path / "mydir"
    folder.mkdir()
    (folder / "important.txt").write_text("keep me", encoding="utf-8")
    code, out, _ = run_app(["-f", str(deck), "--stats-file", str(folder)], ["x"])
    assert code == 0
    assert "Statistics were not saved" in out
    assert (folder / "important.txt").read_text(encoding="utf-8") == "keep me"
    assert not (tmp_path / "mydir.corrupt").exists()


def test_no_reveal_hides_the_right_answer(write_deck: WriteDeck) -> None:
    """--no-reveal says "Incorrect." without giving the answer away."""
    deck = write_deck(DECK)
    args = ["-m", "adaptive", "-f", str(deck), "--no-save", "-n", "3"]
    _, hidden, _ = run_app([*args, "--no-reveal"], ["wrong", "x", "y"])
    _, shown, _ = run_app(args, ["wrong", "x", "y"])
    assert "Incorrect." in hidden
    assert "The answer is" not in hidden
    assert "Application Programming Interface" not in hidden
    assert "The answer is: Application Programming Interface" in shown
