"""Render a ``Playbook`` to Markdown (Jinja2) and optionally to HTML (markdown-it-py)."""

from __future__ import annotations

from html import escape

from jinja2 import Environment, PackageLoader, StrictUndefined
from markdown_it import MarkdownIt

from .models import NO_SOURCE, Playbook

_HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 72rem; margin: 2rem auto; padding: 0 1rem;
       line-height: 1.45; color: #1f2328; }}
table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; font-size: 0.92rem; }}
th, td {{ border: 1px solid #d0d7de; padding: 0.35rem 0.5rem; text-align: left;
          vertical-align: top; }}
th {{ background: #f6f8fa; }}
blockquote {{ color: #57606a; border-left: 4px solid #d0d7de; margin: 0; padding-left: 1rem; }}
code {{ background: #f6f8fa; padding: 0 0.2rem; }}
</style>
</head>
<body>
{body}</body>
</html>
"""


def _cell(text: str) -> str:
    """Make text safe inside a Markdown table cell."""
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _environment() -> Environment:
    env = Environment(
        loader=PackageLoader("playbook_gen", "templates"),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        autoescape=False,  # Markdown output; HTML is escaped separately by markdown-it
    )
    env.filters["cell"] = _cell
    env.globals["NO_SOURCE"] = NO_SOURCE
    return env


def render_markdown(playbook: Playbook) -> str:
    text = _environment().get_template("playbook.md.j2").render(pb=playbook)
    # Collapse runs of blank lines left by template control blocks.
    lines: list[str] = []
    for line in text.splitlines():
        if line.strip() or (lines and lines[-1].strip()):
            lines.append(line.rstrip())
    return "\n".join(lines).strip() + "\n"


def render_html(markdown_text: str, title: str = "Go-live playbook") -> str:
    # "html": False makes markdown-it escape any raw HTML that appears in the notes.
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    return _HTML_PAGE.format(title=escape(title), body=md.render(markdown_text))
