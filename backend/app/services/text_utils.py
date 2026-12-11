"""Deterministic text helpers shared by citation validation, diffing and rule mining."""
from __future__ import annotations

import difflib
import re
from datetime import datetime
from zoneinfo import ZoneInfo

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^a-z0-9 ]+")
PKT = ZoneInfo("Asia/Karachi")


def normalize(text: str) -> str:
    return _WS.sub(" ", text.replace(" ", " ")).strip().lower()


def loose(text: str) -> str:
    """Whitespace- and punctuation-insensitive form used to compare an excerpt with page text."""
    return _WS.sub(" ", _PUNCT.sub(" ", normalize(text))).strip()


def excerpt_on_page(excerpt: str, page_text: str) -> tuple[bool, float]:
    """Is the excerpt really on the page? Exact (after normalisation) or near-exact via best matching block."""
    needle, haystack = loose(excerpt), loose(page_text)
    if not needle:
        return False, 0.0
    if needle in haystack:
        return True, 1.0
    matcher = difflib.SequenceMatcher(None, needle, haystack, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    ratio = matched / len(needle)
    return ratio >= 0.9, round(ratio, 3)


def similarity(a: str, b: str) -> float:
    return round(difflib.SequenceMatcher(None, loose(a), loose(b), autojunk=False).ratio(), 3)


def word_diff(old: str, new: str) -> list[dict[str, str]]:
    """Word-level diff for side-by-side display: [{op: equal|delete|insert, text}]."""
    a, b = old.split(), new.split()
    out: list[dict[str, str]] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append({"op": "equal", "text": " ".join(a[i1:i2])})
        else:
            if i2 > i1:
                out.append({"op": "delete", "text": " ".join(a[i1:i2])})
            if j2 > j1:
                out.append({"op": "insert", "text": " ".join(b[j1:j2])})
    return out


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10}
_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}
_DATE = re.compile(
    r"(?P<month>january|february|march|april|may|june|july|august|september|october|november|december)\s+"
    r"(?P<day>\d{1,2}),?\s+(?P<year>\d{4})(?:\s*(?:at)?\s*(?P<h>\d{1,2}):(?P<m>\d{2})\s*(?P<ap>am|pm))?", re.I)


def parse_dates(text: str) -> list[datetime]:
    """All 'Month D, YYYY [HH:MM AM]' dates in a passage, as timezone-aware Pakistan time."""
    found: list[datetime] = []
    for m in _DATE.finditer(text):
        hour, minute = int(m["h"] or 0), int(m["m"] or 0)
        if m["ap"]:
            hour = hour % 12 + (12 if m["ap"].lower() == "pm" else 0)
        try:
            found.append(datetime(int(m["year"]), _MONTHS[m["month"].lower()], int(m["day"]), hour, minute,
                                  tzinfo=PKT))
        except ValueError:
            continue
    return found


def small_number(token: str) -> int | None:
    token = token.strip().lower()
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token)
