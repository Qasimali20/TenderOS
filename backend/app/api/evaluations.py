from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.core import audit, tenant_scope
from app.core.auth import Principal
from app.core.permissions import Perm, require
from app.core.rate_limit import expensive
from app.db.models import Bid, BidAssessment, Evaluation, IntegrityFinding, Organization, Tender
from app.db.session import get_db
from app.schemas import out
from app.schemas.inputs import Decision, GateDecision, OpenBids, ScoreOverride
from app.services import bid_service, compliance_service, document_service, evaluation_service, tender_service

router = APIRouter(tags=["evaluation"])
_SEALED = ("submitted_sealed",)


def _evaluation(db: Session, principal: Principal, evaluation_id: str) -> tuple[Evaluation, Tender]:
    evaluation = db.get(Evaluation, evaluation_id)
    tender = db.get(Tender, evaluation.tender_id) if evaluation else None
    if evaluation is None or tender is None or tender.authority_id != principal.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evaluation not found")
    return evaluation, tender


@router.post("/tenders/{tender_id}/open-bids")
def open_bids(tender_id: str, body: OpenBids, principal: Principal = Depends(require(Perm.BIDS_OPEN)),
              db: Session = Depends(get_db)) -> dict:
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    opened = bid_service.open_bids(db, principal, tender, note=body.note)
    db.commit()
    return {"opened": opened, "tender_status": tender.status}


@router.get("/tenders/{tender_id}/bids")
def tender_bids(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
                db: Session = Depends(get_db)) -> dict:
    """Before opening: only the fact that sealed packages exist. After opening: the opened bids."""
    tender = tenant_scope.get_tender(db, principal, tender_id)
    if tender.authority_id != principal.organization_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the procuring authority can list bids")
    bids = list(db.scalars(select(Bid).where(Bid.tender_id == tender.id, Bid.status.in_(
        (*_SEALED, *evaluation_service.OPENED))).order_by(Bid.submitted_at)))
    sealed = [out.bid_sealed(b, i) for i, b in enumerate((b for b in bids if b.status in _SEALED), start=1)]
    opened = []
    for bid in (b for b in bids if b.status in evaluation_service.OPENED):
        org = db.get(Organization, bid.supplier_id)
        opened.append({"id": bid.id, "supplier_id": bid.supplier_id, "supplier_name": org.name, "status": bid.status,
                       "tender_version_number": bid.tender_version_number,
                       "submitted_at": out.iso(bid.submitted_at), "opened_at": out.iso(bid.opened_at)})
    return {"tender_status": tender.status, "bids_opened_at": out.iso(tender.bids_opened_at), "sealed": sealed,
            "opened": opened, "deadline": out.iso(tender.deadline)}


@router.post("/tenders/{tender_id}/evaluate", status_code=status.HTTP_202_ACCEPTED)
def evaluate(tender_id: str, principal: Principal = Depends(require(Perm.BIDS_EVALUATE)),
             _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    """Evaluate every opened bid against the single approved rubric of the tender's current version."""
    tender = tenant_scope.get_tender(db, principal, tender_id, manage=True)
    evaluation_service.approved_rubric(db, tender)
    if not evaluation_service.opened_bids(db, tender):
        raise HTTPException(status.HTTP_409_CONFLICT, "Bids must be opened before they can be evaluated")
    run = runtime.launch(db, principal, "bid_evaluation", object_type="tender", object_id=tender.id,
                         title=f"Evaluate bids for {tender.reference_number}", state={"tender_id": tender.id},
                         idempotency_key=f"bid_evaluation:{tender.id}")
    audit.record(db, principal, "EVALUATION_STARTED", "tender", tender.id, workflow_run_id=run.id)
    db.commit()
    return out.workflow(run)


@router.get("/tenders/{tender_id}/evaluation")
def get_evaluation(tender_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
                   db: Session = Depends(get_db)) -> dict | None:
    tender = tenant_scope.get_tender(db, principal, tender_id)
    if tender.authority_id != principal.organization_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Evaluation data is private to the procuring authority")
    evaluation = evaluation_service.current_evaluation(db, tender)
    if evaluation is None:
        return None
    findings = db.scalars(select(IntegrityFinding).where(
        IntegrityFinding.tender_id == tender.id, IntegrityFinding.visibility_org_id == tender.authority_id,
        IntegrityFinding.scope == "evaluation", IntegrityFinding.is_current.is_(True)))
    history = db.scalars(select(Evaluation).where(Evaluation.tender_id == tender.id).order_by(Evaluation.created_at))
    return {
        "id": evaluation.id, "status": evaluation.status, "stale_reason": evaluation.stale_reason,
        "tender_version_number": evaluation.tender_version_number, "current_tender_version": tender.current_version,
        "rubric_id": evaluation.rubric_id, "results": evaluation.results, "workflow_run_id": evaluation.workflow_run_id,
        "decided_by": evaluation.decided_by, "decided_at": out.iso(evaluation.decided_at),
        "decision_note": evaluation.decision_note,
        "criteria": [out.criterion(c) for c in tender_service.criteria(db, evaluation.rubric_id)],
        "assessments": [out.assessment(a) for a in evaluation_service.assessments(db, evaluation.id)],
        "findings": [out.finding(f) for f in findings],
        "history": [{"id": e.id, "status": e.status, "tender_version_number": e.tender_version_number,
                     "is_current": e.is_current, "created_at": out.iso(e.created_at)} for e in history],
    }


@router.get("/bids/{bid_id}/assessment")
def bid_assessment(bid_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
                   db: Session = Depends(get_db)) -> dict:
    """An opened bid as the authority may see it: lodged evidence, eligibility checks, price arithmetic."""
    bid = tenant_scope.get_bid(db, principal, bid_id)  # 403 while sealed, 404 across tenants; both audited
    if not principal.is_authority:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Evaluation data is private to the procuring authority")
    tender = db.get(Tender, bid.tender_id)
    evaluation = evaluation_service.current_evaluation(db, tender)
    mappings = compliance_service.current_mappings(db, tender.id, bid.supplier_id, perspective="authority")
    audit.record(db, principal, "OPENED_BID_VIEWED", "bid", bid.id, visible_to=[bid.supplier_id])
    db.commit()
    return {
        "bid": {"id": bid.id, "supplier_name": db.get(Organization, bid.supplier_id).name, "status": bid.status,
                "tender_version_number": bid.tender_version_number,
                "draft_sections": bid.draft_sections, "declared_facts": bid.declared_facts},
        "price_check": bid_service.price_summary(bid),
        "evidence": [out.evidence(e) for e in evaluation_service.bid_evidence(db, bid)],
        "mappings": [out.mapping(m) for m in mappings],
        "requirements": [out.requirement(r) for r in tender_service.requirements(db, tender) if r.approved],
        "assessments": [out.assessment(a) for a in evaluation_service.assessments(db, evaluation.id, bid.id)]
        if evaluation else [],
    }


@router.patch("/evaluations/{evaluation_id}/assessments/{assessment_id}")
def override_score(evaluation_id: str, assessment_id: str, body: ScoreOverride,
                   principal: Principal = Depends(require(Perm.BIDS_EVALUATE)), db: Session = Depends(get_db)) -> dict:
    evaluation, _ = _evaluation(db, principal, evaluation_id)
    row = db.get(BidAssessment, assessment_id)
    if row is None or row.evaluation_id != evaluation.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found")
    evaluation_service.override_score(db, principal, evaluation, row, body.score, body.note)
    db.commit()
    return {"assessment": out.assessment(row), "results": evaluation.results}


@router.post("/evaluations/{evaluation_id}/gate-decision")
def gate_decision(evaluation_id: str, body: GateDecision, principal: Principal = Depends(require(Perm.BIDS_EVALUATE)),
                  db: Session = Depends(get_db)) -> dict:
    evaluation, _ = _evaluation(db, principal, evaluation_id)
    bid = db.get(Bid, body.bid_id)
    if bid is None or bid.tender_id != evaluation.tender_id or bid.status not in evaluation_service.OPENED:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bid not found in this evaluation")
    evaluation_service.decide_gate(db, principal, evaluation, bid, body.decision, body.note)
    db.commit()
    return {"results": evaluation.results}


@router.post("/evaluations/{evaluation_id}/approve-scores")
def approve_scores(evaluation_id: str, principal: Principal = Depends(require(Perm.SCORES_APPROVE)),
                   db: Session = Depends(get_db)) -> dict:
    evaluation, _ = _evaluation(db, principal, evaluation_id)
    evaluation_service.approve_scores(db, principal, evaluation)
    db.commit()
    return {"status": evaluation.status, "results": evaluation.results}


@router.post("/evaluations/{evaluation_id}/approve")
def approve_evaluation(evaluation_id: str, body: Decision,
                       principal: Principal = Depends(require(Perm.EVALUATION_APPROVE)),
                       db: Session = Depends(get_db)) -> dict:
    """Approve or reject the evaluation REPORT. This records a human decision on the report; it is not an award."""
    evaluation, _ = _evaluation(db, principal, evaluation_id)
    evaluation_service.approve_report(db, principal, evaluation, body.decision, body.note)
    db.commit()
    return {"status": evaluation.status, "results": evaluation.results}


@router.get("/evaluations/{evaluation_id}/report")
def evaluation_report(evaluation_id: str, principal: Principal = Depends(require(Perm.TENDER_READ)),
                      db: Session = Depends(get_db)) -> Response:
    evaluation, tender = _evaluation(db, principal, evaluation_id)
    data = evaluation_service.report_docx(db, evaluation)
    audit.record(db, principal, "EVALUATION_REPORT_EXPORTED", "evaluation", evaluation.id, metadata={"bytes": len(data)})
    db.commit()
    return Response(data, media_type=document_service.ALLOWED[".docx"][0], headers={
        "Content-Disposition": f'attachment; filename="evaluation-report-{tender.reference_number}.docx"'})
