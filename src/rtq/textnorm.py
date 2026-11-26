"""Text normalisation shared by the parser and the validators.

Two forms are used:
- ``clean``: what we store as clause text. Whitespace collapsed, NBSP removed, otherwise verbatim.
- ``for_match``: a lossy key used only to compare a quote against clause text. It folds case,
  curly quotes, dashes and whitespace, so a quote that differs only in typography still matches.
"""
from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:)\]])")
_SPACE_AFTER_OPEN = re.compile(r"([(\[])\s+")

_TRANSLATE = str.maketrans({
    "“": '"', "”": '"', "„": '"', "″": '"',
    "‘": "'", "’": "'", "‚": "'", "′": "'", "`": "'",
    "–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-",
    " ": " ", " ": " ", "​": "", "…": "...",
})


def clean(text: str) -> str:
    text = text.replace(" ", " ").replace("​", "")
    text = _WS.sub(" ", text).strip()
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN.sub(r"\1", text)
    return text


def for_match(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE)
    text = text.casefold()
    text = _WS.sub(" ", text).strip()
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN.sub(r"\1", text)
    # Trailing punctuation on a quote should not decide a match.
    return text.strip(" .;:,")


def word_count(text: str) -> int:
    return len([w for w in _WS.split(text.strip()) if w])
