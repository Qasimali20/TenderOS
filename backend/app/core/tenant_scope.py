"""Object-level authorization. Every loader here answers one question: may THIS principal see THIS row?

Rules enforced (spec section 2.4):
  * a supplier only ever reads its own profile, evidence, bids, mappings and findings;
  * a supplier sees a tender only once it is published, and never its private evaluation data;
  * authority users see a bid's contents only after the bid-opening transition, and only for their own tenders;
  * cross-tenant probes get 404 (no existence leak), sealed-bid probes get 403, and both are audited.
"""
from __future__ import annotations

import re

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from app.core import audit
from app.core.auth import Principal
from app.db.enums import BidStatus, TenderStatus
from app.db.models import Bid, BidDocument, Document, Organization, Tender, WorkflowRun

PUBLIC_TENDER_STATES = (
    TenderStatus.PUBLISHED, TenderStatus.BIDS_OPENED, TenderStatus.EVALUATED, TenderStatus.CLOSED
)
OPENED_BID_STATES = (BidStatus.OPENED, BidStatus.EVALUATED)
PUBLIC_DOC_CLASSES = ("tender_document", "tender_notice", "amendment")


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


_DEMO_COPY = re.compile(r"\(sample · ([A-Z0-9]{5})\)$")
SAMPLE_TEMPLATE_NAME, DEMO_COPY_NAME = "%(sample)", "%(sample · %)"


def demo_workspace(organization_name: str | None) -> str | None:
    """The code of the private demo copy an organisation belongs to, if it is one."""
    match = _DEMO_COPY.search(organization_name or "")
    return match.group(1) if match else None


def published_tenders(organization_name: str | None = None) -> ColumnElement[bool]:
    """Published tenders as one organisation may see them (None: the public, with no account).

    Every visitor's demo workspace holds its own copy of the sample tender. Those copies are private: a copy's
    tender is visible only inside that workspace, never to the public, to registered organisations or to another
    visitor. A demo workspace in turn sees its own copy and not the sample template it was made from."""
    copies = select(Organization.id).where(Organization.name.like(DEMO_COPY_NAME))
    public = or_(Tender.authority_id.is_(None), Tender.authority_id.not_in(copies))
    code = demo_workspace(organization_name)
    if code:
        own = select(Organization.id).where(Organization.name.like(f"%(sample · {code})"))
        template = select(Organization.id).where(Organization.name.like(SAMPLE_TEMPLATE_NAME))
        public = or_(Tender.authority_id.in_(own), and_(public, or_(Tender.authority_id.is_(None), Tender.authority_id.not_in(template))))
    return and_(Tender.status.in_(PUBLIC_TENDER_STATES), public)


def tender_query(principal: Principal) -> Select[tuple[Tender]]:
    stmt = select(Tender)
    if principal.is_platform_admin:
        return stmt
    if principal.is_authority:
        return stmt.where(Tender.authority_id == principal.organization_id)
    return stmt.where(published_tenders(principal.organization_name))


def get_tender(db: Session, principal: Principal, tender_id: str, *, manage: bool = False) -> Tender:
    tender = db.scalars(tender_query(principal).where(Tender.id == tender_id)).first()
    if tender is None:
        raise _not_found("Tender")
    if manage and tender.authority_id != principal.organization_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the procuring authority can modify this tender")
    return tender


def get_bid(db: Session, principal: Principal, bid_id: str) -> Bid:
    bid = db.get(Bid, bid_id)
    if bid is None:
        raise _not_found("Bid")
    if principal.is_supplier:
        if bid.supplier_id != principal.organization_id:
            audit.record_denied(principal, "CROSS_TENANT_BID_ACCESS_DENIED", "bid", bid_id,
                                "supplier attempted to read another supplier's bid",
                                visible_to=[bid.supplier_id])
            raise _not_found("Bid")
        return bid
    tender = db.get(Tender, bid.tender_id)
    if principal.is_authority and tender and tender.authority_id == principal.organization_id:
        if bid.status not in OPENED_BID_STATES:
            audit.record_denied(principal, "SEALED_BID_ACCESS_DENIED", "bid", bid_id,
                                "bid contents requested before the bid-opening stage",
                                visible_to=[bid.supplier_id])
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This bid is sealed until bids are opened")
        return bid
    raise _not_found("Bid")


def own_bid(db: Session, principal: Principal, bid_id: str) -> Bid:
    """Supplier-side loader: only the owning supplier, whatever the bid state."""
    bid = db.get(Bid, bid_id)
    if bid is None or bid.supplier_id != principal.organization_id:
        if bid is not None:
            audit.record_denied(principal, "CROSS_TENANT_BID_ACCESS_DENIED", "bid", bid_id,
                                "attempt to act on another organisation's bid", visible_to=[bid.supplier_id])
        raise _not_found("Bid")
    return bid


def get_document(db: Session, principal: Principal, document_id: str) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise _not_found("Document")
    if principal.is_platform_admin or doc.organization_id == principal.organization_id:
        return doc
    if doc.classification in PUBLIC_DOC_CLASSES:
        from app.db.models import Amendment, TenderVersion  # local import: avoid cycle at module load

        published = db.scalars(
            select(Tender.id)
            .join(TenderVersion, TenderVersion.tender_id == Tender.id)
            .where(Tender.status.in_(PUBLIC_TENDER_STATES),
                   TenderVersion.status.in_(("approved", "superseded")),
                   TenderVersion.source_document_ids.contains([doc.id]))
        ).first()
        if published:
            return doc
        approved_amendment = db.scalars(
            select(Amendment.id).join(Tender, Tender.id == Amendment.tender_id)
            .where(Amendment.source_document_id == doc.id, Amendment.status == "approved",
                   Tender.status.in_(PUBLIC_TENDER_STATES))
        ).first()
        if approved_amendment:
            return doc
    elif principal.is_authority:
        opened = db.scalars(
            select(Bid.id)
            .join(BidDocument, BidDocument.bid_id == Bid.id)
            .join(Tender, Tender.id == Bid.tender_id)
            .where(BidDocument.document_id == doc.id,
                   Tender.authority_id == principal.organization_id,
                   Bid.status.in_(OPENED_BID_STATES))
        ).first()
        if opened:
            audit.record(db, principal, "BID_DOCUMENT_ACCESSED", "document", doc.id,
                         metadata={"bid_id": opened}, visible_to=[doc.organization_id])
            db.commit()
            return doc
    audit.record_denied(principal, "DOCUMENT_ACCESS_DENIED", "document", document_id,
                        "document belongs to another organisation or is not yet disclosed",
                        visible_to=[doc.organization_id])
    raise _not_found("Document")


def get_workflow(db: Session, principal: Principal, workflow_id: str) -> WorkflowRun:
    run = db.get(WorkflowRun, workflow_id)
    if run is None or not (principal.is_platform_admin or run.organization_id == principal.organization_id):
        raise _not_found("Workflow")
    return run


def audit_filter(principal: Principal):
    """Rows of the audit log this principal may read."""
    from app.db.models import AuditEvent

    if principal.is_platform_admin:
        return True
    return or_(AuditEvent.organization_id == principal.organization_id,
               AuditEvent.visible_to.contains([principal.organization_id]))
