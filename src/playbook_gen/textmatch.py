"""Small text helpers shared by the extractor, the question matcher and the LLM validator."""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z0-9]+")
_SPACE = re.compile(r"\s+")

_STOPWORD_TEXT = """
a an and are as at be been but by can could do does for from had has have he her him his
i if in into is it its me my no not of on or our she so that the their them then there
these they this to up us was we were what when where which who whom why will with would
you your yes ok re w
"""
STOPWORDS = frozenset(_STOPWORD_TEXT.split())


def normalize(text: str) -> str:
    """Collapse whitespace and lowercase, for substring checks."""
    return _SPACE.sub(" ", text).strip().lower()


def content_tokens(text: str) -> set[str]:
    """Lowercase alphanumeric tokens with common stopwords removed."""
    return {t for t in _WORD.findall(text.lower()) if t not in STOPWORDS}


def support_ratio(claim: str, source: str) -> float:
    """Share of the claim's content tokens that also appear in the source (0.0 - 1.0)."""
    claim_tokens = content_tokens(claim)
    if not claim_tokens:
        return 0.0
    return len(claim_tokens & content_tokens(source)) / len(claim_tokens)
