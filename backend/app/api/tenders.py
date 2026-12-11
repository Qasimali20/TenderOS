from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.api.deps import read_upload
from app.core import audit, tenant_scope
from app.core.auth import Principal, current_principal
from app.core.permissions import Perm, has, require
from app.core.rate_limit import expensive
from app.db.base import utcnow
from app.db.enums import ExtractionStatus, Provenance, RubricStatus
from app.db.models import (
    Approval,
    Bid,
    Document,
    EvaluationCriterion,
    EvaluationRubric,
    IntegrityFinding,
    Tender,
    TenderRequirement,
    TenderVersion,
)
from app.db.session import get_db
from app.schemas import out
from app.schemas.inputs import RequirementPatch, RubricInput, SearchInput, TenderCreate
from app.services import document_service, tender_service

router = APIRouter(prefix="/tenders", tags=["tenders"])


def search_statement(principal: Principal, f: SearchInput):
    stmt = tenant_scope.tender_query(principal)
    if f.q:
        like = f"%{f.q.strip()}%"
        stmt = stmt.where(or_(Tender.title.ilike(like), Tender.reference_number.ilike(like),
                              Tender.buyer_name.ilike(like), Tender.description.ilike(like)))
    if f.category:
        stmt = stmt.where(Tender.category.ilike(f"%{f.category}%"))
    if f.location:
        stmt = stmt.where(Tender.location.ilike(f"%{f.location}%"))
    if f.buyer:
        stmt = stmt.where(Tender.buyer_name.ilike(f"%{f.buyer}%"))
    if f.source:
        stmt = stmt.where(Tender.source_name == f.source)
    if f.open_only:
        stmt = stmt.where(Tender.deadline > utcnow())
    if f.status:
        stmt = stmt.where(Tender.status == f.status)
    if f.deadline_after:
        stmt = stmt.where(Tender.deadline >= f.deadline_after)
    if f.deadline_before:
        stmt = stmt.where(Tender.deadline <= f.deadline_before)
    if f.min_value is not None:
        stmt = stmt.where(Tender.estimated_value >= f.min_value)
    if f.max_value is not None:
        stmt = stmt.where(Tender.estimated_value <= f.max_value)
    # Tenders still open come first, soonest deadline first; closed ones follow, most recently closed first.
    closed = Tender.deadline < utcnow()
    return stmt.order_by(closed.asc().nulls_first(), case((closed, None), else_=Tender.deadline).asc().nulls_last(),
                         Tender.deadline.desc())


@router.get("")
def list_tenders(q: str | None = None, category: str | None = None, location: str | None = None,
                 status_filter: str | None = Query(default=None, alias="status"),
                 principal: Principal = Depends(require(Perm.TENDER_READ)), db: Session = Depends(get_db)) -> list[dict]:
    stmt = search_statement(principal, SearchInput(q=q, category=category, location=location, status=status_filter))
    return [out.tender(t) for t in db.scalars(stmt.limit(200))]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_tender(body: TenderCreate, principal: Principal = Depends(require(Perm.TENDER_MANAGE)),
                  db: Session = Depends(get_db)) -> dict:
    tender = tender_service.create_tender(db, authority_id=principal.organization_id, fields={
        **body.model_dump(), "provenance": Provenance.USER_UPLOAD.value})
    audit.record(db, principal, "TENDER_CREATED", "tender", tender.id, metadata={"reference": tender.reference_number})
    db.commit()
    return out.tender(tender)


@router.get("/{tender_id}")
def get_tender(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
               db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    versions = list(db.scalars(select(TenderVersion).where(TenderVersion.tender_id == tender.id)
                               .order_by(TenderVersion.version_number)))
    owner = principal.is_authority and tender.authority_id == principal.organization_id
    # Suppliers see only documents of approved versions (drafts stay private to the authority).
    visible_ids = {i for v in versions if owner or v.status != "draft" for i in v.source_document_ids}
    documents = list(db.scalars(select(Document).where(Document.id.in_(visible_ids)).order_by(Document.created_at)))
    requirement_rows = tender_service.requirements(db, tender)
    rubric = tender_service.rubric(db, tender)
    payload = out.tender(tender) | {
        "versions": [out.version(v) for v in versions if owner or v.status != "draft"],
        "documents": [out.document(d) for d in documents],
        "requirement_counts": {
            "total": len(requirement_rows), "mandatory": sum(r.mandatory for r in requirement_rows),
            "approved": sum(r.approved for r in requirement_rows),
            "needs_review": sum(r.extraction_status == ExtractionStatus.NEEDS_REVIEW.value for r in requirement_rows)},
        "rubric_status": rubric.status if rubric else None,
        "is_owner": owner,
        "public_source": tender_service.is_public_source(tender),
    }
    if owner:
        payload["pending_approvals"] = [
            {"id": a.id, "gate": a.gate, "requested_by": a.requested_by, "requested_at": out.iso(a.requested_at)}
            for a in db.scalars(select(Approval).where(Approval.object_id == tender.id, Approval.decision == "pending"))]
        payload["bid_counts"] = dict(db.execute(select(Bid.status, func.count()).where(
            Bid.tender_id == tender.id, Bid.status != "draft", Bid.status != "approved_by_supplier")
            .group_by(Bid.status)).all())
    return payload


@router.post("/{tender_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(tender_id: str, file: UploadFile = File(...),
                          principal: Principal = Depends(require(Perm.TENDER_MANAGE)),
                          _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    data = await read_upload(file)
    stored = document_service.store_document(
        db, organization_id=principal.organization_id, uploaded_by=principal.user_id,
        filename=file.filename or "tender.pdf", data=data, classification="tender_document")
    tender_service.attach_document(db, tender, stored.document)
    audit.record(db, principal, "TENDER_DOCUMENT_UPLOADED", "tender", tender.id,
                 metadata={"document_id": stored.document.id, "sha256": stored.document.sha256,
                           "duplicate": stored.duplicate})
    db.commit()
    return out.document(stored.document) | {"duplicate": stored.duplicate, "warnings": stored.warnings}


@router.get("/{tender_id}/versions")
def versions(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
             db: Session = Depends(get_db)) -> list[dict]:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    owner = tender.authority_id == principal.organization_id
    rows = db.scalars(select(TenderVersion).where(TenderVersion.tender_id == tender.id)
                      .order_by(TenderVersion.version_number))
    return [out.version(v) for v in rows if owner or v.status != "draft"]


@router.get("/{tender_id}/requirements")
def requirements(tender_id: str, version: int | None = None,
                 principal: Principal = Depends(require(Perm.TENDER_READ)), db: Session = Depends(get_db)) -> list[dict]:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    owner = tender.authority_id == principal.organization_id
    target = tender_service.version(db, tender, version)
    if not owner and target.status == "draft":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tender version not found")
    rows = tender_service.requirements(db, tender, version)
    # Non-owners see the approved register only (no rejected extractions, no internal review notes).
    return [out.requirement(r) if owner else out.requirement(r) | {"review_note": None}
            for r in rows if owner or r.approved or r.change_type == "removed"]


@router.patch("/{tender_id}/requirements/{requirement_id}")
def patch_requirement(tender_id: str, requirement_id: str, body: RequirementPatch,
                      principal: Principal = Depends(require(Perm.TENDER_APPROVE)), db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    current = tender_service.version(db, tender)
    row = db.get(TenderRequirement, requirement_id)
    if row is None or row.tender_version_id != current.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Requirement not found in the current version")
    if current.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "This version is approved and immutable; issue an amendment")
    before = {"description": row.description, "mandatory": row.mandatory, "type": row.requirement_type,
              "status": row.extraction_status}
    if body.description is not None:
        row.description = body.description
    if body.requirement_type is not None:
        row.requirement_type = body.requirement_type
    if body.mandatory is not None:
        row.mandatory = body.mandatory
    if body.rejected is not None:
        row.extraction_status = (ExtractionStatus.REJECTED.value if body.rejected
                                 else ExtractionStatus.NEEDS_REVIEW.value)
        row.approved = False
    audit.record(db, principal, "TENDER_REQUIREMENT_EDITED", "requirement", row.id, metadata={
        "tender_id": tender.id, "req_key": row.req_key, "before": before,
        "after": {"description": row.description, "mandatory": row.mandatory, "type": row.requirement_type,
                  "status": row.extraction_status}})
    db.commit()
    return out.requirement(row)


@router.post("/{tender_id}/analyze", status_code=status.HTTP_202_ACCEPTED)
def analyze(tender_id: str, principal: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    """Authority drafts are analysed by their procurement officers. A notice from a public portal is analysed
    once, by the first supplier (or platform administrator) who asks; the register is then shared."""
    tender = tenant_scope.get_tender(db, principal, tender_id)
    if tender_service.is_public_source(tender):
        if not (has(principal, Perm.SUPPLIER_BID) or has(principal, Perm.ADMIN)):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Public notices are analysed from a supplier workspace")
        if tender_service.requirements(db, tender):
            raise HTTPException(status.HTTP_409_CONFLICT, "This notice already has a requirements register")
        if not tender_service.version(db, tender).source_document_ids:
            raise HTTPException(status.HTTP_409_CONFLICT, "No bidding document is attached to this notice")
    else:
        if not has(principal, Perm.TENDER_MANAGE):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only procurement officers can analyse a tender draft")
        tenant_scope.get_tender(db, principal, tender_id, manage=True)
        if tender_service.version(db, tender).status != "draft":
            raise HTTPException(status.HTTP_409_CONFLICT, "This version is approved and immutable; issue an amendment")
    run = runtime.launch(db, principal, "tender_analysis", object_type="tender", object_id=tender.id,
                         title=f"Analyse tender {tender.reference_number}", state={"tender_id": tender.id},
                         idempotency_key=f"tender_analysis:{tender.id}")
    audit.record(db, principal, "TENDER_ANALYSIS_STARTED", "tender", tender.id, workflow_run_id=run.id)
    db.commit()
    return out.workflow(run)


@router.post("/{tender_id}/requirements/approve")
def approve_requirements(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_APPROVE)),
                         db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    approved = tender_service.approve_requirements(db, principal, tender)
    db.commit()
    return {"approved": approved}


def _rubric_payload(db: Session, tender: Tender) -> dict | None:
    row = tender_service.rubric(db, tender)
    if row is None:
        return None
    rows = tender_service.criteria(db, row.id)
    return out.rubric(row, rows, tender_service.validate_rubric(row, rows))


@router.get("/{tender_id}/rubric")
def get_rubric(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
               db: Session = Depends(get_db)) -> dict | None:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    payload = _rubric_payload(db, tender)
    if payload and tender.authority_id != principal.organization_id and payload["status"] != "approved":
        return None  # a draft rubric is private to the authority
    return payload


@router.post("/{tender_id}/rubric")
def save_rubric(tender_id: str, body: RubricInput, principal: Principal = Depends(require(Perm.RUBRIC_MANAGE)),
                db: Session = Depends(get_db)) -> dict:
    """Create or replace the DRAFT rubric. An approved rubric is frozen: it can only change through an amendment."""
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    current = tender_service.version(db, tender)
    row = tender_service.rubric(db, tender)
    if row and row.status == RubricStatus.APPROVED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "The approved rubric is frozen for this tender version")
    if row is None:
        row = EvaluationRubric(tender_id=tender.id, tender_version_id=current.id, version=1)
        db.add(row)
        db.flush()
    previous = {c.crit_key: c for c in tender_service.criteria(db, row.id)}
    row.selection_method, row.technical_total, row.pass_mark = body.selection_method, body.technical_total, body.pass_mark
    row.financial_formula = ({"method": "lowest_evaluated_cost", "basis": "Least Cost Based Selection (LCBS)",
                              "arithmetic_correction": "unit_price_prevails"} if body.selection_method == "LCBS" else {})
    row.source_note = f"Edited by {principal.name}. Requires approval before use."
    for old in previous.values():
        db.delete(old)
    db.flush()
    for position, c in enumerate(body.criteria, start=1):
        old = previous.get(c.crit_key)
        db.add(EvaluationCriterion(
            rubric_id=row.id, crit_key=c.crit_key, name=c.name, description=c.description, weight=c.weight,
            scoring_method="all_or_nothing" if len(c.bands) <= 1 else "bands",
            bands=[b.model_dump() for b in c.bands], fact_key=c.fact_key, mandatory_gate=c.mandatory_gate,
            requirement_keys=old.requirement_keys if old else [],
            source_document_id=old.source_document_id if old else None,
            page_number=old.page_number if old else None, source_excerpt=old.source_excerpt if old else "",
            position=position))
    audit.record(db, principal, "RUBRIC_EDITED", "rubric", row.id,
                 metadata={"tender_id": tender.id, "criteria": len(body.criteria), "technical_total": body.technical_total})
    db.commit()
    return _rubric_payload(db, tender)


@router.post("/{tender_id}/rubric/approve")
def approve_rubric(tender_id: str, principal: Principal = Depends(require(Perm.RUBRIC_APPROVE)),
                   db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    tender_service.approve_rubric(db, principal, tender)
    db.commit()
    return _rubric_payload(db, tender)


@router.post("/{tender_id}/publish")
def publish(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_APPROVE)),
            db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    tender_service.publish(db, principal, tender)
    db.commit()
    return out.tender(tender)


@router.get("/{tender_id}/findings")
def tender_findings(tender_id: str, principal: Principal = Depends(current_principal),
                    db: Session = Depends(get_db)) -> list[dict]:
    """Integrity findings this organisation is entitled to see for the tender (its own scope only)."""
    tender = tenant_scope.get_tender(db, principal, tender_id)
    if principal.is_authority and not has(principal, Perm.TENDER_READ):
        return []
    rows = db.scalars(select(IntegrityFinding).where(
        IntegrityFinding.tender_id == tender.id, IntegrityFinding.visibility_org_id == principal.organization_id,
        IntegrityFinding.is_current.is_(True)).order_by(IntegrityFinding.created_at.desc()))
    return [out.finding(f) for f in rows]
