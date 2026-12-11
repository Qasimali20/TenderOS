"""Amendment propagation: immutable versioning, change application and the impact graph.

    tender version -> requirements -> supplier compliance results -> bid drafts
                                   -> evaluation criteria -> bid assessments -> evaluation

Nothing is overwritten. A new TenderVersion and new requirement rows are created; superseded compliance
results and stale assessments stay queryable with their original version number.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.auth import Principal
from app.db.base import utcnow
from app.db.enums import AmendmentStatus, BidStatus, ExtractionStatus, RubricStatus
from app.db.models import (
    Amendment,
    Approval,
    Bid,
    BidAssessment,
    Document,
    Evaluation,
    EvaluationCriterion,
    EvaluationRubric,
    EvidenceMapping,
    Notification,
    Tender,
    TenderRequirement,
    TenderVersion,
)
from app.services import rules, tender_service

VALIDITY_CHECK = "validity_on_deadline"


def create(db: Session, principal: Principal, tender: Tender, document: Document, title: str) -> Amendment:
    open_amendment = db.scalars(select(Amendment).where(
        Amendment.tender_id == tender.id,
        Amendment.status.in_((AmendmentStatus.UPLOADED.value, AmendmentStatus.ANALYZED.value)))).first()
    if open_amendment:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Amendment {open_amendment.id} is still awaiting a decision; decide it first")
    amendment = Amendment(tender_id=tender.id, source_document_id=document.id, title=title,
                          base_version=tender.current_version, provenance=document.provenance,
                          uploaded_by=principal.user_id)
    db.add(amendment)
    db.flush()
    audit.record(db, principal, "TENDER_AMENDMENT_UPLOADED", "amendment", amendment.id,
                 metadata={"tender_id": tender.id, "base_version": tender.current_version,
                           "document_id": document.id, "provenance": document.provenance})
    return amendment


def affected_keys(change_set: dict[str, Any]) -> set[str]:
    return {c["req_key"] for c in change_set.get("changes", [])
            if c.get("req_key") and c["change_type"] in ("modified", "removed", "added")}


def impact_preview(db: Session, tender: Tender, change_set: dict[str, Any]) -> dict[str, Any]:
    """Traverse the impact graph for a proposed change set (counts only: no supplier identities)."""
    keys = affected_keys(change_set)
    deadline_changed = bool(change_set.get("new_deadline"))
    mappings = list(db.scalars(select(EvidenceMapping).where(
        EvidenceMapping.tender_id == tender.id, EvidenceMapping.is_current.is_(True),
        EvidenceMapping.perspective == "supplier")))
    hit = [m for m in mappings if m.req_key in keys
           or (deadline_changed and any(c["name"] == VALIDITY_CHECK for c in m.checks))]
    suppliers = {m.supplier_id for m in mappings}
    rubric = tender_service.rubric(db, tender)
    criteria = [c for c in tender_service.criteria(db, rubric.id)] if rubric else []
    affected_criteria = [c for c in criteria if set(c.requirement_keys) & keys]
    evaluation = db.scalars(select(Evaluation).where(Evaluation.tender_id == tender.id,
                                                     Evaluation.is_current.is_(True))).first()
    bids = list(db.scalars(select(Bid).where(Bid.tender_id == tender.id)))
    return {
        "affected_requirement_keys": sorted(keys),
        "deadline_changed": deadline_changed,
        "supplier_workspaces_with_assessments": len(suppliers),
        "supplier_assessments_to_recheck": len(hit),
        "bids_in_preparation": sum(b.status in (BidStatus.DRAFT.value, BidStatus.APPROVED.value) for b in bids),
        "bids_lodged_or_opened": sum(b.status not in (BidStatus.DRAFT.value, BidStatus.APPROVED.value) for b in bids),
        "evaluation_criteria_affected": [c.crit_key for c in affected_criteria],
        "rubric_requires_reapproval": bool(affected_criteria),
        "current_evaluation": evaluation.id if evaluation else None,
        "evaluation_will_be_marked_stale": bool(evaluation),
    }


def reject(db: Session, principal: Principal, amendment: Amendment, note: str | None) -> Amendment:
    if amendment.status != AmendmentStatus.ANALYZED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Amendment is {amendment.status}")
    amendment.status, amendment.decided_by, amendment.decided_at = AmendmentStatus.REJECTED.value, principal.user_id, utcnow()
    _close_approval(db, principal, amendment, "rejected", note)
    audit.record(db, principal, "TENDER_AMENDMENT_REJECTED", "tender", amendment.tender_id,
                 metadata={"amendment_id": amendment.id, "note": note})
    return amendment


def _close_approval(db: Session, principal: Principal, amendment: Amendment, decision: str, note: str | None) -> None:
    rows = db.scalars(select(Approval).where(Approval.object_id == amendment.id,
                                             Approval.decision == "pending")).all()
    if not rows:
        rows = [Approval(object_type="amendment", object_id=amendment.id, gate="approve_amendment",
                         organization_id=principal.organization_id, requested_by="system")]
        db.add_all(rows)
    for row in rows:
        row.decision, row.approved_by, row.timestamp, row.note = decision, principal.user_id, utcnow(), note


def approve_and_apply(db: Session, principal: Principal, amendment: Amendment, note: str | None) -> TenderVersion:
    """Human approval of the change set creates the next immutable tender version."""
    if amendment.status != AmendmentStatus.ANALYZED.value:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Amendment is {amendment.status}; it must be analysed and awaiting a decision")
    tender = db.get(Tender, amendment.tender_id)
    if tender.current_version != amendment.base_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "The tender has changed since this amendment was analysed")
    changes = amendment.change_set.get("changes", [])
    if not changes and not amendment.change_set.get("new_deadline"):
        raise HTTPException(status.HTTP_409_CONFLICT, "The change set is empty; nothing to apply")
    previous = tender_service.version(db, tender)
    old_rows = tender_service.requirements(db, tender)
    now = utcnow()
    new_deadline = (datetime.fromisoformat(amendment.change_set["new_deadline"])
                    if amendment.change_set.get("new_deadline") else previous.deadline)
    version = TenderVersion(
        tender_id=tender.id, version_number=previous.version_number + 1,
        source_document_ids=[*previous.source_document_ids, amendment.source_document_id],
        amendment_id=amendment.id, deadline=new_deadline, status="approved", approved_at=now,
        approved_by=principal.user_id, effective_at=now,
        change_summary=amendment.change_set.get("summary", amendment.title))
    db.add(version)
    db.flush()

    by_key = {c["req_key"]: c for c in changes if c.get("req_key") and c["change_type"] in ("modified", "removed")}
    deadline_change = next((c for c in changes if c["change_type"] == "deadline"), None)
    for old in old_rows:
        change = by_key.get(old.req_key)
        if deadline_change and old.req_key == deadline_change.get("req_key") and change is None:
            change = {**deadline_change, "change_type": "modified", "rule_after": {
                **old.rule, "value": new_deadline.isoformat() if new_deadline else old.rule.get("value")}}
        row = TenderRequirement(
            tender_id=tender.id, tender_version_id=version.id, req_key=old.req_key, description=old.description,
            source_excerpt=old.source_excerpt, requirement_type=old.requirement_type, mandatory=old.mandatory,
            rule=old.rule, source_document_id=old.source_document_id, page_number=old.page_number,
            section=old.section, extraction_status=old.extraction_status, review_note=old.review_note,
            approved=old.approved, change_type="unchanged", previous_requirement_id=old.id)
        if change and change["change_type"] == "removed":
            row.change_type, row.approved = "removed", False
            row.review_note = f"Removed by amendment {amendment.id}."
        elif change:
            row.change_type = "modified"
            row.description = change.get("new_description") or old.description
            row.source_excerpt = change.get("new_text") or old.source_excerpt
            row.rule = change.get("rule_after") or old.rule
            row.source_document_id = amendment.source_document_id
            row.page_number = change.get("amendment_page") or 1
            row.section = "Amendment"
            row.extraction_status = (ExtractionStatus.VERIFIED_CITATION.value if change.get("citation_verified")
                                     else ExtractionStatus.NEEDS_REVIEW.value)
            row.review_note = None
        db.add(row)
    next_number = max((int(r.req_key.split("-")[1]) for r in old_rows), default=0) + 1
    for change in (c for c in changes if c["change_type"] == "added"):
        change["req_key"] = f"REQ-{next_number:03d}"
        next_number += 1
        db.add(TenderRequirement(
            tender_id=tender.id, tender_version_id=version.id, req_key=change["req_key"],
            description=change.get("new_description") or change.get("new_text") or "",
            source_excerpt=change.get("new_text") or "", requirement_type=change.get("requirement_type") or "eligibility",
            mandatory=bool(change.get("mandatory", True)), rule=change.get("rule_after") or {"evidence_types": []},
            source_document_id=amendment.source_document_id, page_number=change.get("amendment_page") or 1,
            section="Amendment", approved=True, change_type="added",
            extraction_status=(ExtractionStatus.VERIFIED_CITATION.value if change.get("citation_verified")
                               else ExtractionStatus.NEEDS_REVIEW.value)))

    # Rubric: carried forward unchanged unless a linked requirement changed, in which case it needs re-approval.
    old_rubric = tender_service.rubric(db, tender)
    rubric_reapproval = False
    if old_rubric:
        criteria = tender_service.criteria(db, old_rubric.id)
        rubric_reapproval = any(set(c.requirement_keys) & set(by_key) for c in criteria)
        new_rubric = EvaluationRubric(
            tender_id=tender.id, tender_version_id=version.id, version=old_rubric.version + 1,
            status=RubricStatus.DRAFT.value if rubric_reapproval else old_rubric.status,
            selection_method=old_rubric.selection_method, technical_total=old_rubric.technical_total,
            pass_mark=old_rubric.pass_mark, financial_formula=old_rubric.financial_formula,
            approved_by=None if rubric_reapproval else old_rubric.approved_by,
            approved_at=None if rubric_reapproval else old_rubric.approved_at,
            source_note=(f"Carried forward from rubric version {old_rubric.version} for tender version "
                         f"{version.version_number}. " + ("A linked requirement changed: re-approval required."
                                                         if rubric_reapproval else "Criteria unchanged by the amendment.")))
        db.add(new_rubric)
        db.flush()
        for c in criteria:
            db.add(EvaluationCriterion(
                rubric_id=new_rubric.id, crit_key=c.crit_key, name=c.name, description=c.description, weight=c.weight,
                scoring_method=c.scoring_method, bands=c.bands, fact_key=c.fact_key, mandatory_gate=c.mandatory_gate,
                requirement_keys=c.requirement_keys, source_document_id=c.source_document_id,
                page_number=c.page_number, source_excerpt=c.source_excerpt, position=c.position))
        old_rubric.status = RubricStatus.SUPERSEDED.value if rubric_reapproval else old_rubric.status

    previous.status = "superseded"
    tender.current_version = version.version_number
    tender.deadline = new_deadline
    amendment.change_set = {**amendment.change_set, "changes": changes}
    amendment.status, amendment.resulting_version = AmendmentStatus.APPROVED.value, version.version_number
    amendment.decided_by, amendment.decided_at = principal.user_id, now
    _close_approval(db, principal, amendment, "approved", note)
    audit.record(db, principal, "TENDER_AMENDMENT_APPROVED", "tender", tender.id, metadata={
        "previous_version": previous.version_number, "new_version": version.version_number,
        "amendment_id": amendment.id, "changes": len(changes), "deadline_before": str(previous.deadline),
        "deadline_after": str(new_deadline), "rubric_requires_reapproval": rubric_reapproval, "note": note})
    db.flush()
    return version


def propagate(db: Session, amendment: Amendment) -> dict[str, Any]:
    """Walk the impact graph after a version change. Returns what must be re-run, and records what went stale."""
    tender = db.get(Tender, amendment.tender_id)
    version_number = amendment.resulting_version
    keys = affected_keys(amendment.change_set)
    deadline_changed = bool(amendment.change_set.get("new_deadline"))
    new_rows = {r.req_key: r for r in tender_service.requirements(db, tender)}
    reason = f"Tender amended to version {version_number} ({amendment.id})"

    jobs: dict[tuple[str, str, str | None], set[str]] = {}  # (supplier, perspective, bid) -> keys to reassess
    before: dict[tuple[str, str], dict[str, str]] = {}
    carried = 0
    for m in db.scalars(select(EvidenceMapping).where(EvidenceMapping.tender_id == tender.id,
                                                      EvidenceMapping.is_current.is_(True))):
        target = (m.supplier_id, m.perspective, m.bid_id)
        jobs.setdefault(target, set())
        new_req = new_rows.get(m.req_key)
        m.is_current, m.superseded_reason = False, reason
        date_sensitive = deadline_changed and any(c["name"] == VALIDITY_CHECK for c in m.checks)
        if new_req is None or not new_req.approved:
            continue  # requirement removed
        if m.req_key in keys or date_sensitive:
            jobs[target].add(m.req_key)
            before.setdefault((m.supplier_id, m.perspective), {})[m.req_key] = m.status
            continue
        # Unchanged requirement: carry the result forward to the new version without recomputing it.
        db.add(EvidenceMapping(
            tender_id=tender.id, tender_version_number=version_number, requirement_id=new_req.id, req_key=m.req_key,
            supplier_id=m.supplier_id, perspective=m.perspective, bid_id=m.bid_id,
            supplier_evidence_ids=m.supplier_evidence_ids, evidence_refs=m.evidence_refs, status=m.status,
            rationale=m.rationale, checks=m.checks, missing_information=m.missing_information,
            next_action=m.next_action, review_required=m.review_required, workflow_run_id=m.workflow_run_id,
            inference_mode=m.inference_mode))
        carried += 1
    added = {c["req_key"] for c in amendment.change_set.get("changes", []) if c["change_type"] == "added"}
    for target in jobs:
        jobs[target] |= added
        for key in added:
            before.setdefault((target[0], target[1]), {})[key] = "not_required_before"

    bids_stale = 0
    for bid in db.scalars(select(Bid).where(Bid.tender_id == tender.id)):
        bid.stale_reason = (f"Prepared against tender version {bid.tender_version_number}; the tender was amended to "
                            f"version {version_number}. Review the changes and update the bid.")
        if bid.status == BidStatus.APPROVED.value:
            bid.status = BidStatus.DRAFT.value  # approval lapses; a lodged or opened bid is never modified
        bids_stale += 1
        db.add(Notification(organization_id=bid.supplier_id, tender_id=tender.id, kind="tender_amended",
                            message=f"{tender.title} ({tender.reference_number}) was amended to version "
                                    f"{version_number}: {amendment.change_set.get('summary', amendment.title)}"))

    stale_assessments = 0
    evaluation = db.scalars(select(Evaluation).where(Evaluation.tender_id == tender.id,
                                                     Evaluation.is_current.is_(True))).first()
    if evaluation:
        evaluation.status = "stale"
        evaluation.stale_reason = f"{reason}: eligibility and any affected criteria must be re-evaluated."
        rubric = db.get(EvaluationRubric, evaluation.rubric_id)
        affected_criteria = {c.id for c in tender_service.criteria(db, rubric.id) if set(c.requirement_keys) & keys}
        for a in db.scalars(select(BidAssessment).where(BidAssessment.evaluation_id == evaluation.id)):
            if a.criterion_id in affected_criteria:
                a.status = "stale"
                stale_assessments += 1
    db.flush()
    return {
        "jobs": [{"supplier_id": s, "perspective": p, "bid_id": b, "req_keys": sorted(k)}
                 for (s, p, b), k in jobs.items()],
        "before": {f"{s}|{p}": v for (s, p), v in before.items()},
        "carried_forward": carried, "bids_marked_stale": bids_stale,
        "evaluation_marked_stale": evaluation.id if evaluation else None,
        "assessments_marked_stale": stale_assessments,
        "affected_requirement_keys": sorted(keys | added), "deadline_changed": deadline_changed,
    }


def supplier_transitions(db: Session, tender: Tender, supplier_id: str, perspective: str = "supplier") -> list[dict[str, Any]]:
    """Before/after status per requirement across the last version change, for ONE supplier."""
    if tender.current_version < 2:
        return []
    rows = list(db.scalars(select(EvidenceMapping).where(
        EvidenceMapping.tender_id == tender.id, EvidenceMapping.supplier_id == supplier_id,
        EvidenceMapping.perspective == perspective,
        EvidenceMapping.tender_version_number.in_((tender.current_version - 1, tender.current_version)),
    ).order_by(EvidenceMapping.created_at)))
    previous = {m.req_key: m for m in rows if m.tender_version_number == tender.current_version - 1}
    current = {m.req_key: m for m in rows if m.tender_version_number == tender.current_version and m.is_current}
    out = []
    for key in sorted(set(previous) | set(current)):
        old, new = previous.get(key), current.get(key)
        if (old.status if old else None) != (new.status if new else None):
            out.append({"req_key": key, "before": old.status if old else "not_required_before",
                        "after": new.status if new else "removed", "rationale": new.rationale if new else "",
                        "previous_rationale": old.rationale if old else ""})
    return out


def remine_rule(new_text: str, base_rule: dict[str, Any], requirement_type: str, evidence_types: list[str]) -> dict[str, Any]:
    """Machine-checkable rule for amended wording: thresholds are re-mined from the new text by pattern."""
    mined = rules.mine_rule(new_text, requirement_type=requirement_type,
                            evidence_types=evidence_types or base_rule.get("evidence_types", []))
    merged = {**base_rule, **mined}
    merged["evidence_types"] = mined["evidence_types"] or base_rule.get("evidence_types", [])
    return merged
