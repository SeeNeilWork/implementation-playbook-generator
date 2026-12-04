from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from conftest import playbook_for
from playbook_gen.models import NO_SOURCE, Playbook
from playbook_gen.render import render_html, render_markdown

SECTIONS = [
    "## 1. Project summary",
    "## 2. Roles and owners",
    "## 3. Timeline and milestones",
    "## 4. Readiness checklist",
    "## 5. Risks and mitigations",
    "## 6. Decisions log",
    "## 7. Open questions and conflicts",
    "## 8. Cutover and go-live day plan",
    "## 9. Post go-live support (hypercare) plan",
]


CONFLICT_HEADLINE = re.compile(r"^- \*\*.+\*\* - \d+ different values in notes")


def section(markdown: str, heading: str) -> str:
    start = markdown.index(heading)
    nxt = markdown.find("\n## ", start + len(heading))
    return markdown[start : nxt if nxt != -1 else None]


def test_all_sections_present_in_order(sample_playbook: Playbook) -> None:
    md = render_markdown(sample_playbook)
    positions = [md.index(s) for s in SECTIONS]
    assert positions == sorted(positions)


def test_hypercare_section_says_no_source(sample_playbook: Playbook) -> None:
    md = render_markdown(sample_playbook)
    assert section(md, SECTIONS[8]).strip().endswith(NO_SOURCE)


def test_conflicts_rendered_with_both_citations(sample_playbook: Playbook) -> None:
    md = section(render_markdown(sample_playbook), SECTIONS[6])
    assert "**Go-live date**" in md
    assert "2026-05-04: [kickoff-2026-03-02.md L9]" in md
    assert "2026-05-18: [status-2026-04-20.md L5] [go-no-go-2026-05-11.md L6]" in md
    assert "who signs off on the fee schedule load" in md


def test_owner_change_rendered(sample_playbook: Playbook) -> None:
    md = section(render_markdown(sample_playbook), SECTIONS[1])
    assert (
        "| Training | Marcus Ebbing | [status-2026-04-20.md L7] | "
        "Priya Castellane [kickoff-2026-03-02.md L14] |" in md
    )


def test_every_bullet_and_table_row_has_a_citation_or_placeholder(
    sample_playbook: Playbook,
) -> None:
    md = render_markdown(sample_playbook)
    body = md[md.index(SECTIONS[0]) : md.index("## Source notes")]
    for line in body.splitlines():
        is_row = line.startswith("| ") and not line.startswith(("| Field", "| Area", "| Date"))
        is_row = is_row and not line.startswith(("| Owner |", "| Meeting date"))
        if CONFLICT_HEADLINE.match(line):  # its citations are on the sub-bullets below
            continue
        if line.lstrip().startswith("- ") or is_row:
            assert re.search(r"\[[\w.-]+\.(md|txt) L\d+(-\d+)?\]", line) or NO_SOURCE in line, line


def test_empty_notes_render_placeholders_everywhere(
    make_notes: Callable[[dict[str, str]], Path],
) -> None:
    md = render_markdown(playbook_for(make_notes({"x-2026-01-01.md": "nothing useful\n"})))
    for heading in [SECTIONS[1], SECTIONS[2], SECTIONS[4], SECTIONS[5], SECTIONS[7]]:
        assert NO_SOURCE in section(md, heading), heading
    assert md.count(NO_SOURCE) >= 20


def test_pipes_in_note_text_do_not_break_tables(
    make_notes: Callable[[dict[str, str]], Path],
) -> None:
    md = render_markdown(
        playbook_for(make_notes({"x-2026-01-01.md": "Decision: use A | B split\n"}))
    )
    assert "use A \\| B split" in md


def test_html_escapes_raw_html_from_notes(make_notes: Callable[[dict[str, str]], Path]) -> None:
    md = render_markdown(
        playbook_for(make_notes({"x-2026-01-01.md": "Decision: <script>alert(1)</script>\n"}))
    )
    html = render_html(md)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert html.startswith("<!DOCTYPE html>") and "<table>" in html
