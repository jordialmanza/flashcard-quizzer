"""Shared pytest fixtures."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest

from data_loader import Flashcard
from stats import STATS_ENV_VAR


@pytest.fixture(autouse=True)
def isolated_stats(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the statistics file at a temp folder so tests never touch $HOME."""
    path = tmp_path / "stats" / "stats.json"
    monkeypatch.setenv(STATS_ENV_VAR, str(path))
    monkeypatch.setenv("NO_COLOR", "1")
    return path


@pytest.fixture
def write_deck(tmp_path: Path) -> Callable[[Any, str], Path]:
    """Return a helper that writes ``data`` as JSON and returns the path."""

    def _write(data: Any, name: str = "deck.json") -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    return _write


@pytest.fixture
def cards() -> list[Flashcard]:
    """Three simple cards."""
    return [
        Flashcard("API", "Application Programming Interface"),
        Flashcard("CPU", "Central Processing Unit"),
        Flashcard("DNS", "Domain Name System"),
    ]


def scripted_input(answers: Iterable[str]) -> Callable[[str], str]:
    """Return an ``input()`` replacement that replies with ``answers`` in order.

    When the answers run out it raises ``EOFError``, like a closed terminal.
    """
    iterator = iter(answers)

    def _input(prompt: str = "") -> str:
        try:
            return next(iterator)
        except StopIteration:
            raise EOFError from None

    return _input
