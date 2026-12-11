"""Audit and Decision Agent: consolidate validated findings into human-reviewable records and request the
human decision. It formats and summarises; it cannot override a deterministic check or a human decision."""
from __future__ import annotations

from sqlalchemy import select

from app.agents.runtime import agent_task
from app.agents.state import WorkflowState, merge_summary, principal_of
from app.core import audit
from app.db.base import utcnow
from app.db.models import Approval, Bid, Evaluation, IntegrityFinding, Tender
from app.db.session import session_scope
from app.services import compliance_service, tender_service

AGENT = "Audit and Decision Agent"


def _request(db, *, object_type: str, object_id: str, organization_id: str, gate: str) -> None:
    pending = db.scalars(select(Approval).where(Approval.object_id == object_id, Approval.gate == gate,
                                                Approval.decision == "pending")).first()
    if not pending:
        db.add(Approval(object_type=object_type, object_id=object_id, organization_id=organization_id, gate=gate,
                        requested_by=AGENT))


def bid_readiness(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "bid_readiness_report", kind="human_gate") as task, session_scope() as db:
        bid = db.get(Bid, state["bid_id"])
        tender = db.get(Tender, bid.tender_id)
        requirements = [r for r in tender_service.requirements(db, tender) if r.approved]
        mappings = compliance_service.current_mappings(db, tender.id, bid.supplier_id)
        findings = list(db.scalars(select(IntegrityFinding).where(
            IntegrityFinding.tender_id == tender.id, IntegrityFinding.visibility_org_id == bid.supplier_id,
            IntegrityFinding.is_current.is_(True), IntegrityFinding.status == "open")))
        critical = sum(f.severity in ("critical", "high") for f in findings)
        report = compliance_service.readiness(mappings, requirements, critical)
        by_key = {r.req_key: r for r in requirements}
        report["checklist"] = [
            {"req_key": m.req_key, "status": m.status, "requirement": by_key[m.req_key].description,
             "action": m.next_action, "mandatory": by_key[m.req_key].mandatory}
            for m in mappings if m.req_key in by_key
            and m.status in ("missing", "expired", "conflicting", "partially_compliant", "requires_verification")]
        report["unsupported_statements"] = sum(p.get("support") in ("no", "partly")
                                               for s in bid.draft_sections for p in s["paragraphs"])
        report["generated_at"] = utcnow().isoformat()
        report["tender_version"] = tender.current_version
        bid.readiness = report
        _request(db, object_type="bid", object_id=bid.id, organization_id=bid.supplier_id, gate="approve_bid_draft")
        audit.record(db, principal_of(state), "BID_DRAFT_PREPARED", "bid", bid.id, workflow_run_id=state["run_id"],
                     metadata={"tender_id": tender.id, "tender_version": tender.current_version,
                               "gate_result": report["gate_result"], "open_critical_findings": critical,
                               "unsupported_statements": report["unsupported_statements"]})
        task.finish(
            f"Bid-readiness report: {report['mandatory_verified']}/{report['mandatory_total']} mandatory "
            f"requirements verified, {len(report['checklist'])} open action(s), {critical} high-severity "
            f"finding(s). Draft awaits review and approval by an authorised supplier user.", **report)
        return {**merge_summary(state, readiness=report), "awaiting_human": "approve_bid_draft"}


def evaluation_report(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "evaluation_report", kind="human_gate") as task, session_scope() as db:
        evaluation = db.get(Evaluation, state["evaluation_id"])
        tender = db.get(Tender, evaluation.tender_id)
        for gate in ("approve_scores", "approve_evaluation"):
            _request(db, object_type="evaluation", object_id=evaluation.id, organization_id=tender.authority_id,
                     gate=gate)
        results = evaluation.results
        qualified = [b for b in results.get("bids", []) if b.get("qualified")]
        audit.record(db, principal_of(state), "EVALUATION_PREPARED", "evaluation", evaluation.id,
                     workflow_run_id=state["run_id"],
                     metadata={"tender_id": tender.id, "tender_version": evaluation.tender_version_number,
                               "rubric_id": evaluation.rubric_id, "bids": len(results.get("bids", [])),
                               "qualified": len(qualified)})
        task.finish(
            f"Evaluation report prepared for {len(results.get('bids', []))} bid(s) against rubric "
            f"{evaluation.rubric_id}: {len(qualified)} currently qualified. Scores are PROPOSALS; an evaluator "
            "must approve scores and an approver must approve the report. No award is made by the system.",
            bids=len(results.get("bids", [])), qualified=len(qualified))
        return {**merge_summary(state, qualified=len(qualified)), "awaiting_human": "approve_scores_and_report"}
