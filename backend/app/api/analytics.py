"""Aggregates for the dashboards. Everything is computed from rows the caller is already allowed to read."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import tenant_scope
from app.core.auth import Principal, current_principal
from app.db.base import utcnow
from app.db.models import (
    AgentTask,
    Bid,
    EvidenceMapping,
    OpportunityMatch,
    SupplierEvidence,
    Tender,
    TenderRequirement,
    WorkflowRun,
)
from app.db.session import get_db

router = APIRouter(prefix="/analytics", tags=["analytics"])
SECURITY_BANDS = [("Under 100k", 0, 100_000), ("100k to 500k", 100_000, 500_000),
                  ("500k to 1M", 500_000, 1_000_000), ("Over 1M", 1_000_000, float("inf"))]


def _top(counter: Counter, limit: int = 8) -> list[dict]:
    """Largest groups first; the tail is folded into "Other" so a chart never needs more than `limit` marks."""
    rows = [{"name": name or "Not stated", "count": count} for name, count in counter.most_common()]
    if len(rows) > limit:
        rows = rows[: limit - 1] + [{"name": "Other", "count": sum(r["count"] for r in rows[limit - 1:])}]
    return rows


@router.get("/market")
def market(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    """The tender market as this organisation can see it: where notices come from, what they buy, when they close."""
    now = utcnow()
    tenders = list(db.scalars(tenant_scope.tender_query(principal)))
    open_ = [t for t in tenders if t.deadline and t.deadline > now]
    analysed = set(db.scalars(select(TenderRequirement.tender_id).where(
        TenderRequirement.tender_id.in_([t.id for t in tenders])).distinct())) if tenders else set()
    weeks = []
    for index in range(8):
        start, end = now + timedelta(weeks=index), now + timedelta(weeks=index + 1)
        weeks.append({"week": f"{start:%d %b}", "count": sum(start < t.deadline <= end for t in open_)})
    days = []
    for index in range(13, -1, -1):
        day = (now - timedelta(days=index)).date()
        days.append({"day": f"{day:%d %b}", "count": sum(1 for t in tenders if t.published_date and t.published_date.date() == day)})
    securities = [t.bid_security for t in open_ if t.bid_security and t.source_name and "PPRA" in t.source_name]
    return {
        "totals": {"tenders": len(tenders), "open": len(open_),
                   "closing_7_days": sum(t.deadline <= now + timedelta(days=7) for t in open_),
                   "analysed": len(analysed), "sources": len({t.source_name for t in tenders if t.source_name}),
                   "buyers": len({t.buyer_name for t in tenders if t.buyer_name})},
        "by_source": _top(Counter(t.source_name or "Published on TENDEROS" for t in tenders)),
        "by_type": _top(Counter((t.category or "").split(" / ")[0] for t in open_), 6),
        "by_sector": _top(Counter((t.category.split(" / ", 1)[1] if " / " in (t.category or "") else "") for t in open_
                                  if " / " in (t.category or "")), 8),
        "by_location": _top(Counter(t.location for t in open_), 8),
        "by_procedure": _top(Counter(t.procedure for t in open_), 5),
        "closing_by_week": weeks,
        "closing_by_day": [{"date": (now + timedelta(days=i)).date().isoformat(),
                            "count": sum(1 for t in open_ if t.deadline.date() == (now + timedelta(days=i)).date())}
                           for i in range(42)],
        "published_by_day": days,
        "bid_security_bands": [{"name": label, "count": sum(low <= s < high for s in securities)}
                               for label, low, high in SECURITY_BANDS],
        "top_buyers": _top(Counter(t.buyer_name for t in open_), 6),
    }


@router.get("/tenders")
def tender_dataset(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    """One slim row per visible tender, for dashboards that slice and cross-filter in the browser."""
    tenders = list(db.scalars(tenant_scope.tender_query(principal).order_by(Tender.deadline).limit(5000)))
    ids = [t.id for t in tenders]
    requirement_counts = dict(db.execute(select(TenderRequirement.tender_id, func.count()).where(
        TenderRequirement.tender_id.in_(ids)).group_by(TenderRequirement.tender_id)).all()) if ids else {}
    rows = []
    for t in tenders:
        kind, _, sector = (t.category or "").partition(" / ")
        rows.append({
            "id": t.id, "title": t.title, "reference": t.reference_number, "buyer": t.buyer_name or "Not stated",
            "source": t.source_name or "Published on TENDEROS", "type": kind or "Not stated", "sector": sector or "Not stated",
            "location": t.location or "Not stated", "procedure": t.procedure or "Not stated", "status": t.status,
            "deadline": t.deadline.isoformat() if t.deadline else None,
            "published": t.published_date.isoformat() if t.published_date else None,
            "bid_security": t.bid_security, "estimated_value": t.estimated_value,
            "requirements": requirement_counts.get(t.id, 0),
            "has_documents": not any("No bidding document" in w or "could not be retrieved" in w for w in t.extraction_warnings),
        })
    return rows


@router.get("/workspace")
def workspace(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    """This organisation's own position: compliance per tender and evidence for suppliers, pipeline for authorities."""
    org, now = principal.organization_id, utcnow()
    data: dict = {}
    if principal.is_supplier:
        mappings = list(db.scalars(select(EvidenceMapping).where(
            EvidenceMapping.supplier_id == org, EvidenceMapping.is_current.is_(True),
            EvidenceMapping.perspective == "supplier")))
        titles = dict(db.execute(select(Tender.id, Tender.title).where(Tender.id.in_({m.tender_id for m in mappings}))).all()) \
            if mappings else {}
        per_tender: dict[str, Counter] = defaultdict(Counter)
        for m in mappings:
            per_tender[m.tender_id][m.status] += 1
        evidence = list(db.scalars(select(SupplierEvidence).where(SupplierEvidence.organization_id == org)))
        today = now.date()
        data = {
            "compliance_by_status": dict(Counter(m.status for m in mappings)),
            "compliance_by_tender": [{"tender_id": tid, "title": titles.get(tid, tid)[:60], **dict(counts)}
                                     for tid, counts in per_tender.items()],
            "relevance": dict(Counter(db.scalars(select(OpportunityMatch.relevance).where(
                OpportunityMatch.supplier_id == org, OpportunityMatch.is_current.is_(True))))),
            "evidence_by_type": _top(Counter(e.evidence_type.replace("_", " ").capitalize() for e in evidence), 8),
            "evidence_validity": {
                "valid": sum(1 for e in evidence if e.expiry_date and e.expiry_date > today + timedelta(days=60)),
                "expiring": sum(1 for e in evidence if e.expiry_date and today <= e.expiry_date <= today + timedelta(days=60)),
                "expired": sum(1 for e in evidence if e.expiry_date and e.expiry_date < today),
                "no_expiry": sum(1 for e in evidence if not e.expiry_date)},
            "bids_by_status": dict(Counter(db.scalars(select(Bid.status).where(Bid.supplier_id == org)))),
        }
    elif principal.is_authority:
        tenders = list(db.scalars(select(Tender).where(Tender.authority_id == org)))
        ids = [t.id for t in tenders]
        bids = dict(db.execute(select(Bid.tender_id, func.count()).where(
            Bid.tender_id.in_(ids), Bid.status.notin_(("draft", "approved_by_supplier"))).group_by(Bid.tender_id)).all()) if ids else {}
        types = Counter(db.scalars(select(TenderRequirement.requirement_type).where(
            TenderRequirement.tender_id.in_(ids)))) if ids else Counter()
        data = {
            "tenders_by_status": dict(Counter(t.status for t in tenders)),
            "bids_by_tender": [{"tender_id": t.id, "title": t.title[:60], "count": bids.get(t.id, 0)} for t in tenders],
            "requirements_by_type": _top(Counter({k.replace("_", " ").capitalize(): v for k, v in types.items()}), 8),
        }
    return data


@router.get("/funnel")
def funnel(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    """How far work has progressed, stage by stage, for the caller's organisation (or the platform)."""
    now = utcnow()
    tenders = list(db.scalars(tenant_scope.tender_query(principal)))
    ids = [t.id for t in tenders]
    analysed = set(db.scalars(select(TenderRequirement.tender_id).where(TenderRequirement.tender_id.in_(ids)).distinct())) if ids else set()
    if principal.is_supplier:
        org = principal.organization_id
        matched = db.scalar(select(func.count()).select_from(OpportunityMatch).where(
            OpportunityMatch.supplier_id == org, OpportunityMatch.is_current.is_(True))) or 0
        assessed = len(set(db.scalars(select(EvidenceMapping.tender_id).where(
            EvidenceMapping.supplier_id == org, EvidenceMapping.is_current.is_(True)).distinct())))
        bids = list(db.scalars(select(Bid).where(Bid.supplier_id == org)))
        stages = [("Open tenders", sum(1 for t in tenders if t.deadline and t.deadline > now)),
                  ("Matched to our profile", matched), ("Assessed", assessed),
                  ("Bid drafted", sum(1 for b in bids if b.draft_sections)),
                  ("Approved or lodged", sum(1 for b in bids if b.status != "draft"))]
    elif principal.is_authority:
        bids = dict(db.execute(select(Bid.tender_id, func.count()).where(
            Bid.tender_id.in_(ids), Bid.status.notin_(("draft", "approved_by_supplier"))).group_by(Bid.tender_id)).all()) if ids else {}
        stages = [("Tenders created", len(tenders)), ("Analysed", len(analysed)),
                  ("Published", sum(t.status in ("published", "bids_opened", "evaluated", "closed") for t in tenders)),
                  ("Bids received", sum(1 for t in tenders if bids.get(t.id))),
                  ("Evaluated", sum(t.status == "evaluated" for t in tenders))]
    else:
        with_docs = sum(1 for t in tenders if not any("No bidding document" in w or "could not be retrieved" in w
                                                      for w in t.extraction_warnings))
        assessed = len(set(db.scalars(select(EvidenceMapping.tender_id).where(EvidenceMapping.is_current.is_(True)).distinct())))
        stages = [("Notices on file", len(tenders)), ("With readable documents", with_docs), ("Analysed", len(analysed)),
                  ("Assessed by suppliers", assessed), ("Bids prepared", db.scalar(select(func.count()).select_from(Bid)) or 0)]
    return {"stages": [{"name": name, "count": count} for name, count in stages]}


@router.get("/agents")
def agents(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    """How the agents have performed for this organisation: volume, duration, outcomes."""
    now = utcnow()
    runs_stmt = select(WorkflowRun)
    tasks_stmt = select(AgentTask, WorkflowRun.workflow_type).join(WorkflowRun, WorkflowRun.id == AgentTask.workflow_run_id)
    if not principal.is_platform_admin:
        runs_stmt = runs_stmt.where(WorkflowRun.organization_id == principal.organization_id)
        tasks_stmt = tasks_stmt.where(WorkflowRun.organization_id == principal.organization_id)
    runs = list(db.scalars(runs_stmt))
    tasks = [row[0] for row in db.execute(tasks_stmt)]
    per_agent: dict[str, list[AgentTask]] = defaultdict(list)
    for task in tasks:
        per_agent[task.agent_name].append(task)
    days = []
    for index in range(13, -1, -1):
        day = (now - timedelta(days=index)).date()
        on_day = [r for r in runs if r.started_at.date() == day]
        days.append({"day": f"{day:%d %b}", "completed": sum(r.status in ("completed", "waiting_human") for r in on_day),
                     "failed": sum(r.status == "failed" for r in on_day)})
    finished = [r for r in runs if r.status in ("completed", "waiting_human", "failed", "escalated")]
    durations = sorted((r.completed_at - r.started_at).total_seconds() for r in runs if r.completed_at)
    return {
        "totals": {"runs": len(runs), "tasks": len(tasks), "model_calls": sum(t.llm_calls for t in tasks),
                   "success_rate": round(100 * sum(r.status != "failed" for r in finished) / len(finished)) if finished else None,
                   "median_run_seconds": round(durations[len(durations) // 2]) if durations else None,
                   "waiting_human": sum(r.status == "waiting_human" for r in runs)},
        "by_agent": sorted(({"agent": name, "tasks": len(rows), "model_calls": sum(t.llm_calls for t in rows),
                             "avg_seconds": round(sum(t.latency_ms or 0 for t in rows) / len(rows) / 1000, 1),
                             "failed": sum(t.status == "failed" for t in rows)} for name, rows in per_agent.items()),
                           key=lambda r: -r["tasks"]),
        "by_workflow": _top(Counter(r.workflow_type.replace("_", " ").capitalize() for r in runs), 8),
        "by_mode": dict(Counter(t.inference_mode for t in tasks)),
        "runs_by_day": days,
    }
