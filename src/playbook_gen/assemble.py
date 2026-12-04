"""Turn a flat list of cited facts into a playbook: latest values, history and conflicts.

Rules (all deterministic):

* Notes are ordered oldest meeting first; for any single-valued fact the latest note wins.
* Two different go-live dates, two different owners for one area, or a milestone whose date
  moved are listed as conflicts with every citation, so nothing is silently overwritten.
* A question counts as answered if the next line is an ``A:`` line, or a later answer shares
  at least half of the question's content words. Everything else is an open question.
* A mitigation belongs to the closest risk above it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .extract import classify_area
from .models import (
    READINESS_AREAS,
    Action,
    Citation,
    Conflict,
    ConflictValue,
    DroppedItem,
    Fact,
    Milestone,
    NoteInfo,
    OwnerChange,
    Playbook,
    ReadinessRow,
    Risk,
    RoleRow,
    Sourced,
    StatusChange,
    SummaryField,
)
from .notes import Note
from .textmatch import content_tokens, support_ratio

ANSWER_MATCH_THRESHOLD = 0.5
_PAREN = re.compile(r"\(.*?\)")
_HAS_DIGIT = re.compile(r"\d")


def _note_info(note: Note) -> NoteInfo:
    return NoteInfo(
        file=note.name,
        date=note.date.isoformat() if note.date else None,
        title=note.title,
        line_count=len(note.lines),
    )


def _expand_names(facts: list[Fact]) -> dict[str, str]:
    """Map a bare first name ("Theo") to the one full name that starts with it, if unique."""
    full = sorted({f.person for f in facts if f.person and " " in f.person})
    mapping: dict[str, str] = {}
    for name in {f.person for f in facts if f.person and " " not in f.person}:
        matches = [n for n in full if n.split()[0] == name]
        if len(matches) == 1:
            mapping[name] = matches[0]
    return mapping


def _distinct_values(
    items: Iterable[tuple[str, Citation]],
) -> list[ConflictValue]:
    """Group (value, citation) pairs by value, keeping first-seen order."""
    grouped: dict[str, list[Citation]] = {}
    for value, cite in items:
        grouped.setdefault(value, []).append(cite)
    return [ConflictValue(value=v, citations=c) for v, c in grouped.items()]


def _milestone_key(text: str) -> tuple[str, ...]:
    """Identity of a milestone ignoring its dates and any parenthetical comment."""
    words = content_tokens(_PAREN.sub(" ", text))
    return tuple(sorted(w for w in words if not _HAS_DIGIT.search(w)))


def _summary(facts: list[Fact], go_live: list[Fact]) -> list[SummaryField]:
    def items(kind: str) -> list[Sourced]:
        return [Sourced(text=f.text, citations=[f.citation]) for f in facts if f.kind == kind]

    latest_go_live = [
        Sourced(text=f.text, citations=[f.citation], value=f.date) for f in go_live[-1:]
    ]
    return [
        SummaryField(label="Client", items=items("client")[-1:]),
        SummaryField(label="Product", items=items("product")[-1:]),
        SummaryField(label="Go-live date", items=latest_go_live),
        SummaryField(label="Scope", items=items("scope")),
    ]


def _roles(facts: list[Fact], conflicts: list[Conflict]) -> list[RoleRow]:
    by_area: dict[str, list[Fact]] = {}
    for f in facts:
        if f.kind == "owner" and f.person:
            by_area.setdefault((f.area or "Unspecified area").lower(), []).append(f)
    rows: list[RoleRow] = []
    for history in by_area.values():
        latest = history[-1]
        area = latest.area or "Unspecified area"
        previous = [
            OwnerChange(person=f.person or "", citation=f.citation)
            for f in history[:-1]
            if f.person != latest.person
        ]
        rows.append(
            RoleRow(
                area=area, owner=latest.person or "", citation=latest.citation, previous=previous
            )
        )
        values = _distinct_values((f.person or "", f.citation) for f in history)
        if len(values) > 1:
            conflicts.append(
                Conflict(topic=f"Owner: {area}", values=values, latest=latest.person or "")
            )
    return rows


def _milestones(facts: list[Fact], conflicts: list[Conflict]) -> list[Milestone]:
    groups: dict[tuple[str, ...], list[Fact]] = {}
    for f in facts:
        if f.kind == "milestone":
            groups.setdefault(_milestone_key(f.text) or (f.text,), []).append(f)
    milestones: list[Milestone] = []
    for history in groups.values():
        latest = history[-1]
        milestones.append(Milestone(date=latest.date, text=latest.text, citation=latest.citation))
        values = _distinct_values((f.date or "no date", f.citation) for f in history)
        if len(values) > 1:
            conflicts.append(
                Conflict(
                    topic=f"Milestone date: {latest.text}",
                    values=values,
                    latest=latest.date or "no date",
                )
            )
    return milestones


def _readiness(facts: list[Fact], roles: list[RoleRow]) -> list[ReadinessRow]:
    rows: list[ReadinessRow] = []
    for area in READINESS_AREAS:
        history = [
            StatusChange(status=f.status or "", text=f.text, citation=f.citation)
            for f in facts
            if f.kind == "readiness" and f.area == area
        ]
        owner = next((r for r in reversed(roles) if classify_area(r.area) == area), None)
        rows.append(
            ReadinessRow(
                area=area, status=history[-1] if history else None, history=history, owner=owner
            )
        )
    return rows


def _risks(facts: list[Fact]) -> list[Risk]:
    risks: list[Risk] = []
    for f in facts:
        if f.kind == "risk":
            risks.append(Risk(text=f.text, citation=f.citation))
        elif f.kind == "mitigation":
            mitigation = Sourced(text=f.text, citations=[f.citation])
            if risks:
                risks[-1].mitigations.append(mitigation)
            else:  # a mitigation with no risk above it is still shown, never dropped
                risks.append(Risk(text=f.text, citation=f.citation))
    return risks


def _open_questions(facts: list[Fact]) -> list[Sourced]:
    questions = [f for f in facts if f.kind == "question"]
    answers = [f for f in facts if f.kind == "answer"]
    order = {id(f): i for i, f in enumerate(facts)}
    used: set[int] = set()
    open_items: list[Sourced] = []
    for q in questions:
        direct = next(
            (
                a
                for a in answers
                if a.citation.file == q.citation.file and a.citation.start == q.citation.end + 1
            ),
            None,
        )
        if direct is not None:
            used.add(id(direct))
            continue
        later = [a for a in answers if id(a) not in used and order[id(a)] > order[id(q)]]
        match = next(
            (a for a in later if support_ratio(q.text, a.text) >= ANSWER_MATCH_THRESHOLD), None
        )
        if match is not None:
            used.add(id(match))
            continue
        open_items.append(Sourced(text=q.text, citations=[q.citation]))
    return open_items


def build_playbook(
    notes: list[Note],
    facts: list[Fact],
    source_label: str,
    mode: str = "offline",
    dropped: list[DroppedItem] | None = None,
) -> Playbook:
    """Assemble a ``Playbook`` from facts. ``notes`` must be ordered oldest first."""
    rank = {n.name: i for i, n in enumerate(notes)}
    facts = sorted(facts, key=lambda f: (rank.get(f.citation.file, len(rank)), f.citation.start))
    names = _expand_names(facts)
    facts = [
        f.model_copy(update={"person": names.get(f.person, f.person)}) if f.person else f
        for f in facts
    ]
    note_dates = {n.name: n.date.isoformat() if n.date else None for n in notes}
    conflicts: list[Conflict] = []

    go_live = [f for f in facts if f.kind == "go_live" and f.date]
    go_live_values = _distinct_values((f.date or "", f.citation) for f in go_live)
    if len(go_live_values) > 1:
        conflicts.append(
            Conflict(topic="Go-live date", values=go_live_values, latest=go_live[-1].date or "")
        )

    roles = _roles(facts, conflicts)
    milestones = _milestones(facts, conflicts)
    if go_live:
        current = go_live[-1]
        milestones.append(
            Milestone(
                date=current.date, text=current.text, citation=current.citation, label="Go-live"
            )
        )
    milestones.sort(key=lambda m: (m.date or "9999-99-99", m.citation.file, m.citation.start))

    def sourced(kind: str, dated: bool = False) -> list[Sourced]:
        return [
            Sourced(
                text=f.text,
                citations=[f.citation],
                value=note_dates.get(f.citation.file) if dated else None,
            )
            for f in facts
            if f.kind == kind
        ]

    return Playbook(
        source_label=source_label,
        mode=mode,  # type: ignore[arg-type]
        notes=[_note_info(n) for n in notes],
        summary=_summary(facts, go_live),
        roles=roles,
        milestones=milestones,
        readiness=_readiness(facts, roles),
        actions=[
            Action(text=f.text, owner=f.person, due=f.date, citation=f.citation)
            for f in facts
            if f.kind == "action"
        ],
        risks=_risks(facts),
        decisions=sourced("decision", dated=True),
        open_questions=_open_questions(facts),
        conflicts=conflicts,
        cutover=sourced("cutover"),
        hypercare=sourced("hypercare"),
        dropped=dropped or [],
    )
