"""Response serializers. Each function decides exactly which fields leave the API for a given object, so
private columns cannot leak by accident."""
from __future__ import annotations

from typing import Any

from app.db.models import (
    AgentTask,
    Amendment,
    AuditEvent,
    Bid,
    BidAssessment,
    Document,
    EvaluationCriterion,
    EvaluationRubric,
    EvidenceMapping,
    IntegrityFinding,
    OpportunityMatch,
    SupplierEvidence,
    SupplierProfile,
    Tender,
    TenderRequirement,
    TenderVersion,
    WorkflowRun,
)


def iso(value) -> str | None:
    return value.isoformat() if value else None


def tender(t: Tender) -> dict[str, Any]:
    return {
        "id": t.id, "reference_number": t.reference_number, "title": t.title, "buyer_name": t.buyer_name,
        "category": t.category, "location": t.location, "procedure": t.procedure, "status": t.status,
        "published_date": iso(t.published_date), "deadline": iso(t.deadline), "estimated_value": t.estimated_value,
        "bid_security": t.bid_security, "description": t.description, "current_version": t.current_version,
        "provenance": t.provenance, "source_name": t.source_name, "source_url": t.source_url,
        "source_ref": t.source_ref, "retrieved_at": iso(t.retrieved_at), "extraction_warnings": t.extraction_warnings,
        "bids_opened_at": iso(t.bids_opened_at),
    }


def version(v: TenderVersion) -> dict[str, Any]:
    return {"id": v.id, "version_number": v.version_number, "status": v.status, "deadline": iso(v.deadline),
            "change_summary": v.change_summary, "amendment_id": v.amendment_id, "approved_at": iso(v.approved_at),
            "approved_by": v.approved_by, "effective_at": iso(v.effective_at),
            "source_document_ids": v.source_document_ids}


def document(d: Document) -> dict[str, Any]:
    return {"id": d.id, "filename": d.original_filename, "mime_type": d.mime_type, "size_bytes": d.size_bytes,
            "sha256": d.sha256, "classification": d.classification, "provenance": d.provenance,
            "source_url": d.source_url, "retrieved_at": iso(d.retrieved_at), "page_count": d.page_count,
            "processing_status": d.processing_status, "processing_note": d.processing_note,
            "uploaded_at": iso(d.created_at)}


def requirement(r: TenderRequirement) -> dict[str, Any]:
    return {"id": r.id, "req_key": r.req_key, "description": r.description, "source_excerpt": r.source_excerpt,
            "requirement_type": r.requirement_type, "mandatory": r.mandatory,
            "rule": {k: v for k, v in r.rule.items() if k != "specification"},
            "specification": r.rule.get("specification"), "source_document_id": r.source_document_id,
            "page_number": r.page_number, "section": r.section, "extraction_status": r.extraction_status,
            "review_note": r.review_note, "approved": r.approved, "change_type": r.change_type}


def criterion(c: EvaluationCriterion) -> dict[str, Any]:
    return {"id": c.id, "crit_key": c.crit_key, "name": c.name, "description": c.description, "weight": c.weight,
            "scoring_method": c.scoring_method, "bands": c.bands, "fact_key": c.fact_key,
            "mandatory_gate": c.mandatory_gate, "requirement_keys": c.requirement_keys,
            "source_document_id": c.source_document_id, "page_number": c.page_number,
            "source_excerpt": c.source_excerpt}


def rubric(r: EvaluationRubric, criteria: list[EvaluationCriterion], problems: list[str]) -> dict[str, Any]:
    return {"id": r.id, "version": r.version, "status": r.status, "selection_method": r.selection_method,
            "technical_total": r.technical_total, "pass_mark": r.pass_mark, "financial_formula": r.financial_formula,
            "source_note": r.source_note, "approved_by": r.approved_by, "approved_at": iso(r.approved_at),
            "criteria": [criterion(c) for c in criteria], "problems": problems}


def profile(p: SupplierProfile) -> dict[str, Any]:
    return {"organization_id": p.organization_id, "legal_name": p.legal_name, "summary": p.summary,
            "categories": p.categories, "capabilities": p.capabilities, "locations": p.locations,
            "registrations": p.registrations, "updated_at": iso(p.updated_at)}


def evidence(e: SupplierEvidence) -> dict[str, Any]:
    return {"id": e.id, "document_id": e.document_id, "evidence_type": e.evidence_type, "title": e.title,
            "issuer": e.issuer, "issued_to": e.issued_to, "issue_date": iso(e.issue_date),
            "expiry_date": iso(e.expiry_date), "verification_status": e.verification_status,
            "attributes": e.attributes, "page": int(e.attributes.get("page_start") or 1)}


def mapping(m: EvidenceMapping) -> dict[str, Any]:
    return {"id": m.id, "req_key": m.req_key, "requirement_id": m.requirement_id,
            "tender_version_number": m.tender_version_number, "status": m.status, "rationale": m.rationale,
            "checks": m.checks, "evidence_refs": m.evidence_refs, "missing_information": m.missing_information,
            "next_action": m.next_action, "review_required": m.review_required, "is_current": m.is_current,
            "superseded_reason": m.superseded_reason, "inference_mode": m.inference_mode,
            "workflow_run_id": m.workflow_run_id, "created_at": iso(m.created_at)}


def finding(f: IntegrityFinding) -> dict[str, Any]:
    return {"id": f.id, "severity": f.severity, "category": f.category, "scope": f.scope, "bid_id": f.bid_id,
            "affected_object": f.affected_object, "req_key": f.req_key, "description": f.description,
            "evidence_refs": f.evidence_refs, "recommended_action": f.recommended_action, "detector": f.detector,
            "status": f.status, "created_at": iso(f.created_at)}


def opportunity(o: OpportunityMatch) -> dict[str, Any]:
    return {"relevance": o.relevance, "relevance_score": o.relevance_score, "reasons_for": o.reasons_for,
            "reasons_against": o.reasons_against, "preparation_complexity": o.preparation_complexity,
            "eligibility_screening": o.eligibility_screening, "inference_mode": o.inference_mode,
            "created_at": iso(o.created_at)}


def bid_own(b: Bid) -> dict[str, Any]:
    """Full view, for the owning supplier."""
    return {"id": b.id, "tender_id": b.tender_id, "supplier_id": b.supplier_id, "status": b.status,
            "tender_version_number": b.tender_version_number,
            "price_schedule": b.price_schedule, "declared_total": b.declared_total,
            "declared_facts": b.declared_facts, "draft_sections": b.draft_sections, "questions": b.questions,
            "readiness": b.readiness, "stale_reason": b.stale_reason, "approved_at": iso(b.approved_at),
            "submitted_at": iso(b.submitted_at), "opened_at": iso(b.opened_at)}


def bid_sealed(b: Bid, index: int) -> dict[str, Any]:
    """What an authority may know before opening: that a sealed package exists, and when it was lodged."""
    return {"sealed": True, "label": f"Sealed bid {index}", "status": b.status, "submitted_at": iso(b.submitted_at)}


def assessment(a: BidAssessment) -> dict[str, Any]:
    return {"id": a.id, "bid_id": a.bid_id, "criterion_id": a.criterion_id, "crit_key": a.crit_key,
            "proposed_score": a.proposed_score, "approved_score": a.approved_score, "band_label": a.band_label,
            "fact_value": a.fact_value, "rationale": a.rationale, "evidence_refs": a.evidence_refs,
            "uncertainty": a.uncertainty, "evaluator_note": a.evaluator_note, "status": a.status,
            "reviewed_by": a.reviewed_by}


def amendment(a: Amendment) -> dict[str, Any]:
    return {"id": a.id, "tender_id": a.tender_id, "title": a.title, "status": a.status,
            "provenance": a.provenance, "base_version": a.base_version, "resulting_version": a.resulting_version,
            "source_document_id": a.source_document_id, "change_set": a.change_set, "impact": {
                k: ({kk: vv for kk, vv in v.items() if kk not in ("jobs", "before")} if k == "propagation" else v)
                for k, v in a.impact.items()},
            "decided_by": a.decided_by, "decided_at": iso(a.decided_at), "created_at": iso(a.created_at)}


def workflow(r: WorkflowRun) -> dict[str, Any]:
    return {"id": r.id, "workflow_type": r.workflow_type, "title": r.title, "object_type": r.object_type,
            "object_id": r.object_id, "status": r.status, "started_by": r.started_by, "result": r.result,
            "error": r.error, "started_at": iso(r.started_at), "completed_at": iso(r.completed_at)}


def task(t: AgentTask) -> dict[str, Any]:
    """Concise rationale, evidence and validation results only - never a model's raw reasoning."""
    return {"id": t.id, "agent_name": t.agent_name, "node": t.node, "kind": t.kind, "status": t.status,
            "summary": t.summary, "input_refs": t.input_refs, "output": t.output_json,
            "tool_activity": t.tool_activity, "model": t.model, "prompt_version": t.prompt_version,
            "inference_mode": t.inference_mode, "llm_calls": t.llm_calls, "retries": t.retries,
            "latency_ms": t.latency_ms, "error": t.error, "started_at": iso(t.started_at),
            "completed_at": iso(t.completed_at)}


def audit_event(e: AuditEvent) -> dict[str, Any]:
    return {"id": e.id, "event_type": e.event_type, "actor_id": e.actor_id, "actor_role": e.actor_role,
            "organization_id": e.organization_id, "object_type": e.object_type, "object_id": e.object_id,
            "workflow_run_id": e.workflow_run_id, "outcome": e.outcome, "metadata": e.event_metadata,
            "timestamp": iso(e.timestamp)}
