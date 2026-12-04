"""Optional LLM extraction (``--llm``) with a citation validator.

The model is asked to find playbook items in line-numbered notes and return them as JSON in
the same ``Fact`` schema the rule-based extractor uses, each with a file and line range.
Nothing the model writes is trusted on its own:

* the cited file and lines must exist;
* at least ``MIN_SUPPORT`` of the claim's content words must appear in the cited lines;
* any named person or date must appear in the cited lines.

Items that fail are dropped and listed in the playbook's validator report. Items that pass
are quoted from the cited lines verbatim, so the playbook never shows model-written prose.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from .extract import find_dates
from .models import FACT_KINDS, READINESS_AREAS, Citation, DroppedItem, Fact, FactKind
from .notes import Note
from .textmatch import support_ratio

DEFAULT_MODEL = "claude-sonnet-5-5"
MIN_SUPPORT = 0.6
MAX_TOKENS = 8000

SYSTEM_PROMPT = f"""You extract facts from software implementation meeting notes for a go-live
playbook. Return ONLY a JSON object: {{"items": [...]}}. Each item has:
  "kind": one of {", ".join(FACT_KINDS)}
  "text": the supporting words, copied from the note (do not paraphrase or add facts)
  "file": the note file name exactly as given
  "start_line", "end_line": the 1-based line range that contains the text
  optional "area" (for readiness: one of {", ".join(READINESS_AREAS)}; for owner: the area owned),
  optional "person", optional "date" (YYYY-MM-DD), optional "status" (for readiness).
Only include items that are directly stated in the notes. If unsure, leave the item out."""


class LLMError(Exception):
    """LLM mode could not run (missing key or package, API failure, unusable response)."""


class LLMItem(BaseModel):
    kind: FactKind
    text: str
    file: str
    start_line: int
    end_line: int
    area: str | None = None
    person: str | None = None
    date: str | None = None
    status: str | None = None


class LLMResponse(BaseModel):
    items: list[LLMItem]


class MessagesClient(Protocol):
    """The part of ``anthropic.Anthropic`` we use; tests pass a fake."""

    @property
    def messages(self) -> Any: ...


def _default_client() -> MessagesClient:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise LLMError(
            "ANTHROPIC_API_KEY is not set. Set it to use --llm, or run without --llm "
            "for the offline rule-based mode."
        )
    try:
        import anthropic
    except ImportError as exc:
        raise LLMError("LLM mode needs the 'anthropic' package: pip install -e \".[llm]\"") from exc
    return anthropic.Anthropic()  # reads the key from the environment; never logged


def build_prompt(notes: list[Note]) -> str:
    parts = []
    for note in notes:
        numbered = "\n".join(f"{i:>4}| {line}" for i, line in enumerate(note.lines, start=1))
        parts.append(f'<note file="{note.name}">\n{numbered}\n</note>')
    return "Extract playbook items from these meeting notes.\n\n" + "\n\n".join(parts)


def _response_text(response: Any) -> str:
    return "".join(
        getattr(block, "text", "")
        for block in getattr(response, "content", [])
        if getattr(block, "type", None) == "text"
    )


def parse_response(text: str) -> list[LLMItem]:
    """Parse the model's JSON, tolerating code fences or a sentence around the object."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise LLMError("LLM response did not contain a JSON object")
    try:
        return LLMResponse.model_validate(json.loads(text[start : end + 1])).items
    except (json.JSONDecodeError, ValidationError) as exc:
        raise LLMError(f"LLM response did not match the expected schema: {exc}") from exc


def _check(item: LLMItem, notes: dict[str, Note]) -> str | None:
    """Return why the item is unsupported, or None if its citation holds up."""
    note = notes.get(item.file)
    if note is None:
        return "cited file is not one of the notes"
    if not 1 <= item.start_line <= item.end_line <= len(note.lines):
        return "cited lines do not exist"
    cited = note.span(item.start_line, item.end_line)
    ratio = support_ratio(item.text, cited)
    if ratio < MIN_SUPPORT:
        return f"cited lines do not support the text ({ratio:.0%} word overlap)"
    if item.person and item.person.split()[0].lower() not in cited.lower():
        return f"person '{item.person}' is not in the cited lines"
    if item.date:
        year = note.date.year if note.date else None
        if item.date not in {d.isoformat() for d in find_dates(cited, year)}:
            return f"date {item.date} is not in the cited lines"
    if item.kind == "readiness" and item.area not in READINESS_AREAS:
        return f"unknown readiness area '{item.area}'"
    return None


def validate_items(items: list[LLMItem], notes: list[Note]) -> tuple[list[Fact], list[DroppedItem]]:
    """Split LLM items into verified facts (quoted verbatim) and dropped items."""
    by_name = {n.name: n for n in notes}
    facts: list[Fact] = []
    dropped: list[DroppedItem] = []
    for item in items:
        claimed = f"[{item.file} L{item.start_line}-{item.end_line}]"
        reason = _check(item, by_name)
        if reason:
            dropped.append(
                DroppedItem(kind=item.kind, text=item.text, claimed=claimed, reason=reason)
            )
            continue
        cited = by_name[item.file].span(item.start_line, item.end_line)
        facts.append(
            Fact(
                kind=item.kind,
                text=re.sub(r"^[-*]\s+", "", cited),
                citation=Citation(file=item.file, start=item.start_line, end=item.end_line),
                area=item.area,
                person=item.person,
                date=item.date,
                status=item.status,
            )
        )
    return facts, dropped


def extract_with_llm(
    notes: list[Note], client: MessagesClient | None = None, model: str | None = None
) -> tuple[list[Fact], list[DroppedItem]]:
    """Ask the model for items, then keep only those the validator can confirm."""
    client = client or _default_client()
    try:
        response = client.messages.create(
            model=model or os.environ.get("PLAYBOOK_LLM_MODEL", DEFAULT_MODEL),
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_prompt(notes)}],
        )
    except Exception as exc:  # SDK errors vary; report the type only so nothing sensitive leaks
        raise LLMError(f"LLM request failed ({type(exc).__name__})") from exc
    return validate_items(parse_response(_response_text(response)), notes)
