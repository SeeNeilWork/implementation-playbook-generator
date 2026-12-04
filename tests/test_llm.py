"""LLM mode with a fake client: no network, no API key needed."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from conftest import SAMPLES
from playbook_gen import cli, llm
from playbook_gen.assemble import build_playbook
from playbook_gen.llm import LLMError, extract_with_llm, parse_response
from playbook_gen.notes import Note
from playbook_gen.render import render_markdown

KICKOFF = "kickoff-2026-03-02.md"
GO_NO_GO = "go-no-go-2026-05-11.md"


def item(kind: str, text: str, file: str, start: int, end: int | None = None, **kw: Any) -> dict:
    return {
        "kind": kind,
        "text": text,
        "file": file,
        "start_line": start,
        "end_line": end or start,
        **kw,
    }


GOOD = [
    item("decision", "all 6 providers go live on the same day", KICKOFF, 19),
    item("go_live", "Go-live confirmed Mon 5/18/2026", GO_NO_GO, 6, date="2026-05-18"),
    item(
        "owner",
        "Training - Priya Castellane",
        KICKOFF,
        14,
        area="Training",
        person="Priya Castellane",
    ),
    item(
        "readiness",
        "payer enrollment Larkspur still pending",
        GO_NO_GO,
        10,
        area="Payer enrollment",
        status="Pending",
    ),
    item("scope", "scheduling, registration ... patient portal OUT of scope", KICKOFF, 7, 8),
]
BAD = [
    # Plausible-sounding but invented: cited line is about the clinic, not hypercare.
    item("hypercare", "Fieldnote provides two weeks of onsite hypercare", KICKOFF, 5),
    item("decision", "anything", KICKOFF, 400),
    item("decision", "anything", "imaginary.md", 1),
    item("owner", "Interfaces - @Theo Brannick", KICKOFF, 15, person="Zed Nobody"),
    item("go_live", "Go-live: Mon 5/4/2026", KICKOFF, 9, date="2026-06-01"),
    item(
        "readiness",
        "interface test FAILED",
        "interface-testing-2026-04-08.md",
        6,
        area="Plumbing",
        status="Failed",
    ),
]


class FakeMessages:
    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        block = types.SimpleNamespace(type="text", text=self.payload)
        return types.SimpleNamespace(content=[block])


class FakeClient:
    def __init__(self, payload: str) -> None:
        self.messages = FakeMessages(payload)


def fake(items: list[dict]) -> FakeClient:
    return FakeClient("Here you go:\n```json\n" + json.dumps({"items": items}) + "\n```")


def test_validator_keeps_supported_and_drops_unsupported(sample_notes: list[Note]) -> None:
    client = fake(GOOD + BAD)
    facts, dropped = extract_with_llm(sample_notes, client=client, model="test-model")
    assert [f.kind for f in facts] == ["decision", "go_live", "owner", "readiness", "scope"]
    reasons = [d.reason for d in dropped]
    assert reasons[0].startswith("cited lines do not support the text")
    assert reasons[1:] == [
        "cited lines do not exist",
        "cited file is not one of the notes",
        "person 'Zed Nobody' is not in the cited lines",
        "date 2026-06-01 is not in the cited lines",
        "unknown readiness area 'Plumbing'",
    ]
    call = client.messages.calls[0]
    assert call["model"] == "test-model"
    assert "  19| Decision: all 6 providers go live" in call["messages"][0]["content"]


def test_kept_items_quote_the_note_not_the_model(sample_notes: list[Note]) -> None:
    facts, _ = extract_with_llm(sample_notes, client=fake(GOOD))
    scope = next(f for f in facts if f.kind == "scope")
    assert scope.text.startswith("Scope: scheduling, registration")
    assert "patient portal is OUT of scope for phase 1" in scope.text
    assert "..." not in scope.text


def test_llm_playbook_reports_dropped_items_and_never_shows_them(
    sample_notes: list[Note],
) -> None:
    facts, dropped = extract_with_llm(sample_notes, client=fake(GOOD + BAD))
    md = render_markdown(build_playbook(sample_notes, facts, "samples", "llm", dropped))
    assert "## Validator report (LLM mode)" in md
    assert 'Dropped hypercare: "Fieldnote provides two weeks of onsite hypercare"' in md
    hypercare = md[md.index("## 9.") : md.index("## Validator report")]
    assert "No source in notes - confirm with client" in hypercare


def test_clean_llm_run_says_so(sample_notes: list[Note]) -> None:
    facts, dropped = extract_with_llm(sample_notes, client=fake(GOOD))
    md = render_markdown(build_playbook(sample_notes, facts, "samples", "llm", dropped))
    assert "Every LLM-extracted item was supported by its cited lines." in md


@pytest.mark.parametrize("payload", ["no json here", '{"items": [{"kind": "nonsense"}]}', "{oops}"])
def test_unusable_responses_raise(payload: str) -> None:
    with pytest.raises(LLMError):
        parse_response(payload)


def test_missing_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY is not set"):
        llm._default_client()


def test_missing_package_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setitem(sys.modules, "anthropic", None)  # makes the import fail
    with pytest.raises(LLMError, match=r"pip install"):
        llm._default_client()


def test_default_client_uses_sdk_without_touching_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    created: list[dict] = []
    fake_sdk = types.SimpleNamespace(Anthropic=lambda **kw: created.append(kw) or "client")
    monkeypatch.setitem(sys.modules, "anthropic", fake_sdk)
    assert llm._default_client() == "client"
    assert created == [{}]  # the SDK reads the key from the environment itself


def test_api_failure_does_not_leak_secrets(
    monkeypatch: pytest.MonkeyPatch, sample_notes: list[Note]
) -> None:
    secret = "sk-test-SECRET-123"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)

    class Exploding:
        def create(self, **kwargs: Any) -> Any:
            raise RuntimeError(f"auth failed for key {secret}")

    client = types.SimpleNamespace(messages=Exploding())
    with pytest.raises(LLMError) as exc:
        extract_with_llm(sample_notes, client=client)
    assert secret not in str(exc.value)
    assert "RuntimeError" in str(exc.value)


def test_cli_llm_mode_uses_mocked_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(llm, "_default_client", lambda: fake(GOOD + BAD))
    out = tmp_path / "p.md"
    assert cli.main(["build", str(SAMPLES), "--llm", "-o", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "(llm mode)" in text and "Dropped decision" in text


def test_cli_llm_without_key_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert cli.main(["build", str(SAMPLES), "--llm"]) == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err
