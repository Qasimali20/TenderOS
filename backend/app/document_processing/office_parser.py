from __future__ import annotations

import io

from docx import Document as DocxDocument
from openpyxl import load_workbook

from app.document_processing.pdf_parser import ParsedPage

DOCX_PAGE_CHARS = 2800  # DOCX has no fixed pages; group paragraphs into stable logical pages


def parse_docx(data: bytes) -> list[ParsedPage]:
    doc = DocxDocument(io.BytesIO(data))
    blocks: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))
    pages: list[ParsedPage] = []
    buffer: list[str] = []
    size = 0
    for block in blocks:
        if size + len(block) > DOCX_PAGE_CHARS and buffer:
            pages.append(ParsedPage(len(pages) + 1, "\n".join(buffer)))
            buffer, size = [], 0
        buffer.append(block)
        size += len(block)
    if buffer or not pages:
        pages.append(ParsedPage(len(pages) + 1, "\n".join(buffer)))
    return pages


def parse_xlsx(data: bytes) -> list[ParsedPage]:
    """One logical page per sheet, cached values (not formulas) rendered as pipe-separated rows."""
    workbook = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    pages: list[ParsedPage] = []
    for sheet in workbook.worksheets:
        lines = [f"Sheet: {sheet.title}"]
        for row in sheet.iter_rows(values_only=True):
            if any(v is not None and str(v).strip() for v in row):
                lines.append(" | ".join("" if v is None else str(v) for v in row))
        pages.append(ParsedPage(len(pages) + 1, "\n".join(lines), method="table"))
    workbook.close()
    return pages
