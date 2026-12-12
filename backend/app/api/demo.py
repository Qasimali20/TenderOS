from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents import runtime
from app.api.auth import _me
from app.core import audit, tenant_scope
from app.core.auth import Principal, current_principal, issue_token, principal_for_user
from app.core.permissions import Perm, require
from app.core.rate_limit import expensive
from app.db.base import utcnow
from app.db.session import get_db
from app.schemas import out
from app.services import amendment_service, demo_service, document_service

router = APIRouter(prefix="/demo", tags=["demo"])
_COPIES_PER_HOUR = 6
_ENTRIES_PER_MINUTE = 30
_made: dict[str, deque[float]] = defaultdict(deque)
_entries: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()
_copy_lock = threading.Lock()


class DemoSignIn(BaseModel):
    persona: Literal["officer", "evaluator", "approver", "supplier", "supplier_b", "supplier_c"]
    workspace: str | None = Field(default=None, pattern=r"^[A-Z0-9]{5}$", description="An existing private copy to return to")


@router.get("")
def demo(db: Session = Depends(get_db)) -> dict:
    """Whether a one-click demo is available on this deployment, and which roles it offers."""
    return {"available": demo_service.template_ready(db),
            "personas": [{"key": key, "label": label, "what": what} for key, (_, _, label, what) in demo_service.PERSONAS.items()]}


def _allow_copy(request: Request) -> None:
    key, now = (request.client.host if request.client else "unknown"), time.monotonic()
    with _lock:
        window = _made[key]
        while window and now - window[0] > 3600:
            window.popleft()
        if len(window) >= _COPIES_PER_HOUR:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "You have started several demo workspaces already. "
                                "Please continue in one of them, or try again in an hour.")
        window.append(now)


def _allow_entry(request: Request) -> None:
    """A workspace code is the only thing between one visitor's copy and another's, so guessing is rate-limited."""
    key, now = (request.client.host if request.client else "unknown"), time.monotonic()
    with _lock:
        window = _entries[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= _ENTRIES_PER_MINUTE:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Try again in a minute.",
                                headers={"Retry-After": "60"})
        window.append(now)


@router.post("/sign-in")
def sign_in(body: DemoSignIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Enter a private copy of the sample scenario in the chosen role. A new copy is made on first use; passing
    `workspace` returns to the same copy in another role."""
    _allow_entry(request)
    if not demo_service.template_ready(db):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The sample scenario is not loaded on this deployment")
    email = (demo_service.PERSONAS.get(body.persona) or (demo_service.EXTRA_SIGN_INS[body.persona],))[0]
    code = body.workspace if body.workspace and demo_service.copy_org_ids(db, body.workspace) else None
    if code is None:
        _allow_copy(request)
        with _copy_lock:  # one copy at a time keeps the duplicate cheap and the cap exact
            demo_service.prune(db)
            code = demo_service.create_copy(db)
            db.commit()
    found = demo_service.user_for(db, code, email)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That demo workspace no longer exists")
    user, org = found
    user.last_login_at = utcnow()
    principal = principal_for_user(user, org)
    audit.record(db, principal, "DEMO_WORKSPACE_ENTERED", "user", user.id, metadata={"workspace": code, "role": body.persona})
    tender = demo_service.tender_of(db, org.id)
    db.commit()
    landing = demo_service.PERSONAS.get(body.persona, ("", "/app", "", ""))[1].format(tender=tender.id if tender else "")
    if body.persona in ("supplier_b", "supplier_c"):
        landing = f"/app/bid-studio/{tender.id}" if tender else "/app"
    elif body.persona == "approver":
        landing = f"/app/evaluation/{tender.id}" if tender else "/app"
    return {"token": issue_token(user), "user": _me(principal), "workspace": code, "landing": landing}


@router.get("/guide")
def guide(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    """For a visitor inside a demo copy: where the scenario stands, so the guide can point at the next step."""
    code = demo_service.code_of(principal.organization_name)
    tender = demo_service.tender_of(db, principal.organization_id) if code else None
    if not code or tender is None:
        return {"demo": False}
    return {"demo": True, "workspace": code, "role": principal.role.value, **demo_service.state(db, tender)}


@router.post("/sample-amendment", status_code=status.HTTP_202_ACCEPTED)
def sample_amendment(principal: Principal = Depends(require(Perm.AMENDMENT_MANAGE)), _: Principal = Depends(expensive),
                     db: Session = Depends(get_db)) -> dict:
    """Load the sample corrigendum (warranty from one year to three) into this demo copy's tender and analyse it.
    It runs the same live analysis as an uploaded amendment; it is still only a proposal until a person approves."""
    tender = demo_service.tender_of(db, principal.organization_id)
    if tender is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The sample amendment is only available inside a demo workspace")
    tender = tenant_scope.get_tender(db, principal, tender.id, manage=True)
    stored = document_service.store_document(
        db, organization_id=principal.organization_id, uploaded_by=principal.user_id,
        filename="corrigendum-1-sample.pdf", data=demo_service.corrigendum_pdf(), classification="amendment")
    amendment = amendment_service.create(db, principal, tender, stored.document, "Corrigendum No. 1 (sample)")
    db.commit()
    run = runtime.launch(db, principal, "amendment_analysis", object_type="amendment", object_id=amendment.id,
                         title=f"Analyse amendment to {tender.reference_number}",
                         state={"amendment_id": amendment.id, "tender_id": tender.id},
                         idempotency_key=f"amendment_analysis:{amendment.id}")
    db.commit()
    return out.amendment(amendment) | {"workflow": out.workflow(run)}
