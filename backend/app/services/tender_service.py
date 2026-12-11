from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.auth import Principal
from app.core.verification import require_verified
from app.db.base import utcnow
from app.db.enums import Provenance, RubricStatus, TenderStatus
from app.db.models import (
    Approval,
    Document,
    EvaluationCriterion,
    EvaluationRubric,
    Tender,
    TenderRequirement,
    TenderVersion,
)


def create_tender(db: Session, *, authority_id: str, fields: dict[str, Any]) -> Tender:
    """Create a tender with its first (draft) version. Idempotent on `source_ref` for ingested notices."""
    source_ref = fields.get("source_ref")
    if source_ref:
        existing = db.scalars(select(Tender).where(Tender.source_ref == source_ref)).first()
        if existing:
            return existing
    tender = Tender(authority_id=authority_id, **fields)
    db.add(tender)
    db.flush()
    db.add(TenderVersion(tender_id=tender.id, version_number=1, deadline=tender.deadline,
                         change_summary="Original tender"))
    db.flush()
    return tender


def is_public_source(tender: Tender) -> bool:
    """A notice ingested from a public portal. Its procuring agency does not run it on TENDEROS, so there is
    no authority-side workflow here: suppliers analyse it for their own bid preparation."""
    return tender.provenance == Provenance.REAL_PUBLIC.value and bool(tender.source_ref)


def accept_public_register(db: Session, tender: Tender) -> int:
    """Make the extracted register of a public notice usable by suppliers. It is derived from the published
    document and is not confirmed by the procuring agency; every row keeps its citation status so a
    supplier can see which requirements still need a human read."""
    rows = [r for r in requirements(db, tender) if r.extraction_status != "rejected"]
    for row in rows:
        row.approved = True
    return len(rows)


def version(db: Session, tender: Tender, number: int | None = None) -> TenderVersion:
    row = db.scalars(select(TenderVersion).where(
        TenderVersion.tender_id == tender.id,
        TenderVersion.version_number == (number or tender.current_version))).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender version not found")
    return row


def attach_document(db: Session, tender: Tender, document: Document) -> None:
    current = version(db, tender)
    if current.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This version is approved and immutable; issue an amendment instead")
    if document.id not in current.source_document_ids:
        current.source_document_ids = [*current.source_document_ids, document.id]


def requirements(db: Session, tender: Tender, number: int | None = None) -> list[TenderRequirement]:
    current = version(db, tender, number)
    return list(db.scalars(select(TenderRequirement).where(
        TenderRequirement.tender_version_id == current.id).order_by(TenderRequirement.req_key)))


def rubric(db: Session, tender: Tender, number: int | None = None) -> EvaluationRubric | None:
    current = version(db, tender, number)
    return db.scalars(select(EvaluationRubric).where(
        EvaluationRubric.tender_version_id == current.id,
        EvaluationRubric.status != RubricStatus.SUPERSEDED.value,
    ).order_by(EvaluationRubric.version.desc())).first()


def criteria(db: Session, rubric_id: str) -> list[EvaluationCriterion]:
    return list(db.scalars(select(EvaluationCriterion).where(
        EvaluationCriterion.rubric_id == rubric_id).order_by(EvaluationCriterion.position)))


def validate_rubric(rubric_row: EvaluationRubric, rows: list[EvaluationCriterion]) -> list[str]:
    """Deterministic rubric checks. An empty list means the rubric is internally consistent."""
    problems: list[str] = []
    if not rows:
        return ["The rubric has no criteria."]
    total = round(sum(c.weight for c in rows), 4)
    if round(rubric_row.technical_total, 4) != total:
        problems.append(f"Criterion weights sum to {total:g}, but the technical total is "
                        f"{rubric_row.technical_total:g}.")
    if rubric_row.pass_mark is not None and not 0 <= rubric_row.pass_mark <= rubric_row.technical_total:
        problems.append("The pass mark is outside the range of the technical total.")
    for c in rows:
        if c.weight <= 0:
            problems.append(f"{c.crit_key}: weight must be positive.")
        if not c.bands and c.fact_key != "manual":
            problems.append(f"{c.crit_key}: no scoring bands defined.")
        for band in c.bands:
            if not 0 <= float(band.get("marks", -1)) <= c.weight:
                problems.append(f"{c.crit_key}: band '{band.get('label', '')[:40]}' awards marks outside 0-{c.weight:g}.")
    if not rubric_row.selection_method or rubric_row.selection_method == "unspecified":
        problems.append("The selection method is not specified in the tender; configure it explicitly.")
    return problems


def _close_approval(db: Session, principal: Principal, object_id: str, gate: str, decision: str,
                    note: str | None = None) -> None:
    pending = db.scalars(select(Approval).where(
        Approval.object_id == object_id, Approval.gate == gate, Approval.decision == "pending")).all()
    if not pending:
        pending = [Approval(object_type="tender", object_id=object_id, gate=gate,
                            organization_id=principal.organization_id, requested_by="system")]
        db.add_all(pending)
    for row in pending:
        row.decision, row.approved_by, row.timestamp, row.note = decision, principal.user_id, utcnow(), note


def approve_requirements(db: Session, principal: Principal, tender: Tender) -> int:
    current = version(db, tender)
    rows = [r for r in requirements(db, tender) if r.extraction_status != "rejected"]
    if not rows:
        raise HTTPException(status.HTTP_409_CONFLICT, "Run tender analysis before approving requirements")
    for row in rows:
        row.approved = True
    _close_approval(db, principal, tender.id, "approve_requirements", "approved")
    audit.record(db, principal, "TENDER_REQUIREMENTS_APPROVED", "tender", tender.id, metadata={
        "version": current.version_number, "approved": len(rows),
        "needing_review_at_approval": sum(r.extraction_status == "needs_review" for r in rows)})
    return len(rows)


def approve_rubric(db: Session, principal: Principal, tender: Tender) -> EvaluationRubric:
    row = rubric(db, tender)
    if row is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No rubric to approve")
    problems = validate_rubric(row, criteria(db, row.id))
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, {"message": "Rubric is not valid", "problems": problems})
    row.status, row.approved_by, row.approved_at = RubricStatus.APPROVED.value, principal.user_id, utcnow()
    _close_approval(db, principal, tender.id, "approve_rubric", "approved")
    audit.record(db, principal, "RUBRIC_APPROVED", "rubric", row.id, metadata={
        "tender_id": tender.id, "rubric_version": row.version, "technical_total": row.technical_total,
        "pass_mark": row.pass_mark, "selection_method": row.selection_method})
    return row


def publish(db: Session, principal: Principal, tender: Tender) -> Tender:
    require_verified(db, tender.authority_id, "publish a tender")
    current = version(db, tender)
    rows = requirements(db, tender)
    if not rows or not all(r.approved for r in rows if r.extraction_status != "rejected"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Approve the extracted requirements before publishing")
    row = rubric(db, tender)
    if row is None or row.status != RubricStatus.APPROVED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "Approve the evaluation rubric before publishing")
    if tender.status not in (TenderStatus.DRAFT.value, TenderStatus.ANALYZED.value):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Tender is already {tender.status}")
    now = utcnow()
    current.status, current.approved_at, current.approved_by, current.effective_at = (
        "approved", now, principal.user_id, now)
    tender.status = TenderStatus.PUBLISHED.value
    tender.published_date = tender.published_date or now
    audit.record(db, principal, "TENDER_PUBLISHED", "tender", tender.id,
                 metadata={"version": current.version_number, "requirements": len(rows), "rubric_id": row.id})
    return tender


def set_deadline(tender: Tender, current: TenderVersion, deadline: datetime | None) -> None:
    tender.deadline = deadline
    current.deadline = deadline
