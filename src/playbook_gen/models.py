"""Structured data model shared by the rule-based extractor, the LLM extractor and the renderer.

Two layers:

* ``Fact`` - one atomic thing found in one note (a decision, an owner, a go-live date...).
  Every fact carries a ``Citation`` and a ``text`` excerpt that is copied from the cited lines.
* ``Playbook`` - the assembled document: facts grouped into sections, with conflicts and
  owner changes worked out across notes.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

NO_SOURCE = "No source in notes - confirm with client"

FactKind = Literal[
    "client",
    "product",
    "scope",
    "go_live",
    "milestone",
    "owner",
    "action",
    "decision",
    "risk",
    "mitigation",
    "question",
    "answer",
    "readiness",
    "cutover",
    "hypercare",
]

FACT_KINDS: tuple[str, ...] = FactKind.__args__  # type: ignore[attr-defined]

READINESS_AREAS: tuple[str, ...] = (
    "Training",
    "Interfaces",
    "Data conversion",
    "Payer enrollment",
    "Testing",
    "Cutover",
)


class Citation(BaseModel):
    """A pointer to an inclusive, 1-based line range in one note file."""

    model_config = ConfigDict(frozen=True)

    file: str
    start: int = Field(ge=1)
    end: int = Field(ge=1)

    @property
    def label(self) -> str:
        lines = f"L{self.start}" if self.start == self.end else f"L{self.start}-{self.end}"
        return f"[{self.file} {lines}]"


class Fact(BaseModel):
    """One extracted statement with its source."""

    kind: FactKind
    text: str
    citation: Citation
    area: str | None = None
    person: str | None = None
    date: str | None = None  # ISO yyyy-mm-dd
    status: str | None = None


class Sourced(BaseModel):
    """A verbatim excerpt plus the citations that support it.

    ``value`` is an optional normalised value derived from the excerpt (for example an ISO
    date parsed from "Mon 5/18"), shown next to the excerpt so readers can check it.
    """

    text: str
    citations: list[Citation]
    value: str | None = None

    @property
    def cite(self) -> str:
        return " ".join(c.label for c in self.citations)


class SummaryField(BaseModel):
    label: str
    items: list[Sourced] = []


class OwnerChange(BaseModel):
    person: str
    citation: Citation


class RoleRow(BaseModel):
    area: str
    owner: str
    citation: Citation
    previous: list[OwnerChange] = []


class StatusChange(BaseModel):
    status: str
    text: str
    citation: Citation


class ReadinessRow(BaseModel):
    area: str
    status: StatusChange | None = None
    history: list[StatusChange] = []
    owner: RoleRow | None = None


class Action(BaseModel):
    text: str
    owner: str | None
    due: str | None
    citation: Citation


class Milestone(BaseModel):
    date: str | None
    text: str
    citation: Citation
    label: str | None = None  # e.g. "Go-live"; shown before the verbatim excerpt


class Risk(BaseModel):
    text: str
    citation: Citation
    mitigations: list[Sourced] = []


class ConflictValue(BaseModel):
    value: str
    citations: list[Citation]


class Conflict(BaseModel):
    topic: str
    values: list[ConflictValue]
    latest: str

    @property
    def summary(self) -> str:
        return f"{len(self.values)} different values in notes; latest note says {self.latest}"


class NoteInfo(BaseModel):
    file: str
    date: str | None
    title: str | None
    line_count: int


class DroppedItem(BaseModel):
    """An LLM-proposed fact the validator rejected, kept so a human can review it."""

    kind: str
    text: str
    claimed: str
    reason: str


class Playbook(BaseModel):
    source_label: str
    mode: Literal["offline", "llm"] = "offline"
    notes: list[NoteInfo]
    summary: list[SummaryField]
    roles: list[RoleRow]
    milestones: list[Milestone]
    readiness: list[ReadinessRow]
    actions: list[Action]
    risks: list[Risk]
    decisions: list[Sourced]
    open_questions: list[Sourced]
    conflicts: list[Conflict]
    cutover: list[Sourced]
    hypercare: list[Sourced]
    dropped: list[DroppedItem] = []

    def all_citations(self) -> list[tuple[str, Citation]]:
        """Every (text, citation) pair that appears in the playbook, for verification."""
        pairs: list[tuple[str, Citation]] = []
        for field in self.summary:
            pairs += [(s.text, c) for s in field.items for c in s.citations]
        for row in self.roles:
            pairs.append((row.owner, row.citation))
            pairs += [(p.person, p.citation) for p in row.previous]
        for m in self.milestones:
            pairs.append((m.text, m.citation))
        for r in self.readiness:
            pairs += [(h.text, h.citation) for h in r.history]
        pairs += [(a.text, a.citation) for a in self.actions]
        for risk in self.risks:
            pairs.append((risk.text, risk.citation))
            pairs += [(m.text, c) for m in risk.mitigations for c in m.citations]
        for group in (self.decisions, self.open_questions, self.cutover, self.hypercare):
            pairs += [(s.text, c) for s in group for c in s.citations]
        return pairs
