"""Tender Discovery: read public notices from the source portal, keep an unmodified local copy, and turn
them into normalized tender records.

Only publicly listed notice pages and their attached public documents are read, one request at a time with
a pause between requests. A notice that is already stored is never fetched again.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import FIXTURES_DIR, get_settings
from app.connectors.base import FetchedNotice, SourceConnector, TenderNotice
from app.connectors.ppra import DETAIL_URL, LISTING_URL, PPRAConnector
from app.connectors.ted import TEDConnector
from app.connectors.world_bank import WorldBankConnector
from app.db.base import utcnow
from app.db.enums import OrgType, Provenance, TenderStatus
from app.db.models import Organization, Tender
from app.db.session import session_scope
from app.services import document_service, tender_service

log = logging.getLogger("tenderos.discovery")
CACHE = FIXTURES_DIR / "tenders"
PUBLIC_SOURCE_ORG = "Public procurement notices"
PAUSE_SECONDS = 2.0
MIN_SYNC_INTERVAL_SECONDS = 15 * 60
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; TENDEROS public-notice reader)"}
_REF = re.compile(r"tender-details/([A-Z0-9]+)")

_state_lock = threading.Lock()
_state: dict[str, Any] = {"running": False, "started_at": None, "finished_at": None, "checked": 0, "added": 0,
                          "errors": [], "sources": {}}


def sync_state() -> dict[str, Any]:
    with _state_lock:
        return {**_state, "errors": list(_state["errors"]), "sources": {k: dict(v) for k, v in _state["sources"].items()}}


class PPRASource:
    """Pakistan's federal PPRA portal: the active-tenders listing, then each notice page and its PDFs."""

    key = "ppra"
    name = PPRAConnector.name

    def __init__(self, keywords: list[str] | None = None) -> None:
        self.keywords = keywords or []

    def fetch_new(self, client: httpx.Client, known: set[str], limit: int):
        for ref in cached_refs():  # notices already on disk (for example after a database rebuild)
            if ref not in known:
                known.add(ref)
                yield from_cache(ref)
        refs: list[str] = []
        for keyword in self.keywords or [None]:
            refs += listing_refs(client, keyword)
            time.sleep(PAUSE_SECONDS)
        for ref in [r for r in dict.fromkeys(refs) if r not in known][:limit]:
            fetch_to_cache(client, ref)
            yield from_cache(ref)


def enabled_sources() -> list[SourceConnector]:
    settings = get_settings()
    available: dict[str, SourceConnector] = {
        "ppra": PPRASource(settings.ppra_keyword_list),
        "worldbank": WorldBankConnector(settings._csv(settings.worldbank_countries)),
        "ted": TEDConnector(settings._csv(settings.ted_countries)),
    }
    return [available[key] for key in settings.source_keys if key in available]


def public_source_org(db: Session) -> Organization:
    """The system organisation that holds notices ingested from public portals. Nobody signs in to it."""
    org = db.scalars(select(Organization).where(Organization.name == PUBLIC_SOURCE_ORG)).first()
    if org is None:
        org = Organization(name=PUBLIC_SOURCE_ORG, organization_type=OrgType.PLATFORM.value)
        db.add(org)
        db.flush()
    return org


def cached_refs() -> list[str]:
    return sorted(p.name for p in CACHE.iterdir() if (p / "notice.html").exists()) if CACHE.exists() else []


def load_cached_notice(ref: str) -> tuple[TenderNotice, Path]:
    folder = CACHE / ref
    meta = json.loads((folder / "meta.json").read_text())
    notice = PPRAConnector().parse_notice(
        (folder / "notice.html").read_text(errors="ignore"), source_url=meta["source_url"],
        retrieved_at=datetime.fromisoformat(meta["retrieved_at"]))
    return notice, folder


def listing_refs(client: httpx.Client, keyword: str | None = None) -> list[str]:
    """Portal references on the first page of the active-tenders listing, newest first."""
    response = client.get(LISTING_URL, params={"keyword": keyword} if keyword else None)
    response.raise_for_status()
    return list(dict.fromkeys(_REF.findall(response.text)))


def fetch_to_cache(client: httpx.Client, ref: str) -> Path:
    """Store the notice page and its attached PDFs, unmodified, with source URL, time and checksums."""
    folder = CACHE / ref
    folder.mkdir(parents=True, exist_ok=True)
    notice_path, meta_path = folder / "notice.html", folder / "meta.json"
    url = DETAIL_URL.format(ref=ref)
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    if not notice_path.exists():
        response = client.get(url)
        response.raise_for_status()
        notice_path.write_bytes(response.content)
        meta = {"source_url": url, "retrieved_at": datetime.now(UTC).isoformat(), "files": {}}
        time.sleep(PAUSE_SECONDS)
    meta.setdefault("source_url", url)
    meta.setdefault("retrieved_at", datetime.fromtimestamp(notice_path.stat().st_mtime, UTC).isoformat())
    meta.setdefault("files", {})
    notice = PPRAConnector().parse_notice(notice_path.read_text(errors="ignore"), source_url=url,
                                          retrieved_at=datetime.fromisoformat(meta["retrieved_at"]))
    limit = get_settings().max_upload_mb * 1024 * 1024
    for doc in notice.documents:
        target = folder / doc.filename
        if not target.exists():
            response = client.get(doc.url)
            response.raise_for_status()
            time.sleep(PAUSE_SECONDS)
            if not response.content.startswith(b"%PDF-") or len(response.content) > limit:
                continue
            target.write_bytes(response.content)
        meta["files"][doc.filename] = {"kind": doc.kind, "url": doc.url,
                                       "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
    meta_path.write_text(json.dumps(meta, indent=2))
    return folder


def from_cache(ref: str) -> FetchedNotice:
    notice, folder = load_cached_notice(ref)
    files = [(doc, (folder / doc.filename).read_bytes()) for doc in notice.documents if (folder / doc.filename).exists()]
    return FetchedNotice(notice, files)


def ingest_notice(db: Session, *, authority_id: str, fetched: FetchedNotice,
                  uploaded_by: str | None = None) -> tuple[Tender, list[str]]:
    """Idempotent on the source reference. The notice is listed as an open opportunity exactly as published
    by its source; its first version is immutable from the start."""
    notice = fetched.notice
    tender = tender_service.create_tender(db, authority_id=authority_id, fields={
        "reference_number": notice.reference_number, "title": notice.title, "buyer_name": notice.buyer_name,
        "category": notice.category, "location": notice.location, "procedure": notice.procedure,
        "description": notice.description, "published_date": notice.published_date, "deadline": notice.deadline,
        "estimated_value": notice.estimated_value, "bid_security": notice.bid_security,
        "provenance": Provenance.REAL_PUBLIC.value, "source_name": notice.source_name,
        "source_url": notice.source_url, "source_ref": notice.source_ref, "retrieved_at": notice.retrieved_at,
        "extraction_warnings": list(notice.warnings),
    })
    warnings = list(notice.warnings)
    current = tender_service.version(db, tender)
    if current.status == "draft":
        stored_names = set()
        for doc, data in fetched.files:
            stored = document_service.store_document(
                db, organization_id=authority_id, uploaded_by=uploaded_by, filename=doc.filename, data=data,
                classification=doc.kind, provenance=Provenance.REAL_PUBLIC.value, source_url=doc.url,
                retrieved_at=notice.retrieved_at)
            warnings += stored.warnings
            stored_names.add(doc.filename)
            tender_service.attach_document(db, tender, stored.document)
        warnings += [f"{d.filename} could not be retrieved from the source." for d in notice.documents
                     if d.filename not in stored_names]
        tender.status = TenderStatus.PUBLISHED.value
        current.status, current.approved_at, current.effective_at = "approved", utcnow(), utcnow()
        current.change_summary = f"Public notice as published on {notice.source_name}"
    tender.extraction_warnings = warnings
    db.flush()
    return tender, warnings


def _ingest(fetched: FetchedNotice) -> bool:
    """Ingest one notice in its own transaction. Returns True when a new tender was created."""
    with session_scope() as db:
        if db.scalar(select(Tender.id).where(Tender.source_ref == fetched.notice.source_ref)):
            return False
        ingest_notice(db, authority_id=public_source_org(db).id, fetched=fetched)
        return True


def sync(*, keywords: list[str] | None = None, limit: int | None = None, force: bool = False,
         only: list[str] | None = None) -> dict[str, Any]:
    """Poll every enabled source and ingest notices that are not stored yet. One run at a time; runs are at
    least MIN_SYNC_INTERVAL_SECONDS apart unless forced (scheduler and command line)."""
    settings = get_settings()
    limit = limit or settings.ppra_sync_limit
    with _state_lock:
        if _state["running"]:
            return {**_state, "skipped": "A sync is already running"}
        last = _state["finished_at"]
        if not force and last and (utcnow() - last).total_seconds() < MIN_SYNC_INTERVAL_SECONDS:
            return {**_state, "skipped": "The sources were checked a few minutes ago"}
        _state.update(running=True, started_at=utcnow(), checked=0, added=0, errors=[])
    try:
        with session_scope() as db:
            known = set(db.scalars(select(Tender.source_ref).where(Tender.source_ref.is_not(None))))
        with httpx.Client(headers=_HEADERS, timeout=120, follow_redirects=True) as client:
            for source in enabled_sources():
                if only and source.key not in only:
                    continue
                if keywords is not None and isinstance(source, PPRASource):
                    source.keywords = keywords
                added, problem = 0, None
                try:
                    for fetched in source.fetch_new(client, known, limit):
                        _bump("checked")
                        known.add(fetched.notice.source_ref)
                        try:
                            if _ingest(fetched):
                                added += 1
                                _bump("added")
                        except Exception as exc:  # one bad notice must not stop the run
                            log.warning("notice %s could not be ingested: %s", fetched.notice.source_ref, exc)
                            _error(f"{fetched.notice.source_ref}: {type(exc).__name__}")
                except Exception as exc:  # one unreachable source must not stop the others
                    log.warning("source %s could not be read: %s", source.key, exc)
                    problem = f"{type(exc).__name__}"
                    _error(f"{source.name} could not be read ({problem})")
                with _state_lock:
                    _state["sources"][source.key] = {"name": source.name, "added": added, "error": problem,
                                                    "checked_at": utcnow().isoformat()}
    finally:
        with _state_lock:
            _state.update(running=False, finished_at=utcnow())
    log.info("public notice sync finished: %s added, %s checked, %s errors",
             _state["added"], _state["checked"], len(_state["errors"]))
    return sync_state()


def _bump(key: str) -> None:
    with _state_lock:
        _state[key] += 1


def _error(message: str) -> None:
    with _state_lock:
        _state["errors"] = [*_state["errors"], message][-20:]


def run_scheduler(stop: threading.Event) -> None:
    """Background loop started by the application when PPRA_SYNC_INTERVAL_MINUTES is set."""
    interval = get_settings().ppra_sync_interval_minutes * 60
    while not stop.wait(5):
        try:
            sync(force=True)
        except Exception:
            log.exception("scheduled public notice sync failed")
        if stop.wait(interval):
            return
