# implementation-playbook-generator

Turns a folder of messy implementation meeting notes into a client-ready go-live playbook,
where every statement cites the note file and lines it came from.

## The problem

During a software implementation, what you need to know for go-live is spread across weeks
of meeting notes: who owns training, which payer enrollment is still pending, the date that
moved, the interface test that failed and was fixed later. When a go-live playbook is written
from memory at the end, things get missed, outdated facts slip back in, and nobody can tell
where a statement came from.

## What this tool does

`playbook build` reads a folder of `.md`/`.txt` notes and writes a Markdown playbook (and
optionally HTML) with these sections:

1. Project summary (client, product, go-live date, scope)
2. Roles and owners (RACI-style table)
3. Timeline and milestones
4. Readiness checklist: training, interfaces, data conversion, payer enrollment, testing,
   cutover, each with status and owner, plus action items
5. Risks and mitigations
6. Decisions log
7. Open questions and conflicts
8. Cutover and go-live day plan
9. Post go-live support (hypercare) plan

The rules it follows:

- **Every statement is quoted from a note and cited** as `[file Lstart-end]`. The text shown
  is copied from those lines, not reworded.
- **Nothing is invented.** If the notes don't cover a section or field, the playbook says
  `No source in notes - confirm with client`.
- **Conflicts are flagged, not hidden.** If notes disagree (a go-live date that moved, an
  owner who changed, a milestone that slipped), the latest note wins in the main sections and
  the disagreement is listed under *Open questions and conflicts* with every citation.
- **Unanswered questions are surfaced.** A `Q:` with no matching answer goes to *Open
  questions*.

## Example output

The full example is [docs/example-playbook.md](docs/example-playbook.md) (and
[.html](docs/example-playbook.html)), generated from the fictional notes in
[samples/](samples/). Excerpts:

```markdown
| Field | From the notes | Source |
|---|---|---|
| Go-live date | **2026-05-18** - confirmed Mon 5/18/2026 | [go-no-go-2026-05-11.md L6] |

| Area | R - owner (latest) | Source | Earlier owner(s) |
|---|---|---|---|
| Training | Marcus Ebbing | [status-2026-04-20.md L7] | Priya Castellane [kickoff-2026-03-02.md L14] |

| Area | Status | Owner | Latest evidence | Earlier status |
|---|---|---|---|---|
| Interfaces | **Complete** | Theo Brannick [kickoff-2026-03-02.md L15] | orders interface retest PASSED, all 10 ORM msgs accepted after provider ID mapping fix [interface-retest-2026-04-29.md L5] | In progress [status-2026-03-16.md L9]; Failed [interface-testing-2026-04-08.md L6] |
| Payer enrollment | **Pending** | Gus Penhallow [kickoff-2026-03-02.md L16] | payer enrollment: Larkspur Senior Plan still pending, Gus following up daily [go-no-go-2026-05-11.md L10] | In progress [status-2026-03-16.md L6]; Pending [status-2026-04-20.md L11] |

### Unanswered questions

- who signs off on the fee schedule load - Odette or Gus? [kickoff-2026-03-02.md L29]

### Conflicts between notes

- **Go-live date** - 2 different values in notes; latest note says 2026-05-18
  - 2026-05-04: [kickoff-2026-03-02.md L9]
  - 2026-05-18: [status-2026-04-20.md L5] [go-no-go-2026-05-11.md L6]

## 9. Post go-live support (hypercare) plan

No source in notes - confirm with client
```

The last line is deliberate: none of the sample meetings discussed hypercare, so the tool
flags the gap instead of filling it in.

## Quick start

Needs Python 3.11 or newer.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

playbook build samples -o out/playbook.md --html out/playbook.html
pytest --cov
```

Without `-o`, the playbook is printed to stdout. `python -m playbook_gen build ...` works too.

To regenerate the committed example (a test checks it is byte-for-byte identical):

```bash
playbook build samples -o docs/example-playbook.md --html docs/example-playbook.html
```

Clear errors (exit code 2, no traceback) are given for a missing or empty folder, an
unreadable file, or a file that is not UTF-8.

## How extraction, citations and conflict flagging work

**Reading notes.** Files are read as UTF-8 and kept as numbered lines. Notes are ordered by
meeting date (a `Date: yyyy-mm-dd` line, or a date in the file name), so "latest note wins"
has a clear meaning.

**Tagged lines** are the most reliable signal. A tag at the start of a line (optionally after
`- `) starts an item; indented lines under it continue the item, so a citation can cover a
range like `L26-27`.

| Tag | Becomes |
|---|---|
| `Client:` `Product:` `Scope:` | Project summary |
| `Go-live:` | Go-live date (the date is parsed from the line) |
| `Owner: <area> - @Name` | Roles and owners; also the owner of a matching readiness area |
| `Action:` / `AI:` / `TODO:` | Action items (`@Name` = owner, a date after "due"/"by" = due date) |
| `Decision:` | Decisions log |
| `Risk:` then `Mitigation:` | Risks; a mitigation belongs to the nearest risk above it |
| `Q:` then `A:` | Questions; answered by the next line or a later `A:` sharing at least half its key words |
| `Milestone:` | Timeline |
| `Cutover:` / `Hypercare:` | Cutover and hypercare sections |
| `Status:` | Readiness update (see below) |

**Heuristics for untagged lines:**

- a line containing "go-live" and a date is a go-live date;
- a readiness keyword plus a status word is a readiness update, for example
  "payer enrollment: Larkspur still pending" gives *Payer enrollment = Pending*. Status words
  are checked in a fixed order (not started, failed, blocked, pending, in progress, complete),
  so "super user sessions done, end user training in progress" counts as in progress;
- "decided"/"agreed" is a decision, "risk" is a risk, a line ending in `?` is a question,
  and "hypercare"/"post go-live support" is hypercare;
- dates such as `2026-05-18`, `5/18`, `5/18/2026` and `May 18` are understood, and a date
  without a year takes the meeting's year.

**Conflicts.** After extraction, facts are grouped: go-live dates, owners per area, and
milestones (matched by their words, ignoring dates). If a group holds more than one distinct
value, the latest is used in the main sections and all values, each with its citations, are
listed under *Conflicts between notes*.

**Citation guarantee.** The tests check that, for every item in the sample playbook, the
quoted text appears in the cited lines of the real file, and that parsed dates and names
appear there too.

## Offline mode (default) and optional LLM mode

**Offline mode** is the default and the core of the project. It is rule-based,
deterministic, needs no network or API key, and is what the tests and the example use.

**LLM mode** (`--llm`, off by default) sends the line-numbered notes to the Anthropic API
and asks for items in the same schema, each with a file and line range. It only runs if
`ANTHROPIC_API_KEY` is set (install with `pip install -e ".[llm]"`). The model defaults to
`claude-sonnet-5-5`; change it with `--model` or `PLAYBOOK_LLM_MODEL`.

Nothing the model returns is trusted as-is. A validator checks each item:

- the cited file and lines must exist;
- at least 60% of the item's key words must appear in the cited lines (a simple
  word-overlap check);
- any person or date the item names must appear in the cited lines.

Items that fail are left out of the playbook and listed in a *Validator report* section with
the reason. Items that pass are shown as the verbatim text of their cited lines, so the
playbook never contains model-written wording. The API key is read by the Anthropic SDK from
the environment and is never printed; API errors are reported by type only. The tests mock
the client, so they make no network calls.

## Limitations

- **Extraction depends on note conventions.** The heuristics work best with the tags above.
  Free-form prose with no tags or keywords will yield little, and an unusual phrasing can be
  misread (for example, a status word that refers to something else on the same line). The
  output is a draft for a person to review, not a final document.
- **It does not replace a project manager.** It organizes and cites what was written down. It
  cannot know what was never written down. The `No source in notes` markers exist to make
  those gaps visible.
- **The RACI table is partial.** Notes usually name who is responsible; accountable,
  consulted and informed parties are not inferred.
- **Question matching is simple.** A later answer is linked to a question by shared words, so
  a reworded answer can be missed (the question then stays open, which is the safe failure).
- **The LLM validator is a word-overlap check,** not proof of meaning. It catches made-up
  and wrongly cited items but can't judge subtle misreadings.
- **Synthetic data only.** Every client, person, payer, lab, clearinghouse and product in
  `samples/` is fictional. No real organizations or patient data are involved.
- **This is v1.** It has not been used on a real project.

## Project layout

```text
src/playbook_gen/
  notes.py      load notes, line numbers, meeting dates, input errors
  extract.py    rule-based extraction (tags + heuristics) into cited facts
  assemble.py   latest-wins logic, owner/date/milestone conflicts, open questions
  models.py     pydantic data model shared by every stage
  render.py     Jinja2 Markdown template, HTML via markdown-it-py
  llm.py        optional Anthropic extraction + citation validator
  cli.py        `playbook build` command
samples/        fictional meeting notes (Sableford Family Medicine -> Fieldnote PM)
docs/           generated example playbook (Markdown and HTML)
tests/          pytest suite (business rules, golden output, mocked LLM)
```

## Credits and licenses

This project is released under the [MIT License](LICENSE). It uses:

| Library | Used for | License |
|---|---|---|
| [pydantic](https://github.com/pydantic/pydantic) | data model and LLM response validation | MIT |
| [Jinja2](https://github.com/pallets/jinja) | Markdown template | BSD-3-Clause |
| [markdown-it-py](https://github.com/executablebooks/markdown-it-py) | Markdown to HTML | MIT |
| [anthropic](https://github.com/anthropics/anthropic-sdk-python) (optional) | LLM mode | MIT |
| [pytest](https://github.com/pytest-dev/pytest), [pytest-cov](https://github.com/pytest-dev/pytest-cov) (dev) | tests and coverage | MIT |
| [Ruff](https://github.com/astral-sh/ruff) (dev) | linting and formatting | MIT |

Note loading and chunking are plain Python. A framework such as LlamaIndex was considered
for splitting notes with line metadata, but notes here are short and splitting by line takes
a few lines of code, so the extra dependency would add nothing.
