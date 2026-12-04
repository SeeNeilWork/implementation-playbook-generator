"""Load a folder of meeting notes, keeping line numbers so every fact can be cited."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

NOTE_SUFFIXES = (".md", ".txt")

_FILENAME_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_HEADER_DATE = re.compile(r"^\s*date\s*:\s*(\d{4})-(\d{2})-(\d{2})", re.IGNORECASE)
_TITLE = re.compile(r"^\s*#\s+(.+?)\s*$")


class NotesError(Exception):
    """A problem with the input notes that the user can fix (shown without a traceback)."""


@dataclass(frozen=True)
class Note:
    """One meeting note. ``lines[0]`` is line 1 of the file."""

    name: str
    lines: tuple[str, ...]
    date: date | None
    title: str | None

    def line(self, number: int) -> str:
        return self.lines[number - 1]

    def span(self, start: int, end: int) -> str:
        """Text of lines start..end (1-based, inclusive), stripped and joined by spaces."""
        return " ".join(line.strip() for line in self.lines[start - 1 : end])


def _note_date(name: str, lines: tuple[str, ...]) -> date | None:
    for line in lines[:10]:
        m = _HEADER_DATE.match(line)
        if m:
            return _safe_date(*m.groups())
    m = _FILENAME_DATE.search(name)
    return _safe_date(*m.groups()) if m else None


def _safe_date(y: str, m: str, d: str) -> date | None:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def _title(lines: tuple[str, ...]) -> str | None:
    for line in lines[:5]:
        m = _TITLE.match(line)
        if m:
            return m.group(1)
    return None


def read_note(path: Path) -> Note:
    """Read one note as UTF-8, raising ``NotesError`` with a readable message on failure."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise NotesError(f"Could not read {path.name}: {exc.strerror or exc}") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise NotesError(
            f"{path.name} is not valid UTF-8 (bad byte at offset {exc.start}). "
            "Re-save the file as UTF-8 and try again."
        ) from exc
    lines = tuple(text.splitlines())
    return Note(name=path.name, lines=lines, date=_note_date(path.name, lines), title=_title(lines))


def load_notes(folder: Path) -> list[Note]:
    """Load every .md/.txt note in ``folder`` (not recursive), oldest meeting first.

    Notes are ordered by meeting date (from a ``Date:`` header line or a yyyy-mm-dd in the
    file name), then by file name, so "latest note wins" is well defined.
    """
    if not folder.exists():
        raise NotesError(f"Notes folder not found: {folder}")
    if not folder.is_dir():
        raise NotesError(f"Not a folder: {folder}")
    paths = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in NOTE_SUFFIXES)
    if not paths:
        raise NotesError(f"No note files ({', '.join(NOTE_SUFFIXES)}) found in {folder}")
    notes = [read_note(p) for p in paths]
    if all(not any(line.strip() for line in n.lines) for n in notes):
        raise NotesError(f"All note files in {folder} are empty")
    return sorted(notes, key=lambda n: (n.date or date.max, n.name))
