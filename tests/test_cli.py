from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import ROOT, SAMPLES
from playbook_gen.cli import main
from playbook_gen.models import NO_SOURCE

DOCS = ROOT / "docs"


def test_golden_example_playbook_regenerates_identically(tmp_path: Path) -> None:
    """docs/example-playbook.{md,html} must be exactly what the CLI produces from samples/."""
    md, html = tmp_path / "playbook.md", tmp_path / "playbook.html"
    assert main(["build", str(SAMPLES), "-o", str(md), "--html", str(html)]) == 0
    assert md.read_text(encoding="utf-8") == (DOCS / "example-playbook.md").read_text(
        encoding="utf-8"
    ), "Regenerate with: playbook build samples -o docs/example-playbook.md"
    assert html.read_text(encoding="utf-8") == (DOCS / "example-playbook.html").read_text(
        encoding="utf-8"
    )


def test_stdout_when_no_output_given(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["build", str(SAMPLES)]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("# Go-live playbook")
    assert "Built playbook from 7 notes: 3 conflicts, 1 open question." in err


def test_creates_output_folders(tmp_path: Path) -> None:
    target = tmp_path / "out" / "nested" / "p.md"
    assert main(["build", str(SAMPLES), "-o", str(target)]) == 0
    assert NO_SOURCE in target.read_text(encoding="utf-8")


def test_empty_folder_exits_2_with_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["build", str(tmp_path)]) == 2
    assert "error: No note files" in capsys.readouterr().err


def test_non_utf8_exits_2_with_message(
    make_notes: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    folder = make_notes({"ok.md": "Decision: fine\n"})
    (folder / "latin1.txt").write_bytes(b"Go-live: caf\xe9")
    assert main(["build", str(folder)]) == 2
    assert "latin1.txt is not valid UTF-8" in capsys.readouterr().err


def test_unwritable_output_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    assert main(["build", str(SAMPLES), "-o", str(blocker / "p.md")]) == 2
    assert "could not write output" in capsys.readouterr().err


def test_python_dash_m_entry_point() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "playbook_gen", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0 and "0.1.0" in result.stdout


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "0.1.0" in capsys.readouterr().out
