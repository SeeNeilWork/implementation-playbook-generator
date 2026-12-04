from __future__ import annotations

from datetime import date

import pytest

from playbook_gen.extract import classify_area, classify_status, extract_note, find_dates
from playbook_gen.models import Citation
from playbook_gen.notes import Note
from playbook_gen.textmatch import normalize


def note(text: str, name: str = "n-2026-03-02.md") -> Note:
    return Note(name=name, lines=tuple(text.splitlines()), date=date(2026, 3, 2), title=None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Go-live 2026-05-18", [date(2026, 5, 18)]),
        ("moved to 5/18", [date(2026, 5, 18)]),
        ("Mon 5/4/2026 then 6/1/27", [date(2026, 5, 4), date(2027, 6, 1)]),
        ("kickoff May 4th, wrap Jun 30", [date(2026, 5, 4), date(2026, 6, 30)]),
        ("13/45 is not a date, nor is 24/7", []),
        ("all 10 ORM msgs, 3-5 wks", []),
    ],
)
def test_find_dates(text: str, expected: list[date]) -> None:
    assert find_dates(text, 2026) == expected


def test_year_less_dates_need_a_note_year() -> None:
    assert find_dates("5/18", None) == []
    assert find_dates("2026-05-18", None) == [date(2026, 5, 18)]


def test_area_and_status_priority() -> None:
    assert classify_area("orders interface test FAILED") == "Interfaces"
    assert classify_area("end-to-end testing") == "Testing"
    assert classify_area("weather") is None
    assert (
        classify_status("super user sessions done, end user training in progress") == "In progress"
    )
    assert classify_status("not started yet") == "Not started"
    assert classify_status("blocked on vendor") == "Blocked"


def test_tagged_item_with_indented_continuation_cites_full_range() -> None:
    facts = extract_note(note("# T\nRisk: one biller only\n  needs a backup\nnext line"))
    risk = facts[0]
    assert risk.kind == "risk"
    assert risk.citation == Citation(file="n-2026-03-02.md", start=2, end=3)
    assert risk.text == "one biller only needs a backup"


def test_indented_tag_starts_a_new_item() -> None:
    facts = extract_note(note("Risk: thin staffing\n  Mitigation: cross train"))
    assert [f.kind for f in facts] == ["risk", "mitigation"]


def test_owner_and_action_fields() -> None:
    facts = extract_note(
        note(
            "Owner: Training -> @Marcus Ebbing (backfill)\n"
            "- Action: @Gus Penhallow send payer list by 3/9\n"
            "AI: @Bea book rooms for 4/20\n"
            "Owner: nobody named yet"
        )
    )
    owner, action, ai, vague = facts
    assert (owner.area, owner.person) == ("Training", "Marcus Ebbing")
    assert (action.person, action.date) == ("Gus Penhallow", "2026-03-09")
    assert (ai.kind, ai.person, ai.date) == ("action", "Bea", None)  # "for", not "due"/"by"
    assert (vague.area, vague.person) == (None, None)


def test_untagged_heuristics() -> None:
    facts = extract_note(
        note(
            "we agreed to keep paper superbills for 1 wk\n"
            "biggest risk is the lab feed\n"
            "who owns the printer setup?\n"
            "go-live pushed to 6/1\n"
            "hypercare: 2 wks onsite\n"
            "post go-live support from the vendor desk\n"
            "payer enrollment blocked on tax ID\n"
            "Status: data conversion not started"
        )
    )
    kinds = [(f.kind, f.citation.start) for f in facts]
    assert ("decision", 1) in kinds
    assert ("risk", 2) in kinds
    assert ("question", 3) in kinds
    assert ("go_live", 4) in kinds
    assert ("hypercare", 5) in kinds
    assert ("hypercare", 6) in kinds
    readiness = [f for f in facts if f.kind == "readiness"]
    assert [(f.area, f.status) for f in readiness] == [
        ("Payer enrollment", "Blocked"),
        ("Data conversion", "Not started"),
    ]
    assert next(f for f in facts if f.kind == "go_live").date == "2026-06-01"


def test_tagged_lines_do_not_trigger_untagged_heuristics() -> None:
    # A risk that mentions a go-live date must not become a go-live date fact.
    facts = extract_note(note("Risk: if lab not fixed we cant go live 5/4"))
    assert [f.kind for f in facts] == ["risk"]


def test_question_and_answer_tags_skip_readiness() -> None:
    facts = extract_note(note("Q: is payer enrollment done?\nA: yes, approved"))
    assert [f.kind for f in facts] == ["question", "answer"]


def test_every_sample_fact_quotes_its_cited_lines(sample_notes: list[Note]) -> None:
    by_name = {n.name: n for n in sample_notes}
    facts = [f for n in sample_notes for f in extract_note(n)]
    assert len(facts) > 50
    for f in facts:
        cited = by_name[f.citation.file].span(f.citation.start, f.citation.end)
        assert normalize(f.text) in normalize(cited), f
        assert f.citation.end <= len(by_name[f.citation.file].lines)
        if f.person:
            assert f.person.split()[0] in cited
        if f.date and f.kind in ("go_live", "milestone"):
            month, day = (int(p) for p in f.date.split("-")[1:])
            assert f"{month}/{day}" in cited, f


def test_headers_are_ignored() -> None:
    facts = extract_note(note("# Status\nDate: 2026-03-02\nAttendees: a, b\n\n"))
    assert facts == []
