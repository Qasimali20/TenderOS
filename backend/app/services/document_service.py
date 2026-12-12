"""Private document storage and the ingestion pipeline (validate -> checksum -> store -> extract -> index)."""
from __future__ import annotations

import hashlib
import io
import logging
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, DocumentChunk, DocumentPage
from app.document_processing import chunking
from app.document_processing.ocr_client import ocr_scanned_pages
from app.document_processing.office_parser import parse_docx, parse_xlsx
from app.document_processing.pdf_parser import DocumentTooLarge, ParsedPage, parse_pdf
from app.llm.client import ModelUnavailable, get_llm

log = logging.getLogger("tenderos.docs")

# extension -> (mime, magic-byte prefix). Type is decided by content, not by the client-supplied header.
ALLOWED: dict[str, tuple[str, bytes]] = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK\x03\x04"),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK\x03\x04"),
}


@dataclass(slots=True)
class StoredDocument:
    document: Document
    duplicate: bool
    warnings: list[str]


def _storage_root() -> Path:
    root = get_settings().document_storage_path
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_path(storage_key: str) -> Path:
    """Resolve a storage key and refuse anything that escapes the storage root."""
    root = _storage_root().resolve()
    path = (root / storage_key).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid storage key")
    return path


def read_bytes(document: Document) -> bytes:
    return _safe_path(document.storage_key).read_bytes()


def validate_upload(filename: str, data: bytes) -> tuple[str, str]:
    settings = get_settings()
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Supported file types: PDF, DOCX, XLSX")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            f"File exceeds the {settings.max_upload_mb} MB limit")
    mime, magic = ALLOWED[ext]
    if not data.startswith(magic):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            "File content does not match its extension")
    return ext, mime


MAX_PAGES = 800                           # largest real bidding document seen so far is under 600 pages
MAX_UNPACKED_BYTES = 150 * 1024 * 1024    # DOCX and XLSX are zip archives: refuse a decompression bomb
MAX_ARCHIVE_MEMBERS = 5000


def _check_archive(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "The file is not a valid Office document") from exc
    if len(members) > MAX_ARCHIVE_MEMBERS or sum(m.file_size for m in members) > MAX_UNPACKED_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The document is too large to process")


def _parse(ext: str, data: bytes) -> list[ParsedPage]:
    if ext == ".pdf":
        try:
            pages = parse_pdf(data, max_pages=MAX_PAGES)
        except DocumentTooLarge as exc:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                f"The document has more than {MAX_PAGES} pages and cannot be processed") from exc
    else:
        _check_archive(data)
        pages = parse_docx(data) if ext == ".docx" else parse_xlsx(data)
    if len(pages) > MAX_PAGES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            f"The document has more than {MAX_PAGES} pages and cannot be processed")
    return pages


def store_document(
    db: Session,
    *,
    organization_id: str,
    uploaded_by: str | None,
    filename: str,
    data: bytes,
    classification: str,
    provenance: str = "user_upload",
    source_url: str | None = None,
    retrieved_at: datetime | None = None,
    embed: bool = True,
) -> StoredDocument:
    """Idempotent on (organisation, checksum, classification): a repeated upload returns the existing row."""
    ext, mime = validate_upload(filename, data)
    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalars(select(Document).where(
        Document.organization_id == organization_id, Document.sha256 == sha,
        Document.classification == classification)).first()
    if existing:
        return StoredDocument(existing, duplicate=True, warnings=["Identical file already uploaded; reused."])

    # The key is derived only from server-side values, so a hostile filename cannot influence the path.
    storage_key = f"{organization_id}/{sha[:2]}/{sha}{ext}"
    path = _safe_path(storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

    document = Document(
        organization_id=organization_id, uploaded_by=uploaded_by, original_filename=Path(filename).name[:300],
        mime_type=mime, size_bytes=len(data), sha256=sha, storage_key=storage_key,
        classification=classification, provenance=provenance, source_url=source_url, retrieved_at=retrieved_at,
        processing_status="processing",
    )
    db.add(document)
    db.flush()

    warnings: list[str] = []
    try:
        pages = _parse(ext, data)
        warnings += ocr_scanned_pages(pages)
        sections = chunking.assign_sections(pages)
        db.add_all(DocumentPage(
            document_id=document.id, page_number=p.page_number, section=sections.get(p.page_number),
            text=p.text, extraction_method=p.method, char_count=len(p.text),
        ) for p in pages)
        chunks = chunking.chunk_pages(pages, sections)
        vectors: list[list[float] | None] = [None] * len(chunks)
        if embed and chunks:
            try:
                embedded, _ = get_llm().embed([c.text for c in chunks])
                vectors = list(embedded)
            except ModelUnavailable as exc:
                warnings.append(f"Semantic index skipped ({exc}); keyword retrieval still works.")
        db.add_all(DocumentChunk(
            document_id=document.id, organization_id=organization_id, page_number=c.page_number,
            section=c.section, text=c.text, embedding=v,
        ) for c, v in zip(chunks, vectors, strict=True))
        document.page_count = len(pages)
        document.processing_status = "processed"
    except HTTPException:  # refused on purpose (too large): nothing is kept
        path.unlink(missing_ok=True)
        raise
    except Exception as exc:  # corrupt or unreadable file: keep the original, report the failure
        log.exception("document processing failed for %s", document.id)
        document.processing_status = "failed"
        warnings.append(f"Text extraction failed: {type(exc).__name__}")
    document.processing_note = " ".join(warnings) or None
    db.flush()
    return StoredDocument(document, duplicate=False, warnings=warnings)


def pages_of(db: Session, document_id: str) -> list[DocumentPage]:
    return list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == document_id)
                           .order_by(DocumentPage.page_number)))
