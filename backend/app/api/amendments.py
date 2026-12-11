from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.api.deps import read_upload
from app.core import tenant_scope
from app.core.auth import Principal
from app.core.permissions import Perm, require
from app.core.rate_limit import expensive
from app.db.models import Amendment, Tender
from app.db.session import get_db
from app.schemas import out
from app.schemas.inputs import Decision
from app.services import amendment_service, document_service

router = APIRouter(tags=["amendments"])


def _amendment(db: Session, principal: Principal, amendment_id: str) -> tuple[Amendment, Tender]:
    amendment = db.get(Amendment, amendment_id)
    tender = db.get(Tender, amendment.tender_id) if amendment else None
    if amendment is None or tender is None or tender.authority_id != principal.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Amendment not found")
    return amendment, tender


def _start_analysis(db: Session, principal: Principal, amendment: Amendment, tender: Tender) -> dict:
    run = runtime.launch(db, principal, "amendment_analysis", object_type="amendment", object_id=amendment.id,
                         title=f"Analyse amendment to {tender.reference_number}",
                         state={"amendment_id": amendment.id, "tender_id": tender.id},
                         idempotency_key=f"amendment_analysis:{amendment.id}")
    db.commit()
    return out.amendment(amendment) | {"workflow": out.workflow(run)}


def _require_amendable(tender: Tender) -> None:
    if tender.status == "draft" or tender.status == "analyzed":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "The tender is not published yet: edit the draft directly instead of amending it")


@router.post("/tenders/{tender_id}/amendments", status_code=status.HTTP_202_ACCEPTED)
async def upload_amendment(tender_id: str, file: UploadFile = File(...), title: str = Form(default="Amendment"),
                           principal: Principal = Depends(require(Perm.AMENDMENT_MANAGE)),
                           _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    _require_amendable(tender)
    stored = document_service.store_document(
        db, organization_id=principal.organization_id, uploaded_by=principal.user_id,
        filename=file.filename or "amendment.pdf", data=await read_upload(file), classification="amendment")
    amendment = amendment_service.create(db, principal, tender, stored.document, title[:300])
    db.commit()
    return _start_analysis(db, principal, amendment, tender)


@router.get("/tenders/{tender_id}/amendments")
def list_amendments(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
                    db: Session = Depends(get_db)) -> list[dict]:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    owner = tender.authority_id == principal.organization_id
    rows = db.scalars(select(Amendment).where(Amendment.tender_id == tender.id).order_by(Amendment.created_at))
    if owner:
        return [out.amendment(a) for a in rows]
    # Other organisations see approved amendments only, and only the published change set (no impact data).
    return [out.amendment(a) | {"impact": {}} for a in rows if a.status == "approved"]


@router.get("/amendments/{amendment_id}")
def get_amendment(amendment_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
                  db: Session = Depends(get_db)) -> dict:
    amendment, _ = _amendment(db, principal, amendment_id)
    return out.amendment(amendment)


@router.post("/amendments/{amendment_id}/analyze", status_code=status.HTTP_202_ACCEPTED)
def analyze(amendment_id: str, principal: Principal = Depends(require(Perm.AMENDMENT_MANAGE)),
            _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    amendment, tender = _amendment(db, principal, amendment_id)
    if amendment.status not in ("uploaded", "analyzed"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Amendment is already {amendment.status}")
    return _start_analysis(db, principal, amendment, tender)


@router.post("/amendments/{amendment_id}/approve")
def decide(amendment_id: str, body: Decision, principal: Principal = Depends(require(Perm.AMENDMENT_APPROVE)),
           db: Session = Depends(get_db)) -> dict:
    """Human decision on the proposed change set. Approval creates the next immutable tender version and
    starts the reassessment workflow; rejection leaves the tender exactly as it was."""
    amendment, tender = _amendment(db, principal, amendment_id)
    if body.decision == "rejected":
        amendment_service.reject(db, principal, amendment, body.note)
        db.commit()
        return out.amendment(amendment)
    amendment_service.approve_and_apply(db, principal, amendment, body.note)
    db.commit()
    run = runtime.launch(db, principal, "amendment_reassessment", object_type="amendment", object_id=amendment.id,
                         title=f"Propagate amendment to {tender.reference_number} v{amendment.resulting_version}",
                         state={"amendment_id": amendment.id, "tender_id": tender.id},
                         idempotency_key=f"amendment_reassessment:{amendment.id}")
    db.commit()
    return out.amendment(amendment) | {"workflow": out.workflow(run)}


@router.get("/amendments/{amendment_id}/impact")
def impact(amendment_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
           db: Session = Depends(get_db)) -> dict:
    amendment, tender = _amendment(db, principal, amendment_id)
    if amendment.status in ("uploaded", "analyzed") and amendment.change_set.get("changes") is not None:
        return {"status": amendment.status, "preview": amendment_service.impact_preview(db, tender, amendment.change_set)}
    return {"status": amendment.status, **out.amendment(amendment)["impact"]}


@router.post("/amendments/{amendment_id}/reassess", status_code=status.HTTP_202_ACCEPTED)
def reassess(amendment_id: str, principal: Principal = Depends(require(Perm.AMENDMENT_MANAGE)),
             _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    """Resume the reassessment of an approved amendment if its workflow failed part-way."""
    from app.db.models import WorkflowRun

    amendment, _tender = _amendment(db, principal, amendment_id)
    if amendment.status != "approved":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an approved amendment can be reassessed")
    run = db.scalars(select(WorkflowRun).where(WorkflowRun.workflow_type == "amendment_reassessment",
                                               WorkflowRun.object_id == amendment.id)
                     .order_by(WorkflowRun.started_at.desc())).first()
    if run is None or run.status != "failed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Reassessment has already run for this amendment")
    return out.workflow(runtime.resume(db, run))
