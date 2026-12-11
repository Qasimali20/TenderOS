"""Bid Evaluation workflow (authority side, after the bid-opening transition).

The Bid Evaluation Agent reads the evidence in each opened bid and corroborates it against the published
requirements. Gates, facts, scores, price corrections and ranking are computed by deterministic code.
All bids are assessed against one approved rubric version. Nothing here awards or disqualifies.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import update

from app.agents import compliance, red_team
from app.agents.runtime import agent_task
from app.agents.state import WorkflowState, merge_summary
from app.db.enums import Severity
from app.db.models import BidAssessment, Evaluation, Organization, Tender
from app.db.session import session_scope
from app.llm import prompts
from app.services import compliance_service, evaluation_service, scoring_service, tender_service

AGENT = "Bid Evaluation Agent"


def check_bid_evidence(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "check_bid_evidence") as task, session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        rubric = evaluation_service.approved_rubric(db, tender)
        bids = evaluation_service.opened_bids(db, tender)
        if not bids:
            raise RuntimeError("No opened bids to evaluate")
        db.execute(update(Evaluation).where(Evaluation.tender_id == tender.id, Evaluation.is_current.is_(True))
                   .values(is_current=False))
        evaluation = Evaluation(tender_id=tender.id, rubric_id=rubric.id, tender_version_number=tender.current_version,
                                workflow_run_id=state["run_id"], results={"bids": [], "gate_decisions": {}})
        db.add(evaluation)
        db.flush()
        totals: dict[str, int] = {}
        for bid in bids:
            included = {e.id for e in evaluation_service.bid_evidence(db, bid)}
            counts = compliance.assess_requirements(
                db, task, tender=tender, supplier_id=bid.supplier_id, run_id=state["run_id"],
                perspective="authority", bid_id=bid.id, restrict_to=included,
                reason=f"Evaluation {evaluation.id}")
            for status, n in counts.items():
                totals[status] = totals.get(status, 0) + n
        task.finish(f"Checked the submitted evidence of {len(bids)} opened bid(s) against the published "
                    f"requirements (tender version {tender.current_version}, rubric {rubric.id})",
                    bids=len(bids), status_counts=totals, rubric_id=rubric.id)
        return {"evaluation_id": evaluation.id, **merge_summary(state, bids=len(bids))}


def eligibility_gates(state: WorkflowState) -> dict:
    with agent_task(state, "Eligibility Rule Engine", "eligibility_gates", kind="deterministic") as task, \
            session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        mandatory = {r.req_key for r in tender_service.requirements(db, tender) if r.mandatory and r.approved}
        gates = {}
        for bid in evaluation_service.opened_bids(db, tender):
            mappings = compliance_service.current_mappings(db, tender.id, bid.supplier_id, perspective="authority")
            result, detail = compliance_service.gate_result(mappings, mandatory)
            gates[bid.id] = {"gate_result": result.value, **detail}
        summary = ", ".join(f"{sum(g['gate_result'] == v for g in gates.values())} {v.replace('_', ' ')}"
                            for v in sorted({g["gate_result"] for g in gates.values()}))
        task.tool("gate_rules", "explicit document-stated shortfall => fails; missing/expired/unverified => pending "
                  "human verification; nothing is failed by inference")
        task.finish(f"Mandatory eligibility gates evaluated before scoring: {summary}", gates=gates)
        return merge_summary(state, gates={k: v["gate_result"] for k, v in gates.items()})


def score_bids(state: WorkflowState) -> dict:
    with agent_task(state, "Deterministic Scoring Engine", "score_bids", kind="deterministic") as task, \
            session_scope() as db:
        evaluation = db.get(Evaluation, state["evaluation_id"])
        tender = db.get(Tender, evaluation.tender_id)
        criteria = tender_service.criteria(db, evaluation.rubric_id)
        requirements = {r.req_key: r for r in tender_service.requirements(db, tender)}
        criterion_texts = {c.fact_key: c.description for c in criteria if c.fact_key}
        for bid in evaluation_service.opened_bids(db, tender):
            mappings = {m.req_key: m for m in compliance_service.current_mappings(
                db, tender.id, bid.supplier_id, perspective="authority")}
            item_statuses = {r.rule["item"]: mappings[k].status for k, r in requirements.items()
                             if r.rule.get("check") == "item_specification" and k in mappings}
            evidence = [{"id": e.id, "evidence_type": e.evidence_type, "attributes": e.attributes}
                        for e in evaluation_service.bid_evidence(db, bid)]
            facts = scoring_service.compute_facts(evidence, item_statuses=item_statuses, criterion_texts=criterion_texts)
            for criterion in criteria:
                fact: dict[str, Any] = facts.get(criterion.fact_key or "", {
                    "value": None, "basis": [], "detail": "This criterion has no machine-checkable fact.",
                    "uncertainty": "Must be scored by an evaluator."})
                value = fact["value"]
                # Unknown specification compliance is not the same as compliance: leave the score to a human.
                if criterion.fact_key == "noncompliant_items" and value == 0 and fact.get("unverified_items"):
                    value = None
                marks, band = scoring_service.score_criterion(criterion.weight, criterion.bands, value)
                linked = [mappings[k] for k in criterion.requirement_keys if k in mappings]
                refs = [r for m in linked for r in m.evidence_refs]
                corroboration = " ".join(m.rationale for m in linked)
                uncertainty = fact.get("uncertainty")
                if any(m.status not in ("compliant",) for m in linked):
                    states = ", ".join(sorted({m.status.replace("_", " ") for m in linked}))
                    uncertainty = " ".join(x for x in (uncertainty, f"Supporting evidence status: {states}.") if x)
                rationale = (f"{fact['detail']}. " + (
                    f"Published band applied: \"{band}\" = {marks:g} of {criterion.weight:g} marks. "
                    if marks is not None else "No score proposed: the deciding fact could not be established. ")
                    + (f"Evidence check: {corroboration}" if corroboration else ""))
                db.add(BidAssessment(
                    evaluation_id=evaluation.id, bid_id=bid.id, criterion_id=criterion.id, crit_key=criterion.crit_key,
                    proposed_score=marks, band_label=band, fact_value={k: v for k, v in fact.items() if k != "basis"},
                    rationale=rationale.strip(), evidence_refs=refs, uncertainty=uncertainty))
        db.flush()
        results = evaluation_service.recalculate(db, evaluation)
        corrections = sum(len(b["price_corrections"]) for b in results["bids"])
        task.tool("weighted_scoring", "total = sum(w_i * s_i) over the approved rubric; one rubric version for all bids",
                  rubric_id=evaluation.rubric_id)
        task.tool("financial_arithmetic", "ITB 27 arithmetic check on every price schedule", corrections=corrections)
        task.finish(
            "Scored " + "; ".join(f"{b['supplier_name'].split(' [')[0]}: {b['technical_total']:g}"
                                  + ("" if b["complete"] else " (incomplete)") for b in results["bids"])
            + f". {corrections} arithmetic correction(s) applied to price schedules.",
            bids=[{k: b[k] for k in ("bid_id", "technical_total", "complete", "evaluated_total", "rank", "qualified")}
                  for b in results["bids"]])
        return merge_summary(state, scored=len(results["bids"]))


def red_team_review(state: WorkflowState) -> dict:
    """Authority-side integrity review of the opened bids and of the evaluation itself."""
    with agent_task(state, red_team.AGENT, "red_team_review") as task, session_scope() as db:
        evaluation = db.get(Evaluation, state["evaluation_id"])
        tender = db.get(Tender, evaluation.tender_id)
        criteria = {c.id: c for c in tender_service.criteria(db, evaluation.rubric_id)}
        requirements = {r.req_key: r for r in tender_service.requirements(db, tender)}
        total = 0
        table: list[str] = []
        open_counts: dict[str, int] = {}
        for bid in evaluation_service.opened_bids(db, tender):
            name = db.get(Organization, bid.supplier_id).name
            evidence = {e.id: e for e in evaluation_service.bid_evidence(db, bid)}
            mappings = compliance_service.current_mappings(db, tender.id, bid.supplier_id, perspective="authority")
            findings = (red_team.price_findings(bid) + red_team.contract_contradictions(list(evidence.values()))
                        + red_team.mapping_findings(mappings, requirements, evidence)
                        + red_team.injection_findings(db, list(evidence.values())))
            if bid.tender_version_number != evaluation.tender_version_number:
                findings.append(red_team._finding(
                    Severity.HIGH, "version_mismatch",
                    f"This bid was prepared against tender version {bid.tender_version_number}, but the evaluation "
                    f"uses version {evaluation.tender_version_number}.",
                    "Confirm with the bidder whether the bid stands under the amended tender.", affected="bid"))
            # Equal treatment / rubric compliance: recompute every proposed score from the published bands.
            for a in evaluation_service.assessments(db, evaluation.id, bid.id):
                criterion = criteria.get(a.criterion_id)
                if criterion is None:
                    findings.append(red_team._finding(
                        Severity.CRITICAL, "rubric_deviation",
                        f"Assessment {a.crit_key} refers to a criterion that is not in the approved rubric.",
                        "Remove the assessment; only approved criteria may be scored.", affected="evaluation"))
                    continue
                value = a.fact_value.get("value")
                expected, _ = scoring_service.score_criterion(criterion.weight, criterion.bands, value)
                if a.proposed_score is not None and expected is not None and a.proposed_score != expected:
                    findings.append(red_team._finding(
                        Severity.CRITICAL, "rubric_deviation",
                        f"{a.crit_key}: proposed {a.proposed_score:g} but the published bands give {expected:g} "
                        f"for the recorded fact ({value}).", "Recalculate the score from the rubric.",
                        affected="evaluation"))
                table.append(f"{name} | {a.crit_key} {criterion.name} | fact={value} | band={a.band_label} | "
                             f"marks={a.proposed_score} | uncertainty={'yes' if a.uncertainty else 'no'}")
            for f in findings:
                f["description"] = f"{name.split(' [')[0]}: {f['description']}"
            open_counts[bid.id] = len(findings)
            total += red_team.store(db, findings, visibility_org_id=tender.authority_id, tender_id=tender.id,
                                    bid_id=bid.id, scope="evaluation", run_id=state["run_id"])
        task.tool("rule_detectors", "arithmetic, validity, legal entity, contradictions, instruction-like text, "
                  "score recomputation from published bands", findings=total)
        rubric_text = "\n".join(f"{c.crit_key} {c.name} (max {c.weight:g}): "
                                + "; ".join(f"{b['label']}={b['marks']:g}" for b in c.bands) for c in criteria.values())
        model = red_team._critique(
            prompts.CRITIQUE_EVAL_SYSTEM, prompts.CRITIQUE_EVAL_V,
            f"APPROVED RUBRIC:\n{rubric_text}\n\nPROPOSED ASSESSMENTS (bidder | criterion | fact | band | marks):\n"
            + "\n".join(table)[:9000], {c.crit_key for c in criteria.values()}, task, "evaluation")
        total += red_team.store(db, model, visibility_org_id=tender.authority_id, tender_id=tender.id, bid_id=None,
                                scope="evaluation", run_id=state["run_id"])
        results = dict(evaluation.results)
        results["bids"] = [{**b, "open_findings": open_counts.get(b["bid_id"], 0)} for b in results["bids"]]
        evaluation.results = results
        task.finish(f"{total} integrity finding(s) recorded for evaluator review; {len(model)} from model critique",
                    findings=total)
        return merge_summary(state, evaluation_findings=total)
