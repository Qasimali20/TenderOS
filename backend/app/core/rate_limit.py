"""Small in-process sliding-window limiter for expensive endpoints (workflow launches, uploads).
A single-node MVP does not need Redis for this; swap the store if the API is ever scaled out."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import timedelta

from fastapi import Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.auth import Principal, current_principal
from app.core.tenant_scope import demo_workspace
from app.db.base import utcnow
from app.db.models import WorkflowRun
from app.db.session import get_db

_WINDOW = 60.0
_hits: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def expensive(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> Principal:
    settings = get_settings()
    now = time.monotonic()
    with _lock:
        window = _hits[principal.user_id]
        while window and now - window[0] > _WINDOW:
            window.popleft()
        if len(window) >= settings.expensive_calls_per_minute:
            retry = int(_WINDOW - (now - window[0])) + 1
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many processing requests",
                                headers={"Retry-After": str(retry)})
        window.append(now)
    # Anyone can register, and every workflow spends GPU time. Until an organisation is verified it gets a
    # daily allowance, so creating accounts is not a way to occupy the models.
    # A visitor's demo workspace is anonymous, so it gets the same allowance.
    if (not principal.organization_verified or demo_workspace(principal.organization_name)) and not principal.is_platform_admin:
        used = db.scalar(select(func.count()).select_from(WorkflowRun).where(
            WorkflowRun.organization_id == principal.organization_id,
            WorkflowRun.started_at >= utcnow() - timedelta(hours=24))) or 0
        if used >= settings.unverified_daily_workflows:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"This workspace can run {settings.unverified_daily_workflows} agent workflows a day. "
                + ("Start a fresh demo workspace to continue." if demo_workspace(principal.organization_name)
                   else "Submit your registration details under Company & Team to lift the limit."),
                headers={"Retry-After": "3600"})
    return principal
