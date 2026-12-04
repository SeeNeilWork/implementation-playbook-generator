from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from playbook_gen.notes import NotesError, load_notes, read_note


def test_missing_folder_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(NotesError, match="not found"):
        load_notes(tmp_path / "nope")


def test_file_instead_of_folder(tmp_path: Path) -> None:
    f = tmp_path / "a.md"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(NotesError, match="Not a folder"):
        load_notes(f)


def test_empty_folder_is_a_clear_error(tmp_path: Path) -> None:
    (tmp_path / "readme.pdf").write_bytes(b"%PDF")
    with pytest.raises(NotesError, match=r"No note files \(\.md, \.txt\)"):
        load_notes(tmp_path)


def test_folder_of_blank_notes_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("\n\n", encoding="utf-8")
    with pytest.raises(NotesError, match="empty"):
        load_notes(tmp_path)


def test_non_utf8_file_names_the_file(tmp_path: Path) -> None:
    (tmp_path / "good.md").write_text("Decision: ok", encoding="utf-8")
    (tmp_path / "bad.md").write_bytes("Café notes".encode("cp1252"))
    with pytest.raises(NotesError, match=r"bad\.md is not valid UTF-8"):
        load_notes(tmp_path)


def test_unreadable_file_is_a_clear_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "locked.md"
    path.write_text("x", encoding="utf-8")

    def deny(self: Path) -> bytes:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_bytes", deny)
    with pytest.raises(NotesError, match=r"Could not read locked\.md: Permission denied"):
        read_note(path)


def test_utf8_bom_and_crlf_do_not_shift_line_numbers(tmp_path: Path) -> None:
    (tmp_path / "n.md").write_bytes("﻿line one\r\nline two\r\n".encode())
    note = read_note(tmp_path / "n.md")
    assert note.line(1) == "line one"
    assert note.line(2) == "line two"


def test_notes_ordered_by_meeting_date_not_file_name(tmp_path: Path) -> None:
    (tmp_path / "a-status.md").write_text("Date: 2026-02-01\nx", encoding="utf-8")
    (tmp_path / "z-kickoff-2026-01-05.md").write_text("x", encoding="utf-8")
    (tmp_path / "undated.txt").write_text("x", encoding="utf-8")
    notes = load_notes(tmp_path)
    assert [n.name for n in notes] == ["z-kickoff-2026-01-05.md", "a-status.md", "undated.txt"]
    assert notes[0].date == date(2026, 1, 5)
    assert notes[2].date is None


def test_title_and_span(sample_notes: list) -> None:
    kickoff = sample_notes[0]
    assert kickoff.title and kickoff.title.startswith("Kickoff")
    assert kickoff.span(7, 8).startswith("Scope: scheduling")
    assert "patient portal" in kickoff.span(7, 8)
