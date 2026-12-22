"""Tests for statistics persistence, CSV export and file helpers."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from data_loader import Flashcard
from exporter import export_results_csv, sanitize_cell
from quiz_engine import AnswerRecord
from stats import STATS_ENV_VAR, StatsRepository, deck_key, default_stats_path
from utils.file_handler import FileHandlerError, read_json, write_json


def record(repo: StatsRepository, deck: Path, misses: dict[str, int]) -> None:
    """Save a small session with the given misses."""
    repo.record_session(
        deck,
        "adaptive",
        5,
        5 - sum(misses.values()),
        tuple(misses),
        misses,
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def test_default_path_uses_env_var(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The environment variable overrides the default location."""
    monkeypatch.setenv(STATS_ENV_VAR, str(tmp_path / "s.json"))
    assert default_stats_path() == tmp_path / "s.json"
    monkeypatch.delenv(STATS_ENV_VAR)
    assert default_stats_path() == Path.home() / ".flashcard_quizzer" / "stats.json"


def test_record_and_read_back(tmp_path: Path) -> None:
    """Sessions and per-card misses accumulate across sessions."""
    repo = StatsRepository(tmp_path / "stats.json")
    deck = tmp_path / "deck.json"
    record(repo, deck, {"API": 1})
    record(repo, deck, {"API": 2, "DNS": 1})

    assert repo.get_card_misses(deck) == {"API": 3, "DNS": 1}
    sessions = repo.get_sessions(deck)
    assert len(sessions) == 2
    assert sessions[0].timestamp == "2026-01-01T00:00:00+00:00"
    assert sessions[1].accuracy == pytest.approx(40.0)
    assert repo.get_sessions(tmp_path / "other.json") == []
    assert repo.get_card_misses(tmp_path / "other.json") == {}


def test_missing_file_is_empty(tmp_path: Path) -> None:
    """No statistics file yet means no history, not an error."""
    repo = StatsRepository(tmp_path / "none.json")
    assert repo.get_sessions() == []
    assert repo.get_card_misses(tmp_path / "deck.json") == {}


@pytest.mark.parametrize("content", ["{broken", "[]", '{"sessions": {}}'])
def test_corrupt_file_is_backed_up(tmp_path: Path, content: str) -> None:
    """A corrupt file is ignored when reading and kept as .corrupt on write."""
    path = tmp_path / "stats.json"
    path.write_text(content, encoding="utf-8")
    repo = StatsRepository(path)
    assert repo.get_sessions() == []

    record(repo, tmp_path / "deck.json", {"API": 1})
    assert (tmp_path / "stats.json.corrupt").read_text(encoding="utf-8") == content
    assert len(repo.get_sessions()) == 1


def test_malformed_entries_are_skipped(tmp_path: Path) -> None:
    """Bad session entries and bad miss counts are ignored, not fatal."""
    path = tmp_path / "stats.json"
    deck = deck_key(tmp_path / "deck.json")
    good = {
        "timestamp": "t",
        "deck": deck,
        "mode": "random",
        "total": 1,
        "correct": 1,
        "missed_terms": [],
        "interrupted": False,
    }
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "sessions": [
                    good,
                    {"deck": deck},
                    "junk",
                    {**good, "missed_terms": "x"},
                    {**good, "total": "many"},
                ],
                "card_misses": {deck: {"API": 2, "CPU": "lots", "DNS": 0}},
            }
        ),
        encoding="utf-8",
    )
    repo = StatsRepository(path)
    assert len(repo.get_sessions()) == 1
    assert repo.get_card_misses(tmp_path / "deck.json") == {"API": 2}


def test_bad_deck_misses_are_replaced(tmp_path: Path) -> None:
    """A non-object miss table for a deck is reset when recording."""
    path = tmp_path / "stats.json"
    deck_file = tmp_path / "deck.json"
    deck = deck_key(deck_file)
    path.write_text(
        json.dumps({"version": 1, "sessions": [], "card_misses": {deck: [1, 2]}}),
        encoding="utf-8",
    )
    repo = StatsRepository(path)
    assert repo.get_card_misses(deck_file) == {}
    record(repo, deck_file, {"API": 1})
    assert repo.get_card_misses(deck_file) == {"API": 1}


def test_backup_failure_raises_friendly_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If a corrupt file cannot be moved aside, a FileHandlerError explains it."""
    path = tmp_path / "stats.json"
    path.write_text("{broken", encoding="utf-8")

    def fail(src: object, dst: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("stats.os.replace", fail)
    with pytest.raises(FileHandlerError, match="Could not back up"):
        record(StatsRepository(path), tmp_path / "deck.json", {})


def test_export_results_csv(tmp_path: Path) -> None:
    """Each answer becomes a row; formulas are neutralised."""
    card = Flashcard("=SUM(A1)", "@home")
    path = export_results_csv(tmp_path / "r.csv", [AnswerRecord(card, "-1", False)])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "question,front,expected,given,correct",
        "1,'=SUM(A1),'@home,'-1,no",
    ]


def test_export_to_unwritable_path(tmp_path: Path) -> None:
    """Writing to a folder path raises a friendly error."""
    with pytest.raises(FileHandlerError, match="Could not write"):
        export_results_csv(tmp_path, [])


def test_sanitize_cell() -> None:
    """Only cells starting with a formula character are changed."""
    assert sanitize_cell("plain") == "plain"
    assert sanitize_cell("+1") == "'+1"
    assert sanitize_cell("") == ""


def test_write_and_read_json_round_trip(tmp_path: Path) -> None:
    """write_json creates folders and keeps non-ASCII text."""
    path = tmp_path / "a" / "b.json"
    write_json(path, {"text": "año"})
    assert read_json(path) == {"text": "año"}
    assert "año" in path.read_text(encoding="utf-8")
    assert list(path.parent.iterdir()) == [path]  # no temp files left


def test_write_json_failure(tmp_path: Path) -> None:
    """Writing below a regular file fails with a friendly error."""
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    with pytest.raises(FileHandlerError, match="Could not write"):
        write_json(blocker / "x.json", {})


def test_write_json_cleans_up_on_error(tmp_path: Path) -> None:
    """Unserialisable data leaves no temp file and no destination file."""
    path = tmp_path / "x.json"
    with pytest.raises(TypeError):
        write_json(path, {"bad": object()})
    assert list(tmp_path.iterdir()) == []


def test_read_json_permission_and_os_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Permission and other OS errors are turned into friendly messages."""
    path = tmp_path / "x.json"
    path.write_text("{}", encoding="utf-8")

    def denied(self: Path, encoding: str) -> str:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(FileHandlerError, match="Permission denied"):
        read_json(path)

    def io_error(self: Path, encoding: str) -> str:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(Path, "read_text", io_error)
    with pytest.raises(FileHandlerError, match="Input/output error"):
        read_json(path)


def test_overflowing_numbers_are_skipped(tmp_path: Path) -> None:
    """A huge number such as 1e400 in the file is skipped, not a crash."""
    path = tmp_path / "stats.json"
    path.write_text(
        '{"sessions": [{"timestamp": "t", "deck": "d", "mode": "m", '
        '"total": 1e400, "correct": 1}], "card_misses": {}}',
        encoding="utf-8",
    )
    assert StatsRepository(path).get_sessions() == []


def test_write_json_invalid_characters(tmp_path: Path) -> None:
    """Text that cannot be encoded gives a friendly error."""
    with pytest.raises(FileHandlerError, match="invalid characters"):
        write_json(tmp_path / "x.json", {"bad": "\ud800"})
    assert list(tmp_path.iterdir()) == []
