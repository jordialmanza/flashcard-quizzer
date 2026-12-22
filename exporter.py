"""Export a session's answers to a CSV file (one row per question)."""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

from quiz_engine import AnswerRecord
from utils.file_handler import FileHandlerError

CSV_HEADERS: tuple[str, ...] = ("question", "front", "expected", "given", "correct")
FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(text: str) -> str:
    """Stop spreadsheet apps from running a cell as a formula.

    Text typed by the user (or written in a deck) that starts with ``=``,
    ``+``, ``-`` or ``@`` would be run as a formula when the CSV is opened in
    Excel ("CSV injection"). Prefixing a single quote makes it plain text.

    Args:
        text: The cell value.

    Returns:
        The safe cell value.
    """
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def export_results_csv(path: str | Path, records: Sequence[AnswerRecord]) -> Path:
    """Write every answer of a session to ``path`` as CSV.

    The file opens cleanly in Excel or Google Sheets. Parent folders are
    created if needed and an existing file is overwritten.

    Args:
        path: Destination ``.csv`` file.
        records: The answers, in the order they were given.

    Returns:
        The path that was written.

    Raises:
        FileHandlerError: If the file cannot be written.
    """
    file_path = Path(path)
    try:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        # backslashreplace: a byte that was not valid text on input is written
        # as \udcff instead of crashing the export.
        with file_path.open(
            "w", encoding="utf-8", errors="backslashreplace", newline=""
        ) as handle:
            writer = csv.writer(handle)
            writer.writerow(CSV_HEADERS)
            for number, record in enumerate(records, start=1):
                writer.writerow(
                    [
                        number,
                        sanitize_cell(record.card.front),
                        sanitize_cell(record.card.back),
                        sanitize_cell(record.given),
                        "yes" if record.correct else "no",
                    ]
                )
    except OSError as exc:
        raise FileHandlerError(
            f"Could not write {file_path}: {exc.strerror or exc}"
        ) from None
    return file_path
