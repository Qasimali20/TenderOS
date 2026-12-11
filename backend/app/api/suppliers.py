from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.api.deps import read_upload
from app.core import audit, tenant_scope
from app.core.auth import Principal
from app.core.permissions import Perm, require
from app.core.rate_limit import expensive
from app.db.models import Bid, IntegrityFinding, Notification, SupplierEvidence, SupplierProfile, Tender
from app.db.session import get_db
from app.schemas import out
from app.schemas.agents import EvidenceType
from app.schemas.inputs import BidInputs, EvidencePatch, ParagraphEdit, ProfileInput
from app.services import (
    amendment_service,
    bid_service,
    compliance_service,
    document_service,
    evidence_service,
    tender_service,
)

router = APIRouter(prefix="/supplier", tags=["supplier"])
_EVIDENCE_TYPES = set(EvidenceType.__args__) - {"none"}


def _supplier(principal: Principal) -> str:
    if not principal.is_supplier:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This workspace is for supplier organisations")
    return principal.organization_id


@router.get("/profile")
def get_profile(principal: Principal = Depends(require(Perm.SUPPLIER_BID)), db: Session = Depends(get_db)) -> dict | None:
    row = db.get(SupplierProfile, _supplier(principal))
    return out.profile(row) if row else None


@router.put("/profile")
def put_profile(body: ProfileInput, principal: Principal = Depends(require(Perm.SUPPLIER_PROFILE)),
                db: Session = Depends(get_db)) -> dict:
    row = db.get(SupplierProfile, _supplier(principal))
    if row is None:
        row = SupplierProfile(organization_id=principal.organization_id, **body.model_dump())
        db.add(row)
    else:
        for key, value in body.model_dump().items():
            setattr(row, key, value)
    audit.record(db, principal, "SUPPLIER_PROFILE_UPDATED", "supplier_profile", principal.organization_id)
    db.commit()
    return out.profile(row)


@router.get("/evidence")
def list_evidence(principal: Principal = Depends(require(Perm.SUPPLIER_BID)), db: Session = Depends(get_db)) -> list[dict]:
    return [out.evidence(e) for e in evidence_service.list_evidence(db, _supplier(principal))]


@router.post("/evidence", status_code=status.HTTP_201_CREATED)
async def upload_evidence(
    file: UploadFile = File(...), evidence_type: str = Form(...), title: str = Form(..., max_length=300),
    issuer: str | None = Form(default=None), issued_to: str | None = Form(default=None),
    issue_date: date | None = Form(default=None), expiry_date: date | None = Form(default=None),
    attributes: str = Form(default="{}"),
    principal: Principal = Depends(require(Perm.SUPPLIER_EVIDENCE)), _: Principal = Depends(expensive),
    db: Session = Depends(get_db),
) -> dict:
    """Upload one evidence document with its metadata. Facts in `attributes` are entered by the supplier from
    the document; the platform never fills them in."""
    if evidence_type not in _EVIDENCE_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown evidence type '{evidence_type}'")
    try:
        parsed = json.loads(attributes)
        if not isinstance(parsed, dict):
            raise ValueError
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "attributes must be a JSON object") from exc
    stored = document_service.store_document(
        db, organization_id=_supplier(principal), uploaded_by=principal.user_id,
        filename=file.filename or "evidence.pdf", data=await read_upload(file), classification="supplier_evidence")
    row = SupplierEvidence(organization_id=principal.organization_id, document_id=stored.document.id,
                           evidence_type=evidence_type, title=title, issuer=issuer, issued_to=issued_to,
                           issue_date=issue_date, expiry_date=expiry_date, attributes=parsed,
                           verification_status="supplier_declared")
    db.add(row)
    db.flush()
    audit.record(db, principal, "SUPPLIER_EVIDENCE_UPLOADED", "supplier_evidence", row.id,
                 metadata={"document_id": stored.document.id, "evidence_type": evidence_type,
                           "duplicate_file": stored.duplicate})
    db.commit()
    return out.evidence(row) | {"duplicate_file": stored.duplicate, "warnings": stored.warnings}


@router.patch("/evidence/{evidence_id}")
def patch_evidence(evidence_id: str, body: EvidencePatch,
                   principal: Principal = Depends(require(Perm.SUPPLIER_EVIDENCE)), db: Session = Depends(get_db)) -> dict:
    row = db.get(SupplierEvidence, evidence_id)
    if row is None or row.organization_id != principal.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evidence not found")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    row.verification_status = "supplier_declared"  # an edited record is no longer independently verified
    audit.record(db, principal, "SUPPLIER_EVIDENCE_EDITED", "supplier_evidence", row.id,
                 metadata={"fields": sorted(body.model_dump(exclude_unset=True))})
    db.commit()
    return out.evidence(row)


@router.post("/tenders/{tender_id}/assess", status_code=status.HTTP_202_ACCEPTED)
def assess(tender_id: str, principal: Principal = Depends(require(Perm.SUPPLIER_BID)),
           _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    if not any(r.approved for r in tender_service.requirements(db, tender)):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This tender has no approved requirements register in TENDEROS yet")
    run = runtime.launch(db, principal, "supplier_assessment", object_type="tender", object_id=tender.id,
                         title=f"Assess eligibility for {tender.reference_number}",
                         state={"tender_id": tender.id, "supplier_id": _supplier(principal)},
                         idempotency_key=f"supplier_assessment:{tender.id}:{principal.organization_id}")
    db.commit()
    return out.workflow(run)


@router.get("/tenders/{tender_id}/compliance")
def compliance(tender_id: str, version: int | None = None,
               principal: Principal = Depends(require(Perm.SUPPLIER_BID)), db: Session = Depends(get_db)) -> dict:
    """This supplier's compliance matrix. `version` returns the preserved result for an earlier tender version."""
    tender = tenant_scope.get_tender(db, principal, tender_id)
    supplier_id = _supplier(principal)
    target = version or tender.current_version
    requirements = [r for r in tender_service.requirements(db, tender, target) if r.approved or r.change_type == "removed"]
    rows = compliance_service.current_mappings(db, tender.id, supplier_id, None if version is None else version)
    if version is not None:  # the last result recorded for each requirement under that version
        rows = list({m.req_key: m for m in rows}.values())
    critical = len(db.scalars(select(IntegrityFinding.id).where(
        IntegrityFinding.tender_id == tender.id, IntegrityFinding.visibility_org_id == supplier_id,
        IntegrityFinding.is_current.is_(True), IntegrityFinding.status == "open",
        IntegrityFinding.severity.in_(("critical", "high")))).all())
    return {
        "tender_version": target, "current_version": tender.current_version,
        "requirements": [out.requirement(r) | {"review_note": None} for r in requirements],
        "mappings": [out.mapping(m) for m in rows],
        "readiness": compliance_service.readiness(rows, [r for r in requirements if r.approved], critical) if rows else None,
        "transitions": amendment_service.supplier_transitions(db, tender, supplier_id) if version is None else [],
        "evidence": [out.evidence(e) for e in evidence_service.list_evidence(db, supplier_id)],
    }


@router.post("/tenders/{tender_id}/prepare-bid", status_code=status.HTTP_202_ACCEPTED)
def prepare_bid(tender_id: str, principal: Principal = Depends(require(Perm.SUPPLIER_BID)),
                _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    if not any(r.approved for r in tender_service.requirements(db, tender)):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This tender has no approved requirements register in TENDEROS yet")
    bid = bid_service.get_or_create(db, tender, _supplier(principal))
    if bid.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, f"The bid is {bid.status.replace('_', ' ')}; reopen it to redraft")
    run = runtime.launch(db, principal, "bid_preparation", object_type="bid", object_id=bid.id,
                         title=f"Prepare bid for {tender.reference_number}",
                         state={"bid_id": bid.id, "tender_id": tender.id, "supplier_id": bid.supplier_id},
                         idempotency_key=f"bid_preparation:{bid.id}")
    db.commit()
    return out.workflow(run) | {"bid_id": bid.id}


@router.get("/bids")
def my_bids(principal: Principal = Depends(require(Perm.SUPPLIER_BID)), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.execute(select(Bid, Tender).join(Tender, Tender.id == Bid.tender_id)
                      .where(Bid.supplier_id == _supplier(principal)).order_by(Bid.created_at.desc()))
    return [{"id": b.id, "status": b.status, "tender_id": t.id, "tender_title": t.title,
             "reference_number": t.reference_number, "deadline": out.iso(t.deadline),
             "tender_version_number": b.tender_version_number, "current_version": t.current_version,
             "stale_reason": b.stale_reason, "readiness": b.readiness} for b, t in rows]


@router.get("/bids/{bid_id}")
def get_bid(bid_id: str, principal: Principal = Depends(require(Perm.SUPPLIER_BID)), db: Session = Depends(get_db)) -> dict:
    bid = tenant_scope.own_bid(db, principal, bid_id)
    findings = db.scalars(select(IntegrityFinding).where(
        IntegrityFinding.tender_id == bid.tender_id, IntegrityFinding.visibility_org_id == bid.supplier_id,
        IntegrityFinding.is_current.is_(True)).order_by(IntegrityFinding.created_at))
    return out.bid_own(bid) | {"findings": [out.finding(f) for f in findings],
                               "price_check": bid_service.price_summary(bid)}


@router.put("/bids/{bid_id}/inputs")
def put_inputs(bid_id: str, body: BidInputs, principal: Principal = Depends(require(Perm.SUPPLIER_BID)),
               db: Session = Depends(get_db)) -> dict:
    bid = tenant_scope.own_bid(db, principal, bid_id)
    bid_service.update_inputs(
        db, principal, bid,
        price_schedule=[line.model_dump() for line in body.price_schedule] if body.price_schedule is not None else None,
        declared_total=body.declared_total, declared_facts=body.declared_facts)
    db.commit()
    return out.bid_own(bid) | {"price_check": bid_service.price_summary(bid)}


@router.patch("/bids/{bid_id}/draft")
def edit_draft(bid_id: str, body: ParagraphEdit, principal: Principal = Depends(require(Perm.SUPPLIER_BID)),
               db: Session = Depends(get_db)) -> dict:
    bid = tenant_scope.own_bid(db, principal, bid_id)
    bid_service.edit_paragraph(db, principal, bid, body.section_key, body.index, body.text)
    db.commit()
    return out.bid_own(bid)


@router.post("/bids/{bid_id}/approve")
def approve_bid(bid_id: str, principal: Principal = Depends(require(Perm.SUPPLIER_BID_APPROVE)),
                db: Session = Depends(get_db)) -> dict:
    bid = bid_service.approve(db, principal, tenant_scope.own_bid(db, principal, bid_id))
    db.commit()
    return out.bid_own(bid)


@router.post("/bids/{bid_id}/reopen")
def reopen_bid(bid_id: str, principal: Principal = Depends(require(Perm.SUPPLIER_BID_APPROVE)),
               db: Session = Depends(get_db)) -> dict:
    bid = bid_service.reopen(db, principal, tenant_scope.own_bid(db, principal, bid_id))
    db.commit()
    return out.bid_own(bid)


@router.post("/bids/{bid_id}/lodge")
def lodge_bid(bid_id: str, principal: Principal = Depends(require(Perm.SUPPLIER_BID_APPROVE)),
              db: Session = Depends(get_db)) -> dict:
    """Lodge the approved bid as a sealed package with the procuring authority (never a submission to an external portal)."""
    bid = tenant_scope.own_bid(db, principal, bid_id)
    bid_service.lodge_sealed(db, principal, bid, db.get(Tender, bid.tender_id))
    db.commit()
    return out.bid_own(bid)


@router.post("/bids/{bid_id}/export")
def export_bid(bid_id: str, format: str = "docx", principal: Principal = Depends(require(Perm.SUPPLIER_BID)),
               db: Session = Depends(get_db)) -> Response:
    """Export the bid response (DOCX) or the compliance matrix and price schedule (XLSX)."""
    bid = tenant_scope.own_bid(db, principal, bid_id)
    tender = db.get(Tender, bid.tender_id)
    if format == "docx":
        data, mime = bid_service.export_docx(db, bid, tender), document_service.ALLOWED[".docx"][0]
    elif format == "xlsx":
        data, mime = bid_service.export_xlsx(db, bid, tender), document_service.ALLOWED[".xlsx"][0]
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "format must be docx or xlsx")
    label = "DRAFT-" if bid.status == "draft" else ""
    filename = f"{label}bid-{tender.reference_number}-v{bid.tender_version_number}.{format}"
    audit.record(db, principal, "BID_PACKAGE_EXPORTED", "bid", bid.id,
                 metadata={"format": format, "draft": bid.status == "draft", "bytes": len(data)})
    db.commit()
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/notifications")
def notifications(principal: Principal = Depends(require(Perm.SUPPLIER_BID)), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Notification).where(Notification.organization_id == _supplier(principal))
                      .order_by(Notification.created_at.desc()).limit(50))
    return [{"id": n.id, "kind": n.kind, "message": n.message, "tender_id": n.tender_id, "read": n.read,
             "created_at": out.iso(n.created_at)} for n in rows]
