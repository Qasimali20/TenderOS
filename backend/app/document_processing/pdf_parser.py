from __future__ import annotations

import logging
from dataclasses import dataclass

import pymupdf

log = logging.getLogger("tenderos.docs")

SCANNED_TEXT_THRESHOLD = 40  # fewer extractable characters than this on a page with images => treat as scanned
OCR_DPI = 170
MAX_OCR_PAGES = 120        # scanned pages sent to OCR per document; the rest are stored without text
MAX_PAGE_POINTS = 4000     # about 1.4 m: larger than any real page


@dataclass(slots=True)
class ParsedPage:
    page_number: int
    text: str
    method: str = "text"          # text | ocr | table
    needs_ocr_png: bytes | None = None


class DocumentTooLarge(ValueError):
    pass


def _renderable(page: pymupdf.Page) -> bool:
    """A page with an absurd media box would allocate gigabytes when rasterised; never render one."""
    return max(page.rect.width, page.rect.height) <= MAX_PAGE_POINTS


def parse_pdf(data: bytes, max_pages: int | None = None) -> list[ParsedPage]:
    """Text and page boundaries. Pages with no text layer are rendered for OCR by the caller."""
    pages: list[ParsedPage] = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if max_pages is not None and doc.page_count > max_pages:
            raise DocumentTooLarge(f"{doc.page_count} pages")
        scanned = 0
        for index, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            parsed = ParsedPage(page_number=index, text=text)
            if (len(text) < SCANNED_TEXT_THRESHOLD and scanned < MAX_OCR_PAGES and _renderable(page)
                    and (page.get_images(full=False) or page.get_drawings())):
                scanned += 1
                parsed.needs_ocr_png = page.get_pixmap(dpi=OCR_DPI).tobytes("png")
            pages.append(parsed)
    return pages


def render_page_png(data: bytes, page_number: int, *, highlight: str | None = None, dpi: int = 110) -> bytes:
    """Render one page, optionally highlighting where an excerpt appears (the citation jump in the UI)."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if not 1 <= page_number <= doc.page_count:
            raise IndexError("page out of range")
        page = doc[page_number - 1]
        if not _renderable(page):
            raise IndexError("page cannot be rendered")
        if highlight:
            for rect in _find_excerpt(page, highlight):
                annot = page.add_highlight_annot(rect)
                annot.set_colors(stroke=(1.0, 0.82, 0.2))
                annot.update()
        return page.get_pixmap(dpi=dpi).tobytes("png")


def _find_excerpt(page: pymupdf.Page, excerpt: str) -> list[pymupdf.Rect]:
    """Locate an excerpt that may wrap across lines: search progressively shorter word windows."""
    words = excerpt.split()
    if not words:
        return []
    whole = page.search_for(" ".join(words[:40]))
    if whole:
        return whole
    rects: list[pymupdf.Rect] = []
    for start in range(0, min(len(words), 60), 6):
        rects.extend(page.search_for(" ".join(words[start:start + 6])))
    return rects
