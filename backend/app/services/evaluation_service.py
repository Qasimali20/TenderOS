"""Authority-side evaluation: deterministic results, human decisions, and the evaluation report."""
from __future__ import annotations

import io
from typing import Any

from docx import Document as DocxDocument
from docx.shared import Pt, RGBColor
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.auth import Principal
from app.db.base import utcnow
from app.db.enums import BidStatus, GateResult, RubricStatus, TenderStatus
from app.db.models import (
    Approval,
    Bid,
    BidAssessment,
    BidDocument,
    Evaluation,
    EvaluationCriterion,
    EvaluationRubric,
    IntegrityFinding,
    Organization,
    SupplierEvidence,
    Tender,
)
from app.services import compliance_service, scoring_service, tender_service

OPENED = (BidStatus.OPENED.value, BidStatus.EVALUATED.value)


def opened_bids(db: Session, tender: Tender) -> list[Bid]:
    return list(db.scalars(select(Bid).where(Bid.tender_id == tender.id, Bid.status.in_(OPENED)).order_by(Bid.id)))


def bid_evidence(db: Session, bid: Bid) -> list[SupplierEvidence]:
    """Only the evidence the supplier included in the lodged bid package."""
    return list(db.scalars(
        select(SupplierEvidence).join(BidDocument, BidDocument.supplier_evidence_id == SupplierEvidence.id)
        .where(BidDocument.bid_id == bid.id).order_by(SupplierEvidence.evidence_type, SupplierEvidence.title)))


def current_evaluation(db: Session, tender: Tender, *, include_stale: bool = True) -> Evaluation | None:
    stmt = select(Evaluation).where(Evaluation.tender_id == tender.id, Evaluation.is_current.is_(True))
    return db.scalars(stmt.order_by(Evaluation.created_at.desc())).first()


def approved_rubric(db: Session, tender: Tender) -> EvaluationRubric:
    rubric = tender_service.rubric(db, tender)
    if rubric is None or rubric.status != RubricStatus.APPROVED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "An approved rubric is required before evaluation")
    return rubric


def assessments(db: Session, evaluation_id: str, bid_id: str | None = None) -> list[BidAssessment]:
    stmt = select(BidAssessment).where(BidAssessment.evaluation_id == evaluation_id)
    if bid_id:
        stmt = stmt.where(BidAssessment.bid_id == bid_id)
    return list(db.scalars(stmt.order_by(BidAssessment.bid_id, BidAssessment.crit_key)))


def effective_score(a: BidAssessment) -> float | None:
    return a.approved_score if a.approved_score is not None else a.proposed_score


def recalculate(db: Session, evaluation: Evaluation) -> dict[str, Any]:
    """Recompute totals and ranking from the stored scores. Pure arithmetic over database rows: the same
    inputs always give the same results, and it is rerun after every human edit."""
    tender = db.get(Tender, evaluation.tender_id)
    rubric = db.get(EvaluationRubric, evaluation.rubric_id)
    criteria = {c.id: c for c in tender_service.criteria(db, rubric.id)}
    previous = {b["bid_id"]: b for b in evaluation.results.get("bids", [])}
    decisions = evaluation.results.get("gate_decisions", {})
    rows = []
    for bid in opened_bids(db, tender):
        items = assessments(db, evaluation.id, bid.id)
        scored = [(effective_score(a), criteria[a.criterion_id]) for a in items if a.criterion_id in criteria]
        complete = len(scored) == len(criteria) and all(s is not None for s, _ in scored)
        total = scoring_service.weighted_total([(s, c.weight, c.weight) for s, c in scored if s is not None])
        non_responsive = any(c.mandatory_gate and s == 0 for s, c in scored)
        mandatory = {r.req_key for r in tender_service.requirements(db, tender, evaluation.tender_version_number)
                     if r.mandatory and r.approved}
        mappings = compliance_service.current_mappings(db, tender.id, bid.supplier_id, perspective="authority")
        computed, detail = compliance_service.gate_result(mappings, mandatory)
        decision = decisions.get(bid.id)
        gate = decision["decision"] if decision else computed.value
        price = scoring_service.corrected_schedule(bid.price_schedule, bid.declared_total)
        org = db.get(Organization, bid.supplier_id)
        rows.append({
            "bid_id": bid.id, "supplier_id": bid.supplier_id, "supplier_name": org.name if org else bid.supplier_id,
            "tender_version_number": bid.tender_version_number,
            "computed_gate": computed.value, "gate_result": gate, "gate_detail": detail, "gate_decision": decision,
            "technical_total": total, "complete": complete, "non_responsive": non_responsive,
            "quoted_total": price["quoted_total"], "evaluated_total": price["evaluated_total"],
            "price_corrections": price["corrections"],
            "open_findings": previous.get(bid.id, {}).get("open_findings", 0)})
    try:
        ranked = scoring_service.rank_bids(rows, selection_method=rubric.selection_method, pass_mark=rubric.pass_mark)
        ranking_note = None
    except ValueError as exc:  # no published formula: ask a human instead of inventing one
        ranked, ranking_note = [{**r, "qualified": False, "reasons": [str(exc)], "rank": None} for r in rows], str(exc)
    leader = next((b for b in ranked if b["rank"] == 1), None)
    evaluation.results = {
        "bids": ranked, "gate_decisions": decisions, "rubric_id": rubric.id, "rubric_version": rubric.version,
        "tender_version": evaluation.tender_version_number, "selection_method": rubric.selection_method,
        "pass_mark": rubric.pass_mark, "technical_total": rubric.technical_total, "ranking_note": ranking_note,
        "calculated_at": utcnow().isoformat(),
        "recommendation": ({"bid_id": leader["bid_id"], "supplier_name": leader["supplier_name"],
                            "basis": "Lowest evaluated cost among technically qualified, eligible bids (LCBS)."}
                           if leader else None),
        "disclaimer": "Decision support only. The award decision is made by authorised people, not by TENDEROS.",
    }
    return evaluation.results


def _editable(evaluation: Evaluation) -> None:
    if evaluation.status not in ("in_review", "scores_approved"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"The evaluation is {evaluation.status} and is read-only")


def override_score(db: Session, principal: Principal, evaluation: Evaluation, assessment: BidAssessment,
                   score: float, note: str) -> BidAssessment:
    """An evaluator's score replaces the proposal for totals, while the proposal itself is preserved."""
    if evaluation.status != "in_review":
        raise HTTPException(status.HTTP_409_CONFLICT, "Scores can only be edited while the evaluation is in review")
    criterion = db.get(EvaluationCriterion, assessment.criterion_id)
    if not 0 <= score <= criterion.weight:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Score must be between 0 and {criterion.weight:g}")
    if not note.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A justification note is required for a score change")
    before = effective_score(assessment)
    assessment.approved_score, assessment.evaluator_note = score, note.strip()
    assessment.status, assessment.reviewed_by = "overridden", principal.user_id
    recalculate(db, evaluation)
    audit.record(db, principal, "SCORE_OVERRIDDEN", "bid_assessment", assessment.id, metadata={
        "evaluation_id": evaluation.id, "bid_id": assessment.bid_id, "criterion": assessment.crit_key,
        "proposed": assessment.proposed_score, "before": before, "after": score, "note": note.strip()})
    return assessment


def decide_gate(db: Session, principal: Principal, evaluation: Evaluation, bid: Bid, decision: str, note: str) -> None:
    """Human confirmation of an eligibility outcome. A pending gate never becomes pass or fail on its own."""
    _editable(evaluation)
    if decision not in (GateResult.PASSES.value, GateResult.FAILS.value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Decision must be pass or fail")
    if not note.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A justification note is required")
    before = next((b["gate_result"] for b in evaluation.results.get("bids", []) if b["bid_id"] == bid.id), None)
    decisions = dict(evaluation.results.get("gate_decisions", {}))
    decisions[bid.id] = {"decision": decision, "by": principal.user_id, "by_name": principal.name,
                         "note": note.strip(), "at": utcnow().isoformat()}
    evaluation.results = {**evaluation.results, "gate_decisions": decisions}
    recalculate(db, evaluation)
    audit.record(db, principal, "ELIGIBILITY_DECISION_RECORDED", "bid", bid.id, metadata={
        "evaluation_id": evaluation.id, "before": before, "after": decision, "note": note.strip()})


def approve_scores(db: Session, principal: Principal, evaluation: Evaluation) -> Evaluation:
    if evaluation.status != "in_review":
        raise HTTPException(status.HTTP_409_CONFLICT, f"The evaluation is {evaluation.status}")
    items = assessments(db, evaluation.id)
    unscored = [f"{a.bid_id}/{a.crit_key}" for a in items if effective_score(a) is None]
    if unscored:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "message": "Some criteria have no score. An evaluator must score them before approval.",
            "unscored": unscored})
    for a in items:
        if a.approved_score is None:
            a.approved_score, a.status, a.reviewed_by = a.proposed_score, "approved", principal.user_id
    evaluation.status = "scores_approved"
    recalculate(db, evaluation)
    _decide(db, principal, evaluation.id, "approve_scores", "approved", None)
    audit.record(db, principal, "EVALUATION_SCORES_APPROVED", "evaluation", evaluation.id,
                 metadata={"assessments": len(items), "overridden": sum(a.status == "overridden" for a in items)})
    return evaluation


def approve_report(db: Session, principal: Principal, evaluation: Evaluation, decision: str, note: str | None) -> Evaluation:
    if evaluation.status != "scores_approved":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "An evaluator must approve the scores before the report can be approved or rejected")
    pending = [b["bid_id"] for b in evaluation.results.get("bids", [])
               if b["gate_result"] == GateResult.PENDING.value]
    if decision == "approved" and pending:
        raise HTTPException(status.HTTP_409_CONFLICT, {
            "message": "Eligibility is still pending human verification for some bids. Record a decision first.",
            "pending": pending})
    tender = db.get(Tender, evaluation.tender_id)
    evaluation.status = "approved" if decision == "approved" else "rejected"
    evaluation.decided_by, evaluation.decided_at, evaluation.decision_note = principal.user_id, utcnow(), note
    if decision == "approved":
        tender.status = TenderStatus.EVALUATED.value
        for bid in opened_bids(db, tender):
            bid.status = BidStatus.EVALUATED.value
    _decide(db, principal, evaluation.id, "approve_evaluation", decision, note)
    audit.record(db, principal, f"EVALUATION_REPORT_{decision.upper()}", "evaluation", evaluation.id,
                 visible_to=[b.supplier_id for b in opened_bids(db, tender)] if decision == "approved" else None,
                 metadata={"tender_id": tender.id, "note": note,
                           "recommendation": (evaluation.results.get("recommendation") or {}).get("bid_id"),
                           "award_made_by_system": False})
    return evaluation


def _decide(db: Session, principal: Principal, object_id: str, gate: str, decision: str, note: str | None) -> None:
    rows = db.scalars(select(Approval).where(Approval.object_id == object_id, Approval.gate == gate,
                                             Approval.decision == "pending")).all()
    if not rows:
        rows = [Approval(object_type="evaluation", object_id=object_id, gate=gate,
                         organization_id=principal.organization_id, requested_by="system")]
        db.add_all(rows)
    for row in rows:
        row.decision, row.approved_by, row.timestamp, row.note = decision, principal.user_id, utcnow(), note


def report_docx(db: Session, evaluation: Evaluation) -> bytes:
    tender = db.get(Tender, evaluation.tender_id)
    rubric = db.get(EvaluationRubric, evaluation.rubric_id)
    criteria = tender_service.criteria(db, rubric.id)
    results = evaluation.results
    doc = DocxDocument()
    banner = doc.add_paragraph().add_run(
        f"EVALUATION REPORT - status: {evaluation.status.replace('_', ' ').upper()}. Decision support only; the award "
        "decision is made by authorised people.")
    banner.bold, banner.font.size, banner.font.color.rgb = True, Pt(9), RGBColor(0xB4, 0x23, 0x18)
    doc.add_heading("Bid Evaluation Report", level=0)
    doc.add_paragraph(f"Tender: {tender.title} ({tender.reference_number})\nProcuring agency: {tender.buyer_name}\n"
                      f"Tender version evaluated: {evaluation.tender_version_number}\nRubric: {rubric.id} "
                      f"(version {rubric.version}, {rubric.selection_method}, pass mark {rubric.pass_mark:g} of "
                      f"{rubric.technical_total:g})")
    doc.add_heading("Summary", level=1)
    table = doc.add_table(rows=1, cols=6)
    table.style = "Light Grid Accent 1"
    for cell, label in zip(table.rows[0].cells, ("Bidder", "Eligibility gate", "Technical", "Evaluated price (PKR)",
                                                  "Rank", "Notes"), strict=True):
        cell.text = label
    for b in results.get("bids", []):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = b["supplier_name"], b["gate_result"].replace("_", " ")
        cells[2].text = f"{b['technical_total']:g}" + ("" if b["complete"] else " (incomplete)")
        cells[3].text = f"{b['evaluated_total']:,.0f}"
        cells[4].text = str(b["rank"] or "-")
        cells[5].text = "; ".join(b["reasons"]) or "Qualified"
    recommendation = results.get("recommendation")
    doc.add_paragraph(
        f"Recommendation for human decision: {recommendation['supplier_name']} - {recommendation['basis']}"
        if recommendation else "No bid is currently qualified; no recommendation is made.")
    items = assessments(db, evaluation.id)
    for b in results.get("bids", []):
        doc.add_heading(b["supplier_name"], level=1)
        if b["price_corrections"]:
            doc.add_paragraph("Arithmetic corrections applied under ITB 27:")
            for c in b["price_corrections"]:
                doc.add_paragraph(f"{c['item']}: quoted {c['quoted_total']:,.0f}, corrected {c['corrected_total']:,.0f} "
                                  f"({c['rule']})", style="List Bullet")
        for criterion in criteria:
            a = next((x for x in items if x.bid_id == b["bid_id"] and x.criterion_id == criterion.id), None)
            if a is None:
                continue
            score = effective_score(a)
            doc.add_paragraph(
                f"{criterion.crit_key} {criterion.name}: {'not scored' if score is None else f'{score:g}'} / "
                f"{criterion.weight:g}" + (f" (proposed {a.proposed_score:g}, changed by evaluator: {a.evaluator_note})"
                                           if a.status == "overridden" and a.proposed_score is not None else ""),
                style="List Bullet")
            doc.add_paragraph(a.rationale + (f" Uncertainty: {a.uncertainty}" if a.uncertainty else ""))
    findings = list(db.scalars(select(IntegrityFinding).where(
        IntegrityFinding.tender_id == tender.id, IntegrityFinding.visibility_org_id == tender.authority_id,
        IntegrityFinding.scope == "evaluation", IntegrityFinding.is_current.is_(True))))
    doc.add_heading("Integrity findings", level=1)
    for f in findings or []:
        doc.add_paragraph(f"[{f.severity.upper()}] {f.category.replace('_', ' ')}: {f.description}", style="List Bullet")
    if not findings:
        doc.add_paragraph("None recorded.")
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
