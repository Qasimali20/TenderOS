"""Page- and section-aware chunking. Chunks never cross a page so every citation resolves to one page."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.document_processing.pdf_parser import ParsedPage

CHUNK_CHARS = 1100
CHUNK_OVERLAP = 150
DIVIDER_MAX_CHARS = 170

_FOOTER = re.compile(
    r"(e-Pak Acquisition and Disposal System \(EPADS\) generated document.*|^Page \d+ of \d+\s*$)", re.M
)
_HEADING = re.compile(
    r"^(request for bids|invitation to bids?|instructions to bidders|bids? data sheet.*|eligibility criteria|"
    r"evaluation criteria|qualification criteria|items/lots?|items/lot specification|price schedule|"
    r"schedule of requirements|technical specifications?|general conditions of contract|"
    r"special conditions of contract|section [ivx\d]+[.:].*|annex(ure)?\b.*|procurement forms|"
    r"additional forms and documents|contract forms?|integrity pact|bid securing declaration|"
    r"performance guarantee form|corrigendum.*|addendum.*|amendment.*)$",
    re.I,
)


@dataclass(slots=True)
class Chunk:
    page_number: int
    section: str | None
    text: str


def clean_page_text(text: str) -> str:
    return _FOOTER.sub("", text).strip()


def assign_sections(pages: list[ParsedPage]) -> dict[int, str | None]:
    """Carry the most recent heading forward. Divider pages (a title alone) and known procurement
    headings on a page's first line both start a section."""
    sections: dict[int, str | None] = {}
    current: str | None = None
    for page in pages:
        body = clean_page_text(page.text)
        first = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")
        if first and len(first) <= 70 and (len(body) <= DIVIDER_MAX_CHARS or _HEADING.match(first)):
            if re.search(r"[A-Za-z]{3}", first) and not first[0].isdigit() and not first.endswith((".", ",")):
                current = first
        sections[page.page_number] = current
    return sections


def chunk_pages(pages: list[ParsedPage], sections: dict[int, str | None]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page in pages:
        body = clean_page_text(page.text)
        if len(body) < 30:
            continue
        section = sections.get(page.page_number)
        start = 0
        while start < len(body):
            end = min(len(body), start + CHUNK_CHARS)
            if end < len(body):
                # prefer to break on a paragraph or sentence boundary
                cut = max(body.rfind("\n", start + 400, end), body.rfind(". ", start + 400, end))
                if cut > start:
                    end = cut + 1
            chunks.append(Chunk(page.page_number, section, body[start:end].strip()))
            if end >= len(body):
                break
            start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks
