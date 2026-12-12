"""Guards that matter once the API is reachable from the internet."""
from __future__ import annotations

import io
import logging
import zipfile

import pymupdf
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app import main
from app.core import rate_limit
from app.core.auth import principal_for_user
from app.db.models import Organization, WorkflowRun
from app.services import document_service


def _proxied_app(monkeypatch, secret: str = "s3cret-value") -> TestClient:
    monkeypatch.setattr(main.settings, "proxy_shared_secret", secret)
    app = FastAPI()
    app.add_middleware(main.ProxyOnly)

    @app.get("/api/whoami")
    def whoami(request: Request) -> dict:
        return {"client": request.client.host}

    return TestClient(app)


def test_requests_that_bypass_the_proxy_are_refused(monkeypatch):
    client = _proxied_app(monkeypatch)
    assert client.get("/api/whoami").status_code == 403
    assert client.get("/api/whoami", headers={"X-Proxy-Secret": "guess"}).status_code == 403
    assert client.get("/api/whoami", headers={"X-Proxy-Secret": "s3cret-value"}).status_code == 200


def test_visitor_address_is_taken_from_the_proxy_only(monkeypatch):
    client = _proxied_app(monkeypatch)
    ok = {"X-Proxy-Secret": "s3cret-value"}
    assert client.get("/api/whoami", headers=ok | {"X-Client-IP": "203.0.113.9"}).json() == {"client": "203.0.113.9"}
    # Without the secret the header is never read: the request does not get that far.
    assert client.get("/api/whoami", headers={"X-Client-IP": "203.0.113.9"}).status_code == 403


def test_session_tokens_are_redacted_from_access_logs():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("1.2.3.4", "GET", "/api/workflows/W/stream?access_token=eyJhbGciOi.abc.def&after=3", "1.1", 200), None)
    assert main._RedactTokens().filter(record)
    assert "eyJhbGciOi" not in record.getMessage() and "access_token=[redacted]&after=3" in record.getMessage()


def test_decompression_bomb_is_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * (document_service.MAX_UNPACKED_BYTES + 1))
    assert len(buffer.getvalue()) < 1024 * 1024  # tiny on the wire, huge unpacked
    with pytest.raises(HTTPException) as refused:
        document_service._parse(".docx", buffer.getvalue())
    assert refused.value.status_code == 413
    with pytest.raises(HTTPException) as invalid:
        document_service._parse(".xlsx", b"PK\x03\x04 not really a zip")
    assert invalid.value.status_code == 415


def test_pdf_with_too_many_pages_is_refused_and_not_kept(world, monkeypatch):
    monkeypatch.setattr(document_service, "MAX_PAGES", 3)
    doc = pymupdf.open()
    for _ in range(4):
        doc.new_page()
    data = doc.tobytes()
    before = set(document_service._storage_root().rglob("*.pdf"))
    with pytest.raises(HTTPException) as refused:
        document_service.store_document(world.db, organization_id=world.supplier_a.id, uploaded_by=None,
                                        filename="big.pdf", data=data, classification="supplier_evidence", embed=False)
    assert refused.value.status_code == 413
    world.db.rollback()
    assert set(document_service._storage_root().rglob("*.pdf")) == before  # the refused file was not kept


def test_unverified_organisation_has_a_daily_workflow_allowance(world, monkeypatch):
    monkeypatch.setattr(rate_limit.get_settings(), "unverified_daily_workflows", 2)
    org = world.db.get(Organization, world.supplier_a.id)
    org.verification_status = "unverified"
    world.db.commit()
    principal = principal_for_user(world.admin_a, org)
    assert principal.organization_verified is False
    rate_limit.expensive(principal, world.db)
    for _ in range(2):
        world.db.add(WorkflowRun(workflow_type="supplier_assessment", object_type="tender", object_id="T",
                                 organization_id=org.id))
    world.db.commit()
    with pytest.raises(HTTPException) as limited:
        rate_limit.expensive(principal, world.db)
    assert limited.value.status_code == 429
    org.verification_status = "verified"
    world.db.commit()
    rate_limit.expensive(principal_for_user(world.admin_a, org), world.db)  # verified organisations are not capped
