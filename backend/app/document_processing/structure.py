"""Deterministic recognisers for structured blocks in standard bidding documents."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.document_processing.chunking import clean_page_text

# EPADS standard bidding documents list each item as:  Item: <name> / UNSPSC: <class> / Specifications / Requirements: <text>
_ITEM = re.compile(
    r"^Item:[ \t]*(?P<item>[^\n]+)\n(?:UNSPSC:[ \t]*(?P<unspsc>[^\n]*)\n)?Specifications\s*/\s*Requirements:[ \t]*\n?"
    r"(?P<spec>.*?)(?=^Item:[ \t]|\Z)", re.S | re.M)


@dataclass(slots=True)
class ItemSpecification:
    item: str
    unspsc: str
    specification: str
    page_number: int
    excerpt: str  # the part of the specification that sits on `page_number` (so the citation is verifiable)


_REGISTRATIONS = re.compile(r"Required Registrations?\s*\n(?P<body>.*?)(?=\n(?:Eligibility Criteria|Document)\b|\Z)", re.S)


def parse_required_registrations(text: str) -> list[str]:
    """Lines listed under a 'Required Registration' heading (EPADS eligibility page)."""
    match = _REGISTRATIONS.search(clean_page_text(text))
    if not match:
        return []
    return [ln.strip() for ln in match["body"].splitlines() if 3 <= len(ln.strip()) <= 80]


def parse_item_specifications(pages: list[tuple[int, str]]) -> list[ItemSpecification]:
    """`pages` is [(page_number, text)] in reading order. Blocks may run across a page break, so the pages
    are joined and each block is cited to the page on which it starts."""
    offsets: list[tuple[int, int]] = []
    parts: list[str] = []
    cursor = 0
    for number, text in pages:
        body = clean_page_text(text)
        offsets.append((cursor, number))
        parts.append(body)
        cursor += len(body) + 1
    joined = "\n".join(parts)
    found: list[ItemSpecification] = []
    bounds = [(off, offsets[i + 1][0] if i + 1 < len(offsets) else len(joined), n)
              for i, (off, n) in enumerate(offsets)]
    for match in _ITEM.finditer(joined):
        spec = re.sub(r"[ \t]*\n[ \t]*", " ", match["spec"]).strip()
        if len(spec) < 20:
            continue
        # Cite the page that holds the start of the specification text; the excerpt stays on that page.
        start, end = match.start("spec"), match.end("spec")
        lo, hi, page = next(b for b in bounds if b[0] <= start < b[1])
        on_page = re.sub(r"\s+", " ", joined[start:min(end, hi)]).strip()
        if len(on_page) < 25 and end > hi:  # only a sliver before the page break: cite the next page instead
            lo, hi, page = next(b for b in bounds if b[0] >= hi)
            on_page = re.sub(r"\s+", " ", joined[lo:min(end, hi)]).strip()
        found.append(ItemSpecification(match["item"].strip(), (match["unspsc"] or "").strip(), spec, page,
                                       " ".join(on_page.split()[:60])))
    return found
