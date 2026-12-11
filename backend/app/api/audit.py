from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import tenant_scope
from app.core.auth import Principal
from app.core.permissions import Perm, require
from app.db.models import Approval, AuditEvent, User
from app.db.session import get_db
from app.schemas import out

router = APIRouter(tags=["audit"])


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    wanted = {i for i in ids if i and i != "system"}
    return dict(db.execute(select(User.id, User.name).where(User.id.in_(wanted))).all()) if wanted else {}


@router.get("/audit")
def list_audit(object_id: str | None = None, event_type: str | None = None, outcome: str | None = None,
               limit: int = Query(default=100, le=500), before: int | None = None,
               principal: Principal = Depends(require(Perm.AUDIT_READ)), db: Session = Depends(get_db)) -> list[dict]:
    """Audit events this organisation may see: its own, plus events on its objects recorded by others."""
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    scope = tenant_scope.audit_filter(principal)
    if scope is not True:
        stmt = stmt.where(scope)
    if object_id:
        stmt = stmt.where(AuditEvent.object_id == object_id)
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
    if outcome:
        stmt = stmt.where(AuditEvent.outcome == outcome)
    if before:
        stmt = stmt.where(AuditEvent.id < before)
    rows = list(db.scalars(stmt))
    names = _names(db, {e.actor_id for e in rows})
    own = principal.organization_id
    result = []
    for e in rows:
        item = out.audit_event(e) | {"actor_name": names.get(e.actor_id or "", e.actor_id)}
        if e.organization_id != own and not principal.is_platform_admin:
            # An event recorded by another organisation about our object: show that it happened, not who did it.
            item |= {"actor_id": None, "actor_name": "Another organisation", "metadata": {
                k: v for k, v in e.event_metadata.items() if k in ("reason", "tender_id", "new_version", "amendment_id")}}
        result.append(item)
    return result


@router.get("/audit/{event_id}")
def get_audit(event_id: int, principal: Principal = Depends(require(Perm.AUDIT_READ)), db: Session = Depends(get_db)) -> dict:
    stmt = select(AuditEvent).where(AuditEvent.id == event_id)
    scope = tenant_scope.audit_filter(principal)
    if scope is not True:
        stmt = stmt.where(scope)
    event = db.scalars(stmt).first()
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Audit event not found")
    return out.audit_event(event) | {"actor_name": _names(db, {event.actor_id}).get(event.actor_id or "", event.actor_id)}


@router.get("/approvals")
def approvals(pending_only: bool = False, principal: Principal = Depends(require(Perm.AUDIT_READ)),
              db: Session = Depends(get_db)) -> list[dict]:
    """Human approval gates of this organisation: what is waiting, and who decided what."""
    stmt = select(Approval).where(Approval.organization_id == principal.organization_id).order_by(
        Approval.requested_at.desc()).limit(200)
    if pending_only:
        stmt = stmt.where(Approval.decision == "pending")
    rows = list(db.scalars(stmt))
    names = _names(db, {a.approved_by for a in rows} | {a.requested_by for a in rows})
    return [{"id": a.id, "gate": a.gate, "object_type": a.object_type, "object_id": a.object_id,
             "decision": a.decision, "requested_by": names.get(a.requested_by or "", a.requested_by),
             "approved_by": names.get(a.approved_by or "", a.approved_by), "note": a.note,
             "requested_at": out.iso(a.requested_at), "decided_at": out.iso(a.timestamp)} for a in rows]
