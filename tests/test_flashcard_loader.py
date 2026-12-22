"""Tests for loading and validating flashcard decks."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from data_loader import Flashcard, FlashcardLoadError, load_flashcards, parse_flashcards

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
WriteDeck = Callable[..., Path]


def test_load_valid_flashcards_array(write_deck: WriteDeck) -> None:
    """An array of cards loads in order."""
    path = write_deck(
        [
            {"front": "API", "back": "Application Programming Interface"},
            {"front": "CPU", "back": "Central Processing Unit"},
        ]
    )
    cards = load_flashcards(path)
    assert cards == [
        Flashcard("API", "Application Programming Interface"),
        Flashcard("CPU", "Central Processing Unit"),
    ]


def test_load_valid_flashcards_object(write_deck: WriteDeck) -> None:
    """An object with a "cards" array loads too."""
    path = write_deck({"cards": [{"front": "Q", "back": "A"}]})
    assert load_flashcards(path) == [Flashcard("Q", "A")]


def test_load_invalid_json(tmp_path: Path) -> None:
    """Malformed JSON gives a friendly error that says where the problem is."""
    path = tmp_path / "broken.json"
    path.write_text('[{"front": "Q", "back": "A"', encoding="utf-8")
    with pytest.raises(FlashcardLoadError, match=r"Invalid JSON .*line 1"):
        load_flashcards(path)


def test_load_missing_required_field(write_deck: WriteDeck) -> None:
    """A card without "back" is rejected and the card number is reported."""
    path = write_deck([{"front": "Q1", "back": "A1"}, {"front": "Q2"}])
    with pytest.raises(FlashcardLoadError, match=r'card 2 .*"back"'):
        load_flashcards(path)


def test_load_missing_front_field(write_deck: WriteDeck) -> None:
    """A card without "front" is rejected."""
    path = write_deck([{"back": "A1"}])
    with pytest.raises(FlashcardLoadError, match=r'card 1 .*"front"'):
        load_flashcards(path)


def test_load_missing_file(tmp_path: Path) -> None:
    """A missing file gives a friendly error, not a traceback."""
    with pytest.raises(FlashcardLoadError, match="File not found"):
        load_flashcards(tmp_path / "nope.json")


def test_load_directory_instead_of_file(tmp_path: Path) -> None:
    """Passing a folder is reported clearly."""
    with pytest.raises(FlashcardLoadError, match="directory"):
        load_flashcards(tmp_path)


def test_load_non_utf8_file(tmp_path: Path) -> None:
    """A file that is not UTF-8 text is reported clearly."""
    path = tmp_path / "latin1.json"
    path.write_bytes('[{"front": "año", "back": "year"}]'.encode("latin-1"))
    with pytest.raises(FlashcardLoadError, match="UTF-8"):
        load_flashcards(path)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "no cards"),
        ({"cards": []}, "no cards"),
        ({"deck": []}, '"cards" key'),
        ({"cards": "oops"}, "must be a JSON array, got a string"),
        ("just text", "got a string"),
        (42, "got a number"),
        (None, "got null"),
        (["not a card"], "card 1 must be an object"),
        ([{"front": "", "back": "A"}], 'empty or non-text "front"'),
        ([{"front": "Q", "back": "   "}], 'empty or non-text "back"'),
        ([{"front": "Q", "back": 7}], 'empty or non-text "back"'),
        ([{"front": True, "back": "A"}], 'empty or non-text "front"'),
    ],
)
def test_invalid_structures(data: Any, message: str) -> None:
    """Every kind of bad structure raises FlashcardLoadError, never a crash."""
    with pytest.raises(FlashcardLoadError, match=message):
        parse_flashcards(data, source="test")


def test_whitespace_is_trimmed_and_extra_fields_ignored() -> None:
    """Spaces around text are removed and unknown keys do no harm."""
    cards = parse_flashcards([{"front": " Q ", "back": " A ", "hint": "x"}])
    assert cards == [Flashcard("Q", "A")]


def test_unicode_cards(write_deck: WriteDeck) -> None:
    """Accented text and emoji survive loading."""
    path = write_deck([{"front": "¿Cómo estás?", "back": "Bien 👍"}])
    assert load_flashcards(path)[0].back == "Bien 👍"


@pytest.mark.parametrize(
    "name", ["glossary.json", "python_basics.json", "design_patterns.json"]
)
def test_bundled_decks_load(name: str) -> None:
    """Every deck shipped in data/ is valid."""
    assert len(load_flashcards(DATA_DIR / name)) >= 5


def test_load_rejects_unprintable_characters(tmp_path: Path) -> None:
    """A lone surrogate is valid JSON but cannot be printed: reject it early."""
    path = tmp_path / "surrogate.json"
    path.write_text('[{"front": "\\ud800", "back": "x"}]', encoding="utf-8")
    with pytest.raises(FlashcardLoadError, match='invalid characters in "front"'):
        load_flashcards(path)


def test_load_deeply_nested_json(tmp_path: Path) -> None:
    """Extremely nested JSON gives a friendly error, not a RecursionError."""
    path = tmp_path / "deep.json"
    path.write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")
    with pytest.raises(FlashcardLoadError, match="nested too deeply"):
        load_flashcards(path)


def test_load_file_with_bom(tmp_path: Path) -> None:
    """Files saved with a UTF-8 BOM (Windows Notepad) still load."""
    path = tmp_path / "bom.json"
    path.write_bytes(b"\xef\xbb\xbf" + b'[{"front": "Q", "back": "A"}]')
    assert load_flashcards(path) == [Flashcard("Q", "A")]
