"""Amendment workflows.

amendment_analysis      amendment text -> proposed change set -> impact preview -> human gate
amendment_reassessment  (after human approval created the new version) impact graph -> affected checks only
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.agents import compliance
from app.agents.runtime import agent_task
from app.agents.state import WorkflowState, merge_summary, principal_of
from app.core import audit
from app.db.enums import AmendmentStatus, Severity
from app.db.models import Amendment, Approval, Bid, IntegrityFinding, Organization, Tender
from app.db.session import session_scope
from app.llm import prompts
from app.llm.structured_output import generate
from app.schemas.agents import AmendmentAnalysis
from app.services import amendment_service, document_service, evaluation_service, rules, tender_service
from app.services.text_utils import excerpt_on_page, parse_dates, similarity, word_diff

AGENT = "Tender Analysis Agent"


def extract_changes(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "extract_changes") as task, session_scope() as db:
        amendment = db.get(Amendment, state["amendment_id"])
        tender = db.get(Tender, amendment.tender_id)
        pages = document_service.pages_of(db, amendment.source_document_id)
        text = "\n\n".join(f"[Page {p.page_number}]\n{p.text}" for p in pages)[:14000]
        if len(text.strip()) < 40:
            raise RuntimeError("No text could be extracted from the amendment document")
        requirements = [r for r in tender_service.requirements(db, tender) if r.approved]
        register = "\n".join(f"{r.req_key} [{r.requirement_type}{', mandatory' if r.mandatory else ''}] "
                             f"{r.source_excerpt[:240]}" for r in requirements)
        analysis, meta = generate(
            AmendmentAnalysis, system=prompts.AMENDMENT_SYSTEM, prompt_version=prompts.AMENDMENT_V, tier="reasoning",
            max_tokens=3000,
            user=f"TENDER: {tender.title} ({tender.reference_number}). Current submission deadline: "
                 f"{tender.deadline:%A, %B %d, %Y %I:%M %p}.\n\n<current_requirements>\n{register[:16000]}\n"
                 f"</current_requirements>\n\n<amendment_text>\n{text}\n</amendment_text>")
        task.note_llm(meta)
        injections = [hit for p in pages for hit in rules.find_injections(p.text)] + [
            s for s in analysis.suspicious_instructions if any(excerpt_on_page(s, p.text)[0] for p in pages)]
        for hit in dict.fromkeys(injections):
            db.add(IntegrityFinding(
                visibility_org_id=tender.authority_id, tender_id=tender.id, scope="tender_document",
                severity=Severity.HIGH.value, category="prompt_injection",
                affected_object=f"document:{amendment.source_document_id}",
                description="Text in the amendment attempts to instruct an AI system. It was treated as data.",
                evidence_refs=[{"document_id": amendment.source_document_id, "page": 1, "excerpt": hit[:300]}],
                recommended_action="Verify the provenance of the amendment document.", detector="rule+model",
                workflow_run_id=state["run_id"]))
        amendment.change_set = {"proposed": [c.model_dump() for c in analysis.changes], "model": meta.model,
                                "inference_mode": meta.mode, "prompt_version": meta.prompt_version}
        kinds = ", ".join(f"{sum(c.change_type == k for c in analysis.changes)} {k}"
                          for k in ("modified", "added", "removed", "deadline")
                          if any(c.change_type == k for c in analysis.changes))
        task.finish(f"The amendment states {len(analysis.changes)} change(s): {kinds or 'none'}",
                    changes=len(analysis.changes), suspicious_instructions=len(set(injections)))
        return merge_summary(state, proposed_changes=len(analysis.changes))


def validate_change_set(state: WorkflowState) -> dict:
    """Deterministic checks on the model's proposal: citations, requirement matching, text diff, rule mining."""
    with agent_task(state, "Change Set Validator", "validate_change_set", kind="deterministic") as task, \
            session_scope() as db:
        amendment = db.get(Amendment, state["amendment_id"])
        tender = db.get(Tender, amendment.tender_id)
        pages = document_service.pages_of(db, amendment.source_document_id)
        by_key = {r.req_key: r for r in tender_service.requirements(db, tender) if r.approved}
        changes: list[dict[str, Any]] = []
        warnings: list[str] = []
        new_deadline = None
        for index, raw in enumerate(amendment.change_set.get("proposed", []), start=1):
            change = dict(raw, id=f"CHG-{index}")
            page = next((p.page_number for p in pages if excerpt_on_page(change["amendment_excerpt"], p.text)[0]), None)
            change["amendment_page"], change["citation_verified"] = page or 1, page is not None
            if page is None:
                warnings.append(f"{change['id']}: the cited amendment text was not found verbatim; review manually.")
            req = by_key.get(change.get("req_key") or "")
            kind = change["change_type"]
            if kind in ("modified", "removed") and req is None:
                # The model named a requirement that does not exist: fall back to the closest wording match.
                scored = sorted(((similarity(r.source_excerpt, change.get("old_text") or ""), r)
                                 for r in by_key.values()), key=lambda x: x[0], reverse=True)
                if scored and scored[0][0] >= 0.6:
                    req = scored[0][1]
                    change["req_key"] = req.req_key
                else:
                    warnings.append(f"{change['id']}: no matching requirement found; treated as a new requirement.")
                    kind = change["change_type"] = "added"
            if kind == "modified":
                change["old_text"] = req.source_excerpt
                change["match_confidence"] = similarity(req.source_excerpt, raw.get("old_text") or req.source_excerpt)
                change["new_text"] = change.get("new_text") or req.source_excerpt
                change["diff"] = word_diff(req.source_excerpt, change["new_text"])
                change["rule_before"] = req.rule
                change["rule_after"] = amendment_service.remine_rule(
                    change["new_text"], req.rule, req.requirement_type, change.get("evidence_types") or [])
                change["requirement_type"], change["mandatory"] = req.requirement_type, req.mandatory
                if change["match_confidence"] < 0.6:
                    warnings.append(f"{change['id']}: weak match to {req.req_key} "
                                    f"({change['match_confidence']:.0%}); confirm the target requirement.")
            elif kind == "removed":
                change["old_text"], change["diff"] = req.source_excerpt, word_diff(req.source_excerpt, "")
            elif kind == "added":
                change["req_key"] = None
                change["diff"] = word_diff("", change.get("new_text") or "")
                change["rule_after"] = rules.mine_rule(
                    change.get("new_text") or "", requirement_type=change.get("requirement_type") or "eligibility",
                    evidence_types=change.get("evidence_types") or [])
            elif kind == "deadline":
                later = [d for d in parse_dates(change.get("new_text") or change["amendment_excerpt"])
                         if tender.deadline is None or d != tender.deadline]
                if later:
                    new_deadline = min(later)
                    change["new_deadline"] = new_deadline.isoformat()
                    change["old_deadline"] = tender.deadline.isoformat() if tender.deadline else None
                    deadline_req = next((r for r in by_key.values() if r.rule.get("check") == "submission_deadline"), None)
                    change["req_key"] = deadline_req.req_key if deadline_req else None
                    change["diff"] = word_diff(change.get("old_text") or "", change.get("new_text") or "")
                else:
                    warnings.append(f"{change['id']}: a deadline change was reported but no new date could be parsed.")
                    continue
            changes.append(change)
        summary = "; ".join(c["semantic_impact"] for c in changes)[:900]
        amendment.change_set = {**{k: v for k, v in amendment.change_set.items() if k != "proposed"},
                                "changes": changes, "warnings": warnings, "summary": summary,
                                "new_deadline": new_deadline.isoformat() if new_deadline else None}
        verified = sum(c["citation_verified"] for c in changes)
        task.tool("text_diff", "word-level diff of old and new requirement wording")
        task.tool("rule_miner", "thresholds and dates re-mined from the amended wording by pattern")
        message = (f"{len(changes)} change(s) validated; {verified} cited verbatim in the amendment; "
                   f"{len(warnings)} warning(s)")
        (task.escalate if warnings else task.finish)(message, changes=len(changes), warnings=warnings)
        return merge_summary(state, changes=len(changes), warnings=len(warnings))


def preview_impact(state: WorkflowState) -> dict:
    with agent_task(state, "Impact Graph", "preview_impact", kind="deterministic") as task, session_scope() as db:
        amendment = db.get(Amendment, state["amendment_id"])
        tender = db.get(Tender, amendment.tender_id)
        preview = amendment_service.impact_preview(db, tender, amendment.change_set)
        amendment.impact = {"preview": preview}
        task.tool("impact_graph", "requirements -> compliance results -> bids; requirements -> criteria -> assessments")
        task.finish(
            f"If approved: {len(preview['affected_requirement_keys'])} requirement(s) change"
            + (", the deadline moves" if preview["deadline_changed"] else "")
            + f"; {preview['supplier_assessments_to_recheck']} supplier compliance result(s) in "
            f"{preview['supplier_workspaces_with_assessments']} workspace(s) need rechecking; "
            + ("the current evaluation becomes stale" if preview["evaluation_will_be_marked_stale"]
               else "no evaluation exists yet"), **preview)
        return merge_summary(state, impact_preview=preview)


def request_decision(state: WorkflowState) -> dict:
    with agent_task(state, "Audit and Decision Agent", "request_human_approval", kind="human_gate") as task, \
            session_scope() as db:
        amendment = db.get(Amendment, state["amendment_id"])
        tender = db.get(Tender, amendment.tender_id)
        amendment.status = AmendmentStatus.ANALYZED.value
        if not db.scalars(select(Approval).where(Approval.object_id == amendment.id,
                                                 Approval.decision == "pending")).first():
            db.add(Approval(object_type="amendment", object_id=amendment.id, organization_id=tender.authority_id,
                            gate="approve_amendment", requested_by="Audit and Decision Agent"))
        audit.record(db, principal_of(state), "TENDER_AMENDMENT_ANALYZED", "amendment", amendment.id,
                     workflow_run_id=state["run_id"],
                     metadata={"tender_id": tender.id, "changes": len(amendment.change_set.get("changes", [])),
                               "warnings": amendment.change_set.get("warnings", [])})
        task.finish("Proposed change set is ready. Nothing has changed yet: an authorised person must approve or "
                    "reject it before a new tender version is created.")
        return {"awaiting_human": "approve_amendment"}


# --------------------------------------------------------------------------- after approval
def propagate_impact(state: WorkflowState) -> dict:
    with agent_task(state, "Impact Graph", "propagate_impact", kind="deterministic") as task, session_scope() as db:
        amendment = db.get(Amendment, state["amendment_id"])
        impact = amendment_service.propagate(db, amendment)
        amendment.impact = {**amendment.impact, "propagation": impact}
        task.tool("impact_graph", "traversed version -> requirements -> compliance results / criteria -> assessments")
        task.finish(
            f"Version {amendment.resulting_version} is in force. {impact['carried_forward']} unchanged result(s) "
            f"carried forward without recomputation; {sum(len(j['req_keys']) for j in impact['jobs'])} affected "
            f"check(s) queued in {len(impact['jobs'])} workspace(s); {impact['bids_marked_stale']} bid(s) and "
            f"{impact['assessments_marked_stale']} assessment(s) marked stale; previous results preserved.",
            **{k: v for k, v in impact.items() if k not in ("jobs", "before")},
            reassessment_jobs=len(impact["jobs"]))
        return merge_summary(state, reassessment_jobs=len(impact["jobs"]))


def reassess_affected(state: WorkflowState) -> dict:
    """Re-run only the affected compliance checks. Supplier-side results stay private to each supplier; the
    authority-side results cover opened bids only and read nothing beyond the lodged bid package."""
    with agent_task(state, compliance.AGENT, "reassess_affected") as task, session_scope() as db:
        amendment = db.get(Amendment, state["amendment_id"])
        tender = db.get(Tender, amendment.tender_id)
        impact = amendment.impact["propagation"]
        reason = f"Reassessed after amendment {amendment.id} (tender version {amendment.resulting_version})"
        transitions: dict[str, int] = {}
        authority_view: list[dict[str, Any]] = []
        checks = 0
        for job in impact["jobs"]:
            keys = set(job["req_keys"])
            if not keys:
                continue
            restrict = None
            if job["perspective"] == "authority":
                bid = db.get(Bid, job["bid_id"])
                restrict = {e.id for e in evaluation_service.bid_evidence(db, bid)}
            compliance.assess_requirements(
                db, task, tender=tender, supplier_id=job["supplier_id"], run_id=state["run_id"], req_keys=keys,
                reason=reason, perspective=job["perspective"], bid_id=job["bid_id"], restrict_to=restrict)
            db.flush()
            checks += len(keys)
            changed = amendment_service.supplier_transitions(db, tender, job["supplier_id"], job["perspective"])
            if job["perspective"] == "supplier":
                for row in changed:
                    label = f"{row['before']} -> {row['after']}"
                    transitions[label] = transitions.get(label, 0) + 1
            else:
                authority_view.append({"bid_id": job["bid_id"],
                                       "supplier_name": db.get(Organization, job["supplier_id"]).name,
                                       "changes": changed})
        amendment.impact = {**amendment.impact, "reassessment": {
            "checks_rerun": checks, "supplier_status_transitions": transitions, "opened_bids": authority_view}}
        task.finish(f"Re-ran {checks} affected compliance check(s). Status changes across supplier workspaces: "
                    + (", ".join(f"{n} x {k.replace('_', ' ')}" for k, n in sorted(transitions.items())) or "none"),
                    checks_rerun=checks, supplier_status_transitions=transitions)
        return merge_summary(state, checks_rerun=checks)


def impact_report(state: WorkflowState) -> dict:
    with agent_task(state, "Audit and Decision Agent", "impact_report") as task, session_scope() as db:
        amendment = db.get(Amendment, state["amendment_id"])
        tender = db.get(Tender, amendment.tender_id)
        propagation, reassessment = amendment.impact["propagation"], amendment.impact["reassessment"]
        suppliers = sorted({j["supplier_id"] for j in propagation["jobs"]})
        audit.record(db, principal_of(state), "TENDER_AMENDMENT_REASSESSED", "tender", tender.id,
                     workflow_run_id=state["run_id"], visible_to=suppliers,
                     metadata={"amendment_id": amendment.id, "new_version": amendment.resulting_version,
                               "affected_requirement_keys": propagation["affected_requirement_keys"],
                               "checks_rerun": reassessment["checks_rerun"],
                               "results_carried_forward": propagation["carried_forward"],
                               "bids_marked_stale": propagation["bids_marked_stale"],
                               "evaluation_marked_stale": propagation["evaluation_marked_stale"],
                               "assessments_marked_stale": propagation["assessments_marked_stale"]})
        follow_up = []
        if propagation["evaluation_marked_stale"]:
            follow_up.append("re-run the evaluation against the new version")
        if tender_service.rubric(db, tender) and tender_service.rubric(db, tender).status != "approved":
            follow_up.append("re-approve the rubric")
        task.finish(f"Amendment {amendment.id} propagated to version {amendment.resulting_version}. Earlier results "
                    "remain available in version history. " + (
                        "Human follow-up: " + "; ".join(follow_up) + "." if follow_up else "No further action queued."),
                    follow_up=follow_up)
        return merge_summary(state, follow_up=follow_up)
