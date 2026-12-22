"""Low-level file helpers: read and write JSON with friendly errors.

Every failure is turned into a :class:`FileHandlerError` whose message can be
shown to the user as-is, so callers never have to catch ``OSError`` or
``json.JSONDecodeError`` themselves.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


class FileHandlerError(Exception):
    """Raised when a file cannot be read or written; the message is user-facing."""


def read_json(path: str | Path) -> Any:
    """Read a UTF-8 JSON file and return the decoded value.

    Args:
        path: Path to the JSON file.

    Returns:
        The decoded JSON value (usually a ``dict`` or a ``list``).

    Raises:
        FileHandlerError: If the file is missing, is a directory, cannot be
            read, is not UTF-8, or does not contain valid JSON.
    """
    file_path = Path(path)
    try:
        # utf-8-sig also accepts files saved with a BOM (e.g. Windows Notepad).
        text = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise FileHandlerError(f"File not found: {file_path}") from None
    except IsADirectoryError:
        raise FileHandlerError(
            f"Expected a file but got a directory: {file_path}"
        ) from None
    except PermissionError:
        raise FileHandlerError(f"Permission denied reading: {file_path}") from None
    except UnicodeDecodeError:
        raise FileHandlerError(f"File is not valid UTF-8 text: {file_path}") from None
    except OSError as exc:
        raise FileHandlerError(f"Could not read {file_path}: {exc.strerror}") from None

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise FileHandlerError(
            f"Invalid JSON in {file_path} (line {exc.lineno}, column {exc.colno}): "
            f"{exc.msg}"
        ) from None
    except RecursionError:
        raise FileHandlerError(
            f"Invalid JSON in {file_path}: the data is nested too deeply."
        ) from None


def write_json(path: str | Path, data: Any) -> None:
    """Write ``data`` as pretty-printed UTF-8 JSON, atomically.

    The data is written to a temporary file in the same folder and then moved
    into place, so an interrupted write never leaves a half-written file.

    Args:
        path: Destination file. Parent folders are created if needed.
        data: Any JSON-serialisable value.

    Raises:
        FileHandlerError: If the folder or file cannot be written.
    """
    file_path = Path(path)
    try:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=file_path.parent, prefix=f".{file_path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            os.replace(tmp_name, file_path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError as exc:
        raise FileHandlerError(
            f"Could not write {file_path}: {exc.strerror or exc}"
        ) from None
    except UnicodeEncodeError:
        raise FileHandlerError(
            f"Could not write {file_path}: the data contains invalid characters."
        ) from None
