"""Rule-based, offline extraction of facts from meeting notes.

Two kinds of signal are used:

1. Tagged lines - ``Decision:``, ``Action:``, ``Owner:``, ``Risk:``, ``Q:`` and so on (see
   ``TAGS``). A tagged line plus any indented lines under it form one item, so a citation can
   span several lines.
2. Heuristics on untagged lines - a "go-live" phrase with a date, a readiness area keyword with
   a status word ("payer enrollment ... still pending"), "decided"/"agreed", "risk", a trailing
   question mark, and hypercare keywords.

Every ``Fact.text`` is copied verbatim from the cited lines; nothing is paraphrased.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from functools import partial

from .models import Citation, Fact
from .notes import Note

TAGS: dict[str, str] = {
    "client": "client",
    "product": "product",
    "scope": "scope",
    "go-live": "go_live",
    "go live": "go_live",
    "golive": "go_live",
    "go-live date": "go_live",
    "milestone": "milestone",
    "owner": "owner",
    "action": "action",
    "ai": "action",
    "todo": "action",
    "decision": "decision",
    "decided": "decision",
    "risk": "risk",
    "mitigation": "mitigation",
    "q": "question",
    "question": "question",
    "a": "answer",
    "answer": "answer",
    "cutover": "cutover",
    "hypercare": "hypercare",
    "post-live": "hypercare",
    "status": "status",
}

_TAG_LINE = re.compile(
    r"^\s*(?:[-*]\s+)?(?P<tag>"
    + "|".join(sorted((re.escape(t) for t in TAGS), key=len, reverse=True))
    + r")\s*:\s*(?P<body>.*?)\s*$",
    re.IGNORECASE,
)
_HEADER_LINE = re.compile(r"^\s*(?:#|date\s*:|attendees\s*:)", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*]\s+)?")

_NAME = r"[A-Z][a-zA-Z'-]+(?:\s+[A-Z][a-zA-Z'-]+)?"
MENTION = re.compile(r"@(" + _NAME + r")")

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
_DATE_PATTERNS = (
    re.compile(r"\b(?P<y>20\d\d)-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b"),
    re.compile(r"(?<![\d/])(?P<m>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>\d{4}|\d{2}))?(?![\d/])"),
    re.compile(
        r"\b(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+"
        r"(?P<d>\d{1,2})(?:st|nd|rd|th)?\b",
        re.IGNORECASE,
    ),
)
_GO_LIVE = re.compile(r"\bgo[- ]?live\b", re.IGNORECASE)
_DUE = re.compile(r"\b(?:due|by)\b", re.IGNORECASE)
_OWNER_SEPARATORS = " -:=>" + chr(0x2013) + chr(0x2192)  # also en dash and arrow

# Order matters: the first matching area wins, so "interface test" is Interfaces, not Testing.
AREA_KEYWORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Payer enrollment", re.compile(r"payer enrol|enrollment|enrolment|credentialing", re.I)),
    ("Data conversion", re.compile(r"conversion|data migration|data load", re.I)),
    ("Interfaces", re.compile(r"interface|\bhl7\b", re.I)),
    ("Cutover", re.compile(r"cut ?over", re.I)),
    ("Training", re.compile(r"training|super ?users?\b|classroom", re.I)),
    ("Testing", re.compile(r"testing|\buat\b|end-to-end|test scripts?", re.I)),
)
# Order matters: "in progress" beats "done" when a line mentions both.
STATUS_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Not started", re.compile(r"not (?:yet )?started", re.I)),
    ("Failed", re.compile(r"\bfail(?:ed|s)?\b", re.I)),
    ("Blocked", re.compile(r"\bblocked\b", re.I)),
    ("Pending", re.compile(r"\bpending\b|waiting on", re.I)),
    ("In progress", re.compile(r"in progress|underway|\bstarted\b", re.I)),
    ("Complete", re.compile(r"\bcompleted?\b|\bdone\b|\bpass(?:ed)?\b|signed off|approved", re.I)),
)
_DECISION_WORDS = re.compile(r"\b(?:decided|agreed)\b", re.I)
_RISK_WORDS = re.compile(r"\brisks?\b", re.I)
_HYPERCARE_WORDS = re.compile(r"hypercare|post[- ]go[- ]live support|post[- ]live support", re.I)


def find_dates(text: str, default_year: int | None) -> list[date]:
    """All dates in ``text`` in order of appearance. Year-less dates use ``default_year``."""
    found: list[tuple[int, date]] = []
    for pattern in _DATE_PATTERNS:
        for m in pattern.finditer(text):
            parts = m.groupdict()
            month = _MONTHS[parts["mon"][:3].lower()] if parts.get("mon") else int(parts["m"])
            year_text = parts.get("y")
            if year_text:
                year = int(year_text) + (2000 if len(year_text) == 2 else 0)
            elif default_year is not None:
                year = default_year
            else:
                continue
            try:
                found.append((m.start(), date(year, month, int(parts["d"]))))
            except ValueError:
                continue
    return [d for _, d in sorted(found, key=lambda pair: pair[0])]


def classify_area(text: str) -> str | None:
    for area, pattern in AREA_KEYWORDS:
        if pattern.search(text):
            return area
    return None


def classify_status(text: str) -> str | None:
    for status, pattern in STATUS_WORDS:
        if pattern.search(text):
            return status
    return None


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _blocks(note: Note) -> list[tuple[int, int, str | None, str]]:
    """Group lines into items: (start, end, tag or None, text).

    An item is one non-blank line plus following indented, untagged lines.
    """
    blocks: list[tuple[int, int, str | None, str]] = []
    lines = note.lines
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or _HEADER_LINE.match(line):
            i += 1
            continue
        m = _TAG_LINE.match(line)
        tag = TAGS[m.group("tag").lower()] if m else None
        parts = [m.group("body") if m else _BULLET.sub("", line).strip()]
        start = i + 1
        i += 1
        while i < len(lines) and lines[i][:1] in (" ", "\t") and lines[i].strip():
            if _TAG_LINE.match(lines[i]):
                break
            parts.append(lines[i].strip())
            i += 1
        text = " ".join(p for p in parts if p)
        if text:
            blocks.append((start, i, tag, text))
    return blocks


def extract_note(note: Note) -> list[Fact]:
    """Extract every fact from one note, in line order."""
    year = note.date.year if note.date else None
    facts: list[Fact] = []
    for start, end, tag, text in _blocks(note):
        add = partial(_append, facts, text, Citation(file=note.name, start=start, end=end))
        dates = find_dates(text, year)
        mention = MENTION.search(text)
        person = mention.group(1) if mention else None

        if tag == "go_live":
            add("go_live", date=_iso(dates[-1] if dates else None))
        elif tag == "milestone":
            add("milestone", date=_iso(dates[0] if dates else None))
        elif tag == "owner":
            area = text.split("@", 1)[0].strip(_OWNER_SEPARATORS) if person else None
            add("owner", area=area or None, person=person)
        elif tag == "action":
            due_match = _DUE.search(text)
            due = find_dates(text[due_match.end() :], year) if due_match else []
            add("action", person=person, date=_iso(due[0] if due else None))
        elif tag in ("status", None):
            area, status = classify_area(text), classify_status(text)
            if area and status:
                add("readiness", area=area, status=status)
            if tag is None:
                _untagged(text, dates, add)
        else:
            add(tag)
    return facts


def _append(
    facts: list[Fact], text: str, citation: Citation, kind: str, **fields: str | None
) -> None:
    facts.append(Fact(kind=kind, text=text, citation=citation, **fields))  # type: ignore[arg-type]


def _untagged(text: str, dates: list[date], add: Callable[..., None]) -> None:
    """Keyword heuristics for lines without a tag."""
    if _GO_LIVE.search(text) and dates:
        add("go_live", date=_iso(dates[-1]))
    if _DECISION_WORDS.search(text):
        add("decision")
    if _RISK_WORDS.search(text):
        add("risk")
    if text.rstrip().endswith("?"):
        add("question")
    if _HYPERCARE_WORDS.search(text):
        add("hypercare")


def extract_all(notes: list[Note]) -> list[Fact]:
    """Extract facts from every note, keeping note order then line order."""
    return [fact for note in notes for fact in extract_note(note)]
