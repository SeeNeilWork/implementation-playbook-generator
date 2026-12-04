"""Business rules the playbook must satisfy, checked against the sample notes and small cases."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from conftest import SAMPLES, playbook_for
from playbook_gen.models import Citation, Playbook
from playbook_gen.notes import Note
from playbook_gen.textmatch import normalize


def cited_text(c: Citation) -> str:
    lines = (SAMPLES / c.file).read_text(encoding="utf-8").splitlines()
    return " ".join(line.strip() for line in lines[c.start - 1 : c.end])


def test_every_citation_points_at_lines_containing_the_text(sample_playbook: Playbook) -> None:
    pairs = sample_playbook.all_citations()
    assert len(pairs) >= 55
    for text, cite in pairs:
        assert normalize(text) in normalize(cited_text(cite)), (text, cite.label)


def test_moved_go_live_date_is_a_conflict_with_both_sources(sample_playbook: Playbook) -> None:
    conflict = next(c for c in sample_playbook.conflicts if c.topic == "Go-live date")
    values = {v.value: [c.label for c in v.citations] for v in conflict.values}
    assert values == {
        "2026-05-04": ["[kickoff-2026-03-02.md L9]"],
        "2026-05-18": ["[status-2026-04-20.md L5]", "[go-no-go-2026-05-11.md L6]"],
    }
    assert conflict.latest == "2026-05-18"
    assert "5/4" in cited_text(conflict.values[0].citations[0])
    assert "5/18" in cited_text(conflict.values[1].citations[0])


def test_summary_uses_latest_go_live_date(sample_playbook: Playbook) -> None:
    field = next(f for f in sample_playbook.summary if f.label == "Go-live date")
    assert field.items[0].value == "2026-05-18"
    assert field.items[0].citations[0].file == "go-no-go-2026-05-11.md"


def test_reassigned_owner_shows_latest_owner_and_the_change(sample_playbook: Playbook) -> None:
    training = next(r for r in sample_playbook.roles if r.area == "Training")
    assert training.owner == "Marcus Ebbing"
    assert training.citation.label == "[status-2026-04-20.md L7]"
    assert [(p.person, p.citation.label) for p in training.previous] == [
        ("Priya Castellane", "[kickoff-2026-03-02.md L14]")
    ]
    conflict = next(c for c in sample_playbook.conflicts if c.topic == "Owner: Training")
    assert [v.value for v in conflict.values] == ["Priya Castellane", "Marcus Ebbing"]
    readiness = next(r for r in sample_playbook.readiness if r.area == "Training")
    assert readiness.owner is not None and readiness.owner.owner == "Marcus Ebbing"


def test_unanswered_question_is_open_and_answered_ones_are_not(sample_playbook: Playbook) -> None:
    open_q = [(q.text, q.cite) for q in sample_playbook.open_questions]
    assert open_q == [
        (
            "who signs off on the fee schedule load - Odette or Gus?",
            "[kickoff-2026-03-02.md L29]",
        )
    ]
    # Answered on the next line (A/R, sandbox) or in a later note (Kestrelline notice).
    texts = " ".join(t for t, _ in open_q)
    assert "A/R" not in texts and "sandbox" not in texts and "Kestrelline" not in texts


def test_failed_interface_test_then_fixed(sample_playbook: Playbook) -> None:
    row = next(r for r in sample_playbook.readiness if r.area == "Interfaces")
    assert row.status is not None and row.status.status == "Complete"
    assert [h.status for h in row.history] == ["In progress", "Failed", "Complete"]
    failed = row.history[1]
    assert failed.citation.file == "interface-testing-2026-04-08.md"
    assert "FAILED" in cited_text(failed.citation)


def test_payer_enrollment_still_pending(sample_playbook: Playbook) -> None:
    row = next(r for r in sample_playbook.readiness if r.area == "Payer enrollment")
    assert row.status is not None and row.status.status == "Pending"
    assert "Larkspur" in row.status.text


def test_milestone_that_moved_is_flagged(sample_playbook: Playbook) -> None:
    conflict = next(c for c in sample_playbook.conflicts if c.topic.startswith("Milestone date"))
    assert [v.value for v in conflict.values] == ["2026-04-20", "2026-05-04"]
    dates = [m.date for m in sample_playbook.milestones]
    assert "2026-04-20" not in dates  # superseded date is not shown as current
    assert dates == sorted(dates)


def test_section_without_source_is_empty_not_invented(sample_playbook: Playbook) -> None:
    assert sample_playbook.hypercare == []
    data_conversion = next(r for r in sample_playbook.readiness if r.area == "Data conversion")
    assert data_conversion.owner is None


def test_mitigation_attaches_to_nearest_risk(sample_playbook: Playbook) -> None:
    risk = next(r for r in sample_playbook.risks if r.text.startswith("only 1 billing"))
    assert risk.citation.label == "[kickoff-2026-03-02.md L26-27]"
    assert [m.text for m in risk.mitigations] == ["cross train Bea on charge entry before go live"]


def test_first_names_expand_to_unique_full_names(sample_playbook: Playbook) -> None:
    owners = {a.owner for a in sample_playbook.actions}
    assert "Theo Brannick" in owners and "Theo" not in owners


def test_decisions_carry_meeting_date(sample_playbook: Playbook) -> None:
    assert sample_playbook.decisions[0].value == "2026-03-02"


def test_notes_without_any_tags_produce_placeholders(
    make_notes: Callable[[dict[str, str]], Path],
) -> None:
    pb = playbook_for(make_notes({"chat-2026-01-01.md": "just chatting about lunch\n"}))
    assert all(not f.items for f in pb.summary)
    assert pb.roles == [] and pb.milestones == [] and pb.conflicts == []
    assert all(r.status is None and r.owner is None for r in pb.readiness)


def test_orphan_mitigation_is_kept_and_later_answer_must_overlap(
    make_notes: Callable[[dict[str, str]], Path],
) -> None:
    pb = playbook_for(
        make_notes(
            {
                "a-2026-01-01.md": "Mitigation: keep paper backup\nQ: who prints wristbands?\n",
                "b-2026-01-08.md": "A: lunch is at noon\nOwner: Billing - @Gus Penhallow\n",
            }
        )
    )
    assert [r.text for r in pb.risks] == ["keep paper backup"]
    assert [q.text for q in pb.open_questions] == ["who prints wristbands?"]
    assert pb.roles[0].previous == []


def test_same_owner_repeated_is_not_a_conflict(
    make_notes: Callable[[dict[str, str]], Path],
) -> None:
    pb = playbook_for(
        make_notes(
            {
                "a-2026-01-01.md": "Owner: Training - @Priya Castellane\n",
                "b-2026-01-08.md": "Owner: training - @Priya Castellane\n",
            }
        )
    )
    assert pb.conflicts == []
    assert len(pb.roles) == 1 and pb.roles[0].previous == []


def test_note_order_follows_meeting_dates(sample_notes: list[Note]) -> None:
    assert sample_notes[0].name.startswith("kickoff")
    assert sample_notes[-1].name.startswith("go-no-go")
