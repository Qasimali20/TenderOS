from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core import tenant_scope
from app.core.auth import Principal, current_principal, stream_principal
from app.db.session import get_db
from app.document_processing.pdf_parser import render_page_png
from app.schemas import out
from app.services import document_service

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("/{document_id}")
def get_document(document_id: str, principal: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> dict:
    return out.document(tenant_scope.get_document(db, principal, document_id))


@router.get("/{document_id}/pages")
def pages(document_id: str, principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    tenant_scope.get_document(db, principal, document_id)
    return [{"page_number": p.page_number, "section": p.section, "char_count": p.char_count,
             "extraction_method": p.extraction_method, "text": p.text}
            for p in document_service.pages_of(db, document_id)]


@router.get("/{document_id}/pages/{page_number}/image")
def page_image(document_id: str, page_number: int, highlight: str | None = Query(default=None, max_length=1200),
               principal: Principal = Depends(stream_principal), db: Session = Depends(get_db)) -> Response:
    """A rendered page, optionally with the cited excerpt highlighted. Authorised like the document itself."""
    doc = tenant_scope.get_document(db, principal, document_id)
    if doc.mime_type != "application/pdf":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Page preview is available for PDF documents")
    try:
        png = render_page_png(document_service.read_bytes(doc), page_number, highlight=highlight)
    except IndexError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Page not found") from exc
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.get("/{document_id}/download")
def download(document_id: str, principal: Principal = Depends(stream_principal), db: Session = Depends(get_db)) -> Response:
    doc = tenant_scope.get_document(db, principal, document_id)
    safe_name = "".join(c if c.isalnum() or c in "._- " else "_" for c in doc.original_filename)
    return Response(document_service.read_bytes(doc), media_type=doc.mime_type, headers={
        "Content-Disposition": f'attachment; filename="{safe_name}"', "X-Content-Type-Options": "nosniff"})
