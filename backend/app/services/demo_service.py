"""Private demo workspaces.

The sample scenario (one authority, one tender built from a real bidding document, three bidders, bids opened
and evaluated) is kept as a pristine TEMPLATE. Every visitor who presses "Try the demo" gets their own copy of
it, so they can approve, amend and re-evaluate freely without affecting anyone else, and the template never
changes. A copy is made by duplicating the template's rows under fresh identifiers; no model is called.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import string
from datetime import timedelta
from typing import Any

import pymupdf
from sqlalchemy import Table, delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.db import models as m
from app.db.base import Base, new_id, utcnow
from app.services import document_service

TAG = "(sample)"
TENDER_REF = "SAMPLE-IT-2026-01"
MAX_COPIES = 80
COPY_LIFETIME = timedelta(hours=36)
_ID = re.compile(r"\b[A-Z]{2,5}-[0-9a-f]{12}\b")
_CODE = re.compile(r"\(sample · ([A-Z0-9]{5})\)$")

# persona -> (template sign-in, landing page, label, what the visitor sees)
PERSONAS: dict[str, tuple[str, str, str, str]] = {
    "officer": ("officer@sample-authority.test", "/app/workbench/{tender}", "Procurement officer",
                "Open a real 91-page bidding document turned into cited requirements, then issue an amendment and watch it propagate."),
    "evaluator": ("evaluator@sample-authority.test", "/app/evaluation/{tender}", "Bid evaluator",
                  "Compare three opened bids against one frozen rubric: gates, marks, price corrections and integrity findings."),
    "supplier": ("admin@margalla-sample.test", "/app/bid-studio/{tender}", "Supplier (bidder)",
                 "See a compliance matrix decided by rules, an evidence-only draft bid and what the Red Team flagged."),
}
EXTRA_SIGN_INS = {"approver": "approver@sample-authority.test", "supplier_b": "admin@indus-sample.test",
                  "supplier_c": "admin@chenab-sample.test"}


def _scope(db: Session, org_ids: list[str]) -> dict[Table, Any]:
    """Which rows of each table belong to one scenario (template or copy)."""
    ids = lambda column, where: list(db.scalars(select(column).where(where)))  # noqa: E731
    docs = ids(m.Document.id, m.Document.organization_id.in_(org_ids))
    tenders = ids(m.Tender.id, m.Tender.authority_id.in_(org_ids))
    rubrics = ids(m.EvaluationRubric.id, m.EvaluationRubric.tender_id.in_(tenders))
    bids = ids(m.Bid.id, m.Bid.tender_id.in_(tenders))
    evaluations = ids(m.Evaluation.id, m.Evaluation.tender_id.in_(tenders))
    runs = ids(m.WorkflowRun.id, m.WorkflowRun.organization_id.in_(org_ids))
    t = lambda model: model.__table__  # noqa: E731
    return {
        t(m.Organization): m.Organization.id.in_(org_ids),
        t(m.User): m.User.organization_id.in_(org_ids),
        t(m.SupplierProfile): m.SupplierProfile.organization_id.in_(org_ids),
        t(m.Document): m.Document.id.in_(docs),
        t(m.DocumentPage): m.DocumentPage.document_id.in_(docs),
        t(m.DocumentChunk): m.DocumentChunk.document_id.in_(docs),
        t(m.SupplierEvidence): m.SupplierEvidence.organization_id.in_(org_ids),
        t(m.Tender): m.Tender.id.in_(tenders),
        t(m.TenderVersion): m.TenderVersion.tender_id.in_(tenders),
        t(m.TenderRequirement): m.TenderRequirement.tender_id.in_(tenders),
        t(m.EvaluationRubric): m.EvaluationRubric.id.in_(rubrics),
        t(m.EvaluationCriterion): m.EvaluationCriterion.rubric_id.in_(rubrics),
        t(m.Amendment): m.Amendment.tender_id.in_(tenders),
        t(m.Bid): m.Bid.id.in_(bids),
        t(m.BidDocument): m.BidDocument.bid_id.in_(bids),
        t(m.EvidenceMapping): m.EvidenceMapping.tender_id.in_(tenders),
        t(m.Evaluation): m.Evaluation.id.in_(evaluations),
        t(m.BidAssessment): m.BidAssessment.evaluation_id.in_(evaluations),
        t(m.IntegrityFinding): m.IntegrityFinding.tender_id.in_(tenders),
        t(m.OpportunityMatch): m.OpportunityMatch.supplier_id.in_(org_ids),
        t(m.WorkflowRun): m.WorkflowRun.id.in_(runs),
        t(m.AgentTask): m.AgentTask.workflow_run_id.in_(runs),
        t(m.WorkflowEvent): m.WorkflowEvent.workflow_run_id.in_(runs),
        t(m.AuditEvent): m.AuditEvent.organization_id.in_(org_ids),
        t(m.Approval): m.Approval.organization_id.in_(org_ids),
        t(m.Notification): m.Notification.organization_id.in_(org_ids),
    }


def template_org_ids(db: Session) -> list[str]:
    return list(db.scalars(select(m.Organization.id).where(m.Organization.name.like(f"%{TAG}"))))


def template_ready(db: Session) -> bool:
    """The template can be copied once its tender has opened bids and an evaluation."""
    orgs = template_org_ids(db)
    if not orgs:
        return False
    tender = db.scalars(select(m.Tender).where(m.Tender.authority_id.in_(orgs), m.Tender.reference_number == TENDER_REF)).first()
    return bool(tender and tender.status in ("bids_opened", "evaluated") and db.scalars(
        select(m.Evaluation.id).where(m.Evaluation.tender_id == tender.id)).first())


def copy_org_ids(db: Session, code: str) -> list[str]:
    return list(db.scalars(select(m.Organization.id).where(m.Organization.name.like(f"%(sample · {code})"))))


def code_of(organization_name: str) -> str | None:
    match = _CODE.search(organization_name)
    return match.group(1) if match else None


def _remap(value: Any, ids: dict[str, str]) -> Any:
    swap = lambda text: _ID.sub(lambda hit: ids.get(hit.group(), hit.group()), text)  # noqa: E731
    if isinstance(value, str):
        return swap(value)
    if isinstance(value, dict | list):
        return json.loads(swap(json.dumps(value)))
    return value


def create_copy(db: Session) -> str:
    """Duplicate the template under fresh identifiers. Returns the copy's code."""
    orgs = template_org_ids(db)
    scope = _scope(db, orgs)
    code = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5))
    rows: dict[Table, list[dict[str, Any]]] = {}
    ids: dict[str, str] = {}
    for table in Base.metadata.sorted_tables:
        if table not in scope:
            continue
        rows[table] = [dict(r) for r in db.execute(select(table).where(scope[table])).mappings()]
        for row in rows[table]:
            key = row.get("id")
            if isinstance(key, str) and _ID.fullmatch(key):
                ids[key] = new_id(key.split("-", 1)[0])
    for table, items in rows.items():
        identity = [c.name for c in table.columns if c.identity is not None]
        clones = []
        for row in items:
            clone = {k: _remap(v, ids) for k, v in row.items() if k not in identity}
            if table.name == "organizations":
                # Only the workspace label changes. The bidder's legal name (on its profile) stays exactly as it
                # appears on its certificates, so legal-entity checks behave as they do in the template.
                clone["name"] = clone["name"].replace(TAG, f"(sample · {code})")
            elif table.name == "users":
                local, _, domain = clone["email"].partition("@")
                clone["email"] = f"{local}+{code.lower()}@{domain}"
                clone["password_hash"] = None  # copies are entered through the demo button, never by password
            elif table.name == "workflow_runs":
                clone["idempotency_key"] = None
            elif table.name == "documents":
                # The copy reads the template's stored file: the bytes are identical and never modified.
                clone["storage_key"] = row["storage_key"]
            clones.append(clone)
        if clones:
            db.execute(insert(table), clones)
    db.flush()
    return code


def delete_scenario(db: Session, org_ids: list[str]) -> None:
    if not org_ids:
        return
    scope = _scope(db, org_ids)
    for table in reversed(Base.metadata.sorted_tables):
        if table in scope and table.name != "audit_events":  # the audit log is append-only by design
            db.execute(delete(table).where(scope[table]))
    # Files a copy uploaded itself live under its own organisations' folders; the template's files are elsewhere.
    for org_id in org_ids:
        folder = document_service._safe_path(org_id)
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)


def prune(db: Session) -> int:
    """Remove copies that are past their lifetime, and the oldest ones beyond the cap."""
    copies = list(db.execute(select(m.Organization.name, func.min(m.Organization.created_at))
                             .where(m.Organization.name.like("%(sample · %)")).group_by(m.Organization.name)))
    by_code: dict[str, Any] = {}
    for name, created in copies:
        code = code_of(name)
        if code:
            by_code[code] = min(created, by_code.get(code, created))
    ordered = sorted(by_code.items(), key=lambda item: item[1])
    expired = [c for c, created in ordered if utcnow() - created > COPY_LIFETIME]
    overflow = [c for c, _ in ordered if c not in expired][:max(0, len(ordered) - len(expired) - MAX_COPIES)]
    for code in expired + overflow:
        delete_scenario(db, copy_org_ids(db, code))
    return len(expired) + len(overflow)


def user_for(db: Session, code: str, sign_in: str) -> tuple[m.User, m.Organization] | None:
    local, _, domain = sign_in.partition("@")
    row = db.execute(select(m.User, m.Organization).join(m.Organization, m.Organization.id == m.User.organization_id)
                     .where(m.User.email == f"{local}+{code.lower()}@{domain}")).first()
    return (row[0], row[1]) if row else None


def tender_of(db: Session, organization_id: str) -> m.Tender | None:
    """The sample tender of the copy this organisation belongs to (authority or bidder)."""
    org = db.get(m.Organization, organization_id)
    code = code_of(org.name) if org else None
    if not code:
        return None
    return db.scalars(select(m.Tender).where(m.Tender.reference_number == TENDER_REF,
                                             m.Tender.authority_id.in_(copy_org_ids(db, code)))).first()


def state(db: Session, tender: m.Tender) -> dict[str, Any]:
    amendment = db.scalars(select(m.Amendment).where(m.Amendment.tender_id == tender.id)
                           .order_by(m.Amendment.created_at.desc())).first()
    evaluation = db.scalars(select(m.Evaluation).where(m.Evaluation.tender_id == tender.id, m.Evaluation.is_current.is_(True))).first()
    return {"tender_id": tender.id, "tender_version": tender.current_version, "tender_status": tender.status,
            "amendment_id": amendment.id if amendment else None, "amendment_status": amendment.status if amendment else None,
            "evaluation_status": evaluation.status if evaluation else None,
            "evaluation_version": evaluation.tender_version_number if evaluation else None}


CORRIGENDUM = (
    f"CORRIGENDUM No. 1 {TAG}\n\nTender {TENDER_REF}: Procurement of IT Equipment\n\nThe following clause of the Bidding "
    'Document is amended.\n\nFor: "All items shall be brand new, unused and free from defects and shall carry a minimum '
    'warranty of one (01) year from the date of delivery/installation."\n\nRead: "All items shall be brand new, unused and '
    'free from defects and shall carry a minimum warranty of three (03) years from the date of delivery/installation."\n\n'
    "All other terms and conditions of the Bidding Document remain unchanged.\n\nSample document prepared for a TENDEROS "
    "walkthrough. Not issued by any procuring agency."
)


def corrigendum_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(56, 56, 540, 780), CORRIGENDUM, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


__all__ = ["PERSONAS", "EXTRA_SIGN_INS", "TAG", "TENDER_REF", "or_"]
