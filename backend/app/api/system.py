from __future__ import annotations

import time
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import tenant_scope
from app.core.auth import Principal, current_principal
from app.db.base import utcnow
from app.db.models import (
    AgentTask,
    Amendment,
    Approval,
    Bid,
    EvidenceMapping,
    Notification,
    OpportunityMatch,
    SupplierEvidence,
    WorkflowRun,
)
from app.db.session import get_db
from app.llm.client import CACHE_DIR, get_llm
from app.schemas import out

router = APIRouter(tags=["system"])
_health_cache: dict[str, object] = {"at": 0.0, "models": {}}


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    """Dependency report. Public, and deliberately free of addresses or credentials."""
    settings = get_settings()
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception:
        database = "unreachable"
    try:
        settings.document_storage_path.mkdir(parents=True, exist_ok=True)
        storage = "ok"
    except OSError:
        storage = "not_writable"
    if time.monotonic() - float(_health_cache["at"]) > 20:
        _health_cache.update(at=time.monotonic(), models=get_llm().health())
    models = _health_cache["models"]
    chat_live = models.get("llm", {}).get("status") == "ok"
    mode = settings.inference_mode
    effective = "fixture" if mode == "fixture" or (mode == "auto" and not chat_live) else "live"
    return {
        "status": "ok" if database == "ok" and storage == "ok" else "degraded",
        "database": database, "document_storage": storage, "models": models,
        "inference_mode": mode, "effective_inference": effective,
        "recorded_fixtures": sum(1 for _ in CACHE_DIR.glob("*.json")),
        "notes": [n for n in (
            "Model outputs are replayed from recorded fixtures and are labelled as such."
            if effective == "fixture" else None,
            "No reranker is configured: evidence retrieval uses keyword + dense fusion."
            if models.get("reranker", {}).get("status") != "ok" else None,
            "Uploaded files are type- and size-checked; no malware scanner is configured in this MVP.",
        ) if n],
    }


@router.get("/overview")
def overview(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    """Dashboard figures, computed for the caller's own organisation and role."""
    now = utcnow()
    tenders = list(db.scalars(tenant_scope.tender_query(principal)))
    upcoming = sorted((t for t in tenders if t.deadline and t.deadline >= now), key=lambda t: t.deadline)
    runs = select(WorkflowRun).order_by(WorkflowRun.started_at.desc()).limit(8)
    if not principal.is_platform_admin:
        runs = runs.where(WorkflowRun.organization_id == principal.organization_id)
    amendments = [a for a in db.scalars(select(Amendment).order_by(Amendment.created_at.desc()).limit(20))
                  if a.tender_id in {t.id for t in tenders}
                  and (a.status == "approved" or principal.is_authority or principal.is_platform_admin)]
    data: dict = {
        "active_tenders": sum(t.status in ("published", "bids_opened") for t in tenders),
        "tenders_by_status": _count(t.status for t in tenders),
        "upcoming_deadlines": [{"id": t.id, "title": t.title, "reference_number": t.reference_number,
                                "deadline": out.iso(t.deadline), "days_left": (t.deadline - now).days,
                                "status": t.status} for t in upcoming[:6]],
        "recent_workflows": [out.workflow(r) for r in db.scalars(runs)],
        "recent_amendments": [{"id": a.id, "tender_id": a.tender_id, "title": a.title, "status": a.status,
                               "provenance": a.provenance, "resulting_version": a.resulting_version,
                               "created_at": out.iso(a.created_at)} for a in amendments[:5]],
        "agent_activity": _agent_activity(db, principal),
    }
    if principal.is_supplier:
        org = principal.organization_id
        bids = list(db.scalars(select(Bid).where(Bid.supplier_id == org)))
        mappings = list(db.scalars(select(EvidenceMapping).where(
            EvidenceMapping.supplier_id == org, EvidenceMapping.is_current.is_(True),
            EvidenceMapping.perspective == "supplier")))
        soon = (now + timedelta(days=60)).date()
        data |= {
            "matched_opportunities": _count(m.relevance for m in db.scalars(select(OpportunityMatch).where(
                OpportunityMatch.supplier_id == org, OpportunityMatch.is_current.is_(True)))),
            "bids_in_preparation": sum(b.status in ("draft", "approved_by_supplier") for b in bids),
            "bids_lodged": sum(b.status not in ("draft", "approved_by_supplier") for b in bids),
            "stale_bids": sum(bool(b.stale_reason) for b in bids),
            "open_compliance_gaps": sum(m.status in ("missing", "expired", "conflicting", "partially_compliant")
                                        for m in mappings),
            "compliance_by_status": _count(m.status for m in mappings),
            "evidence_items": db.scalar(select(func.count()).select_from(SupplierEvidence).where(
                SupplierEvidence.organization_id == org)),
            "evidence_expiring": db.scalar(select(func.count()).select_from(SupplierEvidence).where(
                SupplierEvidence.organization_id == org, SupplierEvidence.expiry_date.is_not(None),
                SupplierEvidence.expiry_date <= soon)),
            "unread_notifications": db.scalar(select(func.count()).select_from(Notification).where(
                Notification.organization_id == org, Notification.read.is_(False))),
        }
    elif principal.is_authority:
        own = {t.id for t in tenders}
        bid_states = dict(db.execute(select(Bid.status, func.count()).where(
            Bid.tender_id.in_(own), Bid.status.notin_(("draft", "approved_by_supplier"))).group_by(Bid.status)).all())
        data |= {
            "sealed_bids": bid_states.get("submitted_sealed", 0),
            "bids_awaiting_evaluation": bid_states.get("opened", 0),
            "bids_evaluated": bid_states.get("evaluated", 0),
            "pending_approvals": [{"gate": a.gate, "object_type": a.object_type, "object_id": a.object_id,
                                   "requested_at": out.iso(a.requested_at)} for a in db.scalars(
                select(Approval).where(Approval.organization_id == principal.organization_id,
                                       Approval.decision == "pending").order_by(Approval.requested_at.desc()).limit(10))],
        }
    return data


def _count(values) -> dict[str, int]:
    result: dict[str, int] = {}
    for value in values:
        result[value] = result.get(value, 0) + 1
    return result


def _agent_activity(db: Session, principal: Principal) -> list[dict]:
    stmt = (select(AgentTask.agent_name, func.count(), func.avg(AgentTask.latency_ms),
                   func.sum(AgentTask.llm_calls))
            .join(WorkflowRun, WorkflowRun.id == AgentTask.workflow_run_id).group_by(AgentTask.agent_name))
    if not principal.is_platform_admin:
        stmt = stmt.where(WorkflowRun.organization_id == principal.organization_id)
    return [{"agent": name, "tasks": tasks, "avg_latency_ms": int(avg or 0), "llm_calls": int(calls or 0)}
            for name, tasks, avg, calls in db.execute(stmt)]

