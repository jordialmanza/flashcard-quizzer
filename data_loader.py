"""Load and validate flashcard decks from JSON files.

Two file formats are accepted:

* an array of cards: ``[{"front": "...", "back": "..."}, ...]``
* an object that wraps the array: ``{"cards": [{"front": ..., "back": ...}]}``

Any problem (missing file, malformed JSON, wrong structure, missing or empty
``front``/``back``) raises :class:`FlashcardLoadError` with a message that can
be printed to the user directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utils.file_handler import FileHandlerError, read_json

REQUIRED_FIELDS: tuple[str, ...] = ("front", "back")


class FlashcardLoadError(Exception):
    """Raised when a deck cannot be loaded; the message is user-facing."""


@dataclass(frozen=True)
class Flashcard:
    """A single question/answer pair.

    Attributes:
        front: The prompt shown to the user.
        back: The expected answer.
    """

    front: str
    back: str

    @property
    def key(self) -> str:
        """Identify the card by front *and* back.

        Two cards can share a front (``"bank"`` the river edge and ``"bank"``
        the money place), so statistics are stored under this key instead.
        """
        return f"{self.front} -> {self.back}"


def load_flashcards(path: str | Path) -> list[Flashcard]:
    """Load a deck from a JSON file in either supported format.

    Args:
        path: Path to the JSON deck.

    Returns:
        The cards in file order.

    Raises:
        FlashcardLoadError: If the file cannot be read or the deck is invalid.
    """
    try:
        data = read_json(path)
    except FileHandlerError as exc:
        raise FlashcardLoadError(str(exc)) from None
    return parse_flashcards(data, source=str(path))


def parse_flashcards(data: Any, source: str = "deck") -> list[Flashcard]:
    """Validate decoded JSON and turn it into :class:`Flashcard` objects.

    Args:
        data: The decoded JSON value (a list, or a dict with a ``cards`` list).
        source: Name used in error messages, usually the file path.

    Returns:
        The validated cards in their original order.

    Raises:
        FlashcardLoadError: If the structure is wrong, the deck is empty, or a
            card is missing a non-empty ``front`` or ``back`` string.
    """
    if isinstance(data, dict):
        if "cards" not in data:
            raise FlashcardLoadError(
                f"{source}: expected a list of cards or an object with a "
                f'"cards" key.'
            )
        raw_cards = data["cards"]
    else:
        raw_cards = data

    if not isinstance(raw_cards, list):
        raise FlashcardLoadError(
            f"{source}: the cards must be a JSON array, "
            f"got {_json_type_name(raw_cards)}."
        )
    if not raw_cards:
        raise FlashcardLoadError(f"{source}: the deck has no cards.")

    return [
        _parse_card(raw, number, source)
        for number, raw in enumerate(raw_cards, start=1)
    ]


def _parse_card(raw: Any, number: int, source: str) -> Flashcard:
    """Validate one card. ``number`` is 1-based so it matches what users count."""
    if not isinstance(raw, dict):
        raise FlashcardLoadError(
            f"{source}: card {number} must be an object with "
            f'"front" and "back", got {_json_type_name(raw)}.'
        )
    values: dict[str, str] = {}
    for field in REQUIRED_FIELDS:
        if field not in raw:
            raise FlashcardLoadError(
                f'{source}: card {number} is missing the required "{field}" field.'
            )
        value = raw[field]
        if not isinstance(value, str) or not value.strip():
            raise FlashcardLoadError(
                f'{source}: card {number} has an empty or non-text "{field}".'
            )
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise FlashcardLoadError(
                f'{source}: card {number} has invalid characters in "{field}".'
            ) from None
        values[field] = value.strip()
    return Flashcard(front=values["front"], back=values["back"])


def _json_type_name(value: Any) -> str:
    """Describe a decoded JSON value using JSON's own type names."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "a string"
    if isinstance(value, list):
        return "an array"
    return "an object"
