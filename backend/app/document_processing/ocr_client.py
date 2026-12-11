from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from app.document_processing.pdf_parser import ParsedPage
from app.llm.client import ModelUnavailable, get_llm

log = logging.getLogger("tenderos.docs")


def ocr_scanned_pages(pages: list[ParsedPage]) -> list[str]:
    """OCR every page flagged as scanned, in place. Returns human-readable warnings (never raises):
    a page that cannot be read is kept empty and reported, not silently dropped."""
    targets = [p for p in pages if p.needs_ocr_png]
    if not targets:
        return []
    llm = get_llm()
    warnings: list[str] = []

    def run(page: ParsedPage) -> None:
        try:
            text, meta = llm.ocr_page(page.needs_ocr_png or b"")
            page.text = text.strip()
            page.method = "ocr" if meta.mode == "live" else "ocr_fixture"
        except ModelUnavailable as exc:
            warnings.append(f"Page {page.page_number}: scanned page could not be read (OCR unavailable: {exc})")
        finally:
            page.needs_ocr_png = None

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, targets))
    return warnings
