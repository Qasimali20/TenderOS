from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.api.tenders import search_statement
from app.core import audit, tenant_scope
from app.core.auth import Principal
from app.core.permissions import Perm, has, require
from app.core.rate_limit import expensive
from app.db.models import OpportunityMatch, SupplierProfile, Tender
from app.db.session import get_db
from app.schemas import out
from app.schemas.inputs import SearchInput
from app.services import discovery_service

router = APIRouter(prefix="/discovery", tags=["discovery"])
_RANK = {"high": 0, "medium": 1, "low": 2}


@router.post("/search")
def search(body: SearchInput, principal: Principal = Depends(require(Perm.TENDER_READ)),
           db: Session = Depends(get_db)) -> list[dict]:
    return [out.tender(t) for t in db.scalars(search_statement(principal, body).limit(200))]


@router.get("/sources")
def sources(principal: Principal = Depends(require(Perm.TENDER_READ)), db: Session = Depends(get_db)) -> dict:
    """State of the public notice source: when it was last read and what the last run found."""
    state = discovery_service.sync_state()
    counts = dict(db.execute(select(Tender.source_name, func.count()).where(Tender.source_ref.is_not(None))
                             .group_by(Tender.source_name)).all())
    sources = [{"key": s.key, "name": s.name, "tenders": counts.get(s.name, 0), **state["sources"].get(s.key, {})}
               for s in discovery_service.enabled_sources()]
    return state | {"started_at": out.iso(state["started_at"]), "finished_at": out.iso(state["finished_at"]),
                    "sources": sources}


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
def sync(background: BackgroundTasks, principal: Principal = Depends(require(Perm.TENDER_READ)),
         db: Session = Depends(get_db)) -> dict:
    """Check the public portal for new notices. Runs in the background, one run at a time, and no more
    often than every fifteen minutes however many people ask."""
    if principal.is_authority:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Public notices are refreshed from a supplier workspace")
    audit.record(db, principal, "PUBLIC_NOTICE_SYNC_REQUESTED", "discovery", "public-sources")
    db.commit()
    background.add_task(discovery_service.sync, force=has(principal, Perm.SOURCES_SYNC))
    return {"status": "started"}


@router.get("/opportunities")
def opportunities(principal: Principal = Depends(require(Perm.SUPPLIER_BID)), db: Session = Depends(get_db)) -> list[dict]:
    """Open tenders with this supplier's current match (relevance and eligibility screening kept separate)."""
    tenders = list(db.scalars(search_statement(principal, SearchInput())))
    matches = {m.tender_id: m for m in db.scalars(select(OpportunityMatch).where(
        OpportunityMatch.supplier_id == principal.organization_id, OpportunityMatch.is_current.is_(True)))}
    rows = [out.tender(t) | {"match": out.opportunity(matches[t.id]) if t.id in matches else None} for t in tenders]
    rows.sort(key=lambda r: (_RANK.get((r["match"] or {}).get("relevance"), 3),
                             -((r["match"] or {}).get("relevance_score") or 0)))
    return rows


def _match(db: Session, principal: Principal, tender_ids: list[str] | None) -> dict:
    if db.get(SupplierProfile, principal.organization_id) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Create the supplier profile before matching opportunities")
    run = runtime.launch(db, principal, "opportunity_matching", object_type="supplier",
                         object_id=principal.organization_id, title="Match open tenders to the supplier profile",
                         state={"supplier_id": principal.organization_id, "params": {"tender_ids": tender_ids}},
                         idempotency_key=f"opportunity_matching:{principal.organization_id}")
    db.commit()
    return out.workflow(run)


@router.post("/match", status_code=status.HTTP_202_ACCEPTED)
def match_all(principal: Principal = Depends(require(Perm.SUPPLIER_BID)), _: Principal = Depends(expensive),
              db: Session = Depends(get_db)) -> dict:
    return _match(db, principal, None)


@router.post("/match/{tender_id}", status_code=status.HTTP_202_ACCEPTED)
def match_one(tender_id: str, principal: Principal = Depends(require(Perm.SUPPLIER_BID)),
              _: Principal = Depends(expensive), db: Session = Depends(get_db)) -> dict:
    tenant_scope.get_tender(db, principal, tender_id)
    return _match(db, principal, [tender_id])


@router.get("/external-sources")
def external_sources(q: str = "", live_only: bool = True,
                     principal: Principal = Depends(require(Perm.TENDER_READ))) -> dict:
    """Other live tender-data tools, found through the Wellknown index, for places TENDEROS has no connector
    for. Declared and observed facts are kept apart; nothing is connected automatically."""
    from app.services import wellknown_service

    try:
        return wellknown_service.tender_sources(q[:120], live_only=live_only) | {
            "own_record": wellknown_service.own_record(), "available": True}
    except wellknown_service.WellknownUnavailable as exc:
        return {"available": False, "detail": str(exc), "sources": [], "own_record": None}
