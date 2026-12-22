"""Persistent statistics across sessions (Repository pattern).

:class:`StatsRepository` hides how statistics are stored. The rest of the app
asks it to "record a session" or "give me the misses for this deck" and never
touches the JSON file directly, so the storage could later move to SQLite
without changing the callers.

File layout::

    {
      "version": 1,
      "sessions": [{"timestamp": ..., "deck": ..., "mode": ..., ...}],
      "card_misses": {"<deck path>": {"<front> -> <back>": 3}}
    }
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.file_handler import FileHandlerError, read_json, write_json

logger = logging.getLogger(__name__)

STATS_ENV_VAR = "FLASHCARD_QUIZZER_STATS"
SCHEMA_VERSION = 1


def default_stats_path() -> Path:
    """Return where statistics are stored by default.

    The ``FLASHCARD_QUIZZER_STATS`` environment variable overrides the default
    of ``~/.flashcard_quizzer/stats.json``.
    """
    override = os.environ.get(STATS_ENV_VAR)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".flashcard_quizzer" / "stats.json"


def deck_key(deck_path: str | Path) -> str:
    """Return the identifier under which a deck's statistics are stored.

    The absolute path is used so two decks with the same file name in
    different folders do not mix their statistics.
    """
    return str(Path(deck_path).expanduser().resolve())


@dataclass(frozen=True)
class SessionHistoryEntry:
    """One saved session, as stored in the statistics file."""

    timestamp: str
    deck: str
    mode: str
    total: int
    correct: int
    missed_terms: tuple[str, ...]
    interrupted: bool

    @property
    def deck_name(self) -> str:
        """The deck's file name without folders."""
        return Path(self.deck).name

    @property
    def accuracy(self) -> float:
        """Percentage of correct answers (0.0 when nothing was answered)."""
        return 100.0 * self.correct / self.total if self.total else 0.0

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> SessionHistoryEntry:
        """Build an entry from stored JSON.

        Raises:
            KeyError, TypeError, ValueError: If ``raw`` is malformed.
        """
        missed = raw.get("missed_terms", [])
        if not isinstance(missed, list):
            raise TypeError("missed_terms must be a list")
        return cls(
            timestamp=str(raw["timestamp"]),
            deck=str(raw["deck"]),
            mode=str(raw["mode"]),
            total=int(raw["total"]),
            correct=int(raw["correct"]),
            missed_terms=tuple(str(term) for term in missed),
            interrupted=bool(raw.get("interrupted", False)),
        )


class StatsRepository:
    """Load and save quiz statistics in a JSON file."""

    def __init__(self, path: str | Path | None = None) -> None:
        """Remember where the statistics live; nothing is read yet.

        Args:
            path: Statistics file; defaults to :func:`default_stats_path`.
        """
        self.path = Path(path) if path is not None else default_stats_path()

    def _empty(self) -> dict[str, Any]:
        """Return a fresh, empty statistics document."""
        return {"version": SCHEMA_VERSION, "sessions": [], "card_misses": {}}

    def _load(self) -> tuple[dict[str, Any], bool]:
        """Read the statistics file.

        Returns:
            The document and ``True`` if it was readable. A missing file is
            readable (it is simply empty); a corrupt one is not.
        """
        if not self.path.exists():
            return self._empty(), True
        try:
            data = read_json(self.path)
        except FileHandlerError as exc:
            logger.warning("Ignoring unreadable statistics file: %s", exc)
            return self._empty(), False
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("sessions"), list)
            or not isinstance(data.get("card_misses"), dict)
        ):
            logger.warning("Ignoring statistics file with unexpected layout.")
            return self._empty(), False
        return data, True

    def get_sessions(
        self, deck_path: str | Path | None = None
    ) -> list[SessionHistoryEntry]:
        """Return saved sessions, oldest first.

        Args:
            deck_path: Only return sessions for this deck, if given.

        Returns:
            The valid saved sessions; malformed entries are skipped.
        """
        data, _ = self._load()
        wanted = deck_key(deck_path) if deck_path is not None else None
        entries: list[SessionHistoryEntry] = []
        for raw in data["sessions"]:
            try:
                entry = SessionHistoryEntry.from_dict(raw)
            except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                logger.warning("Skipping malformed session entry: %r", raw)
                continue
            if wanted is None or entry.deck == wanted:
                entries.append(entry)
        return entries

    def get_card_misses(self, deck_path: str | Path) -> dict[str, int]:
        """Return the total misses per card (by Flashcard.key) for one deck.

        Args:
            deck_path: The deck file.

        Returns:
            A mapping of card key to miss count (empty if none).
        """
        data, _ = self._load()
        raw = data["card_misses"].get(deck_key(deck_path), {})
        if not isinstance(raw, dict):
            return {}
        return {
            str(front): count
            for front, count in raw.items()
            if isinstance(count, int) and count > 0
        }

    def record_session(
        self,
        deck_path: str | Path,
        mode: str,
        total: int,
        correct: int,
        missed_terms: tuple[str, ...],
        miss_counts: Mapping[str, int],
        interrupted: bool = False,
        now: datetime | None = None,
    ) -> SessionHistoryEntry:
        """Append a session and add its misses to the per-card totals.

        A corrupt statistics file is kept as ``<name>.corrupt`` instead of
        being silently overwritten.

        Args:
            deck_path: The deck that was played.
            mode: The quiz mode name.
            total: Questions answered.
            correct: Correct answers.
            missed_terms: Fronts missed at least once.
            miss_counts: Misses per card key in this session.
            interrupted: Whether the user quit early.
            now: Timestamp to store; defaults to the current UTC time.

        Returns:
            The entry that was saved.

        Raises:
            FileHandlerError: If the statistics file cannot be written.
        """
        if self.path.exists() and not self.path.is_file():
            raise FileHandlerError(
                f"{self.path} is not a file; choose another --stats-file."
            )
        data, readable = self._load()
        if not readable:
            backup = self.path.with_name(self.path.name + ".corrupt")
            try:
                os.replace(self.path, backup)
                logger.warning("Moved unreadable statistics file to %s", backup)
            except OSError as exc:
                raise FileHandlerError(
                    f"Could not back up unreadable statistics file {self.path}: "
                    f"{exc.strerror or exc}"
                ) from None

        entry = SessionHistoryEntry(
            timestamp=(now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            deck=deck_key(deck_path),
            mode=mode,
            total=total,
            correct=correct,
            missed_terms=tuple(missed_terms),
            interrupted=interrupted,
        )
        stored = asdict(entry)
        stored["missed_terms"] = list(entry.missed_terms)
        data["sessions"].append(stored)

        deck_misses = data["card_misses"].get(entry.deck)
        if not isinstance(deck_misses, dict):
            deck_misses = data["card_misses"][entry.deck] = {}
        for key, count in miss_counts.items():
            previous = deck_misses.get(key, 0)
            deck_misses[key] = (previous if isinstance(previous, int) else 0) + count

        write_json(self.path, data)
        logger.info("Saved session statistics to %s", self.path)
        return entry
