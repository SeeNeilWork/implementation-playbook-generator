from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from playbook_gen.assemble import build_playbook
from playbook_gen.extract import extract_all
from playbook_gen.models import Playbook
from playbook_gen.notes import Note, load_notes

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"


@pytest.fixture(scope="session")
def sample_notes() -> list[Note]:
    return load_notes(SAMPLES)


@pytest.fixture(scope="session")
def sample_playbook(sample_notes: list[Note]) -> Playbook:
    return build_playbook(sample_notes, extract_all(sample_notes), "samples")


@pytest.fixture
def make_notes(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    """Write {file name: text} into a fresh folder and return the folder."""

    def _make(files: dict[str, str]) -> Path:
        folder = tmp_path / "notes"
        folder.mkdir(exist_ok=True)
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
        return folder

    return _make


def playbook_for(folder: Path) -> Playbook:
    notes = load_notes(folder)
    return build_playbook(notes, extract_all(notes), folder.name)
