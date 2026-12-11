from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.db.models import AuditEvent

log = logging.getLogger("tenderos.audit")


def record(
    db: Session,
    principal: Principal | None,
    event_type: str,
    object_type: str,
    object_id: str,
    *,
    metadata: dict[str, Any] | None = None,
    visible_to: list[str] | None = None,
    workflow_run_id: str | None = None,
    outcome: str = "success",
) -> AuditEvent:
    """Append an audit event in the caller's transaction. Metadata carries references, not document bodies."""
    event = AuditEvent(
        event_type=event_type,
        actor_id=principal.user_id if principal else "system",
        actor_role=principal.role.value if principal else "system",
        organization_id=principal.organization_id if principal else None,
        object_type=object_type,
        object_id=object_id,
        visible_to=sorted(set(visible_to or [])),
        workflow_run_id=workflow_run_id,
        outcome=outcome,
        event_metadata=metadata or {},
    )
    db.add(event)
    log.info("audit %s %s/%s actor=%s outcome=%s", event_type, object_type, object_id, event.actor_id, outcome)
    return event


def record_denied(principal: Principal, event_type: str, object_type: str, object_id: str,
                  reason: str, visible_to: list[str] | None = None) -> None:
    """Denials are written in their own transaction so they survive the request's rollback."""
    from app.db.session import session_scope

    with session_scope() as db:
        record(db, principal, event_type, object_type, object_id, metadata={"reason": reason},
               visible_to=visible_to, outcome="denied")
