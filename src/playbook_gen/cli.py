"""Command-line entry point: ``playbook build NOTES_DIR -o playbook.md [--html playbook.html]``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .assemble import build_playbook
from .extract import extract_all
from .llm import LLMError
from .models import Playbook
from .notes import NotesError, load_notes
from .render import render_html, render_markdown


def generate(folder: Path, use_llm: bool = False, model: str | None = None) -> Playbook:
    """Load notes, extract facts (rules by default, LLM if asked) and assemble the playbook."""
    notes = load_notes(folder)
    label = folder.resolve().name
    if not use_llm:
        return build_playbook(notes, extract_all(notes), source_label=label)
    from .llm import extract_with_llm

    facts, dropped = extract_with_llm(notes, model=model)
    return build_playbook(notes, facts, source_label=label, mode="llm", dropped=dropped)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="playbook",
        description="Build a cited go-live playbook from a folder of meeting notes.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="build a playbook from a folder of .md/.txt notes")
    build.add_argument("notes_dir", type=Path, help="folder containing meeting notes")
    build.add_argument(
        "-o", "--output", type=Path, help="Markdown output file (default: print to stdout)"
    )
    build.add_argument("--html", type=Path, help="also write an HTML version to this file")
    build.add_argument(
        "--llm",
        action="store_true",
        help="extract with the Anthropic API (needs ANTHROPIC_API_KEY); default is offline rules",
    )
    build.add_argument("--model", help="model for --llm (default: claude-sonnet-5-5)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        playbook = generate(args.notes_dir, use_llm=args.llm, model=args.model)
        markdown = render_markdown(playbook)
        if args.output:
            _write(args.output, markdown)
        else:
            sys.stdout.write(markdown)
        if args.html:
            _write(args.html, render_html(markdown))
    except (NotesError, LLMError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: could not write output: {exc}", file=sys.stderr)
        return 2

    print(
        f"Built playbook from {_count(len(playbook.notes), 'note')}: "
        f"{_count(len(playbook.conflicts), 'conflict')}, "
        f"{_count(len(playbook.open_questions), 'open question')}.",
        file=sys.stderr,
    )
    return 0


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
