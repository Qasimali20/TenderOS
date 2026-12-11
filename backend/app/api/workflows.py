from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.agents.graphs import GRAPH_META
from app.core import tenant_scope
from app.core.auth import Principal, current_principal, stream_principal
from app.db.models import AgentTask, WorkflowEvent, WorkflowRun
from app.db.session import SessionLocal, get_db
from app.schemas import out

router = APIRouter(prefix="/workflows", tags=["workflows"])
TERMINAL = {"completed", "failed", "waiting_human", "escalated"}
POLL_SECONDS = 0.6


def _tasks(db: Session, run_id: str) -> list[dict]:
    return [out.task(t) for t in db.scalars(select(AgentTask).where(AgentTask.workflow_run_id == run_id)
                                            .order_by(AgentTask.started_at, AgentTask.id))]


@router.get("")
def list_workflows(limit: int = Query(default=40, le=200), principal: Principal = Depends(current_principal),
                   db: Session = Depends(get_db)) -> list[dict]:
    stmt = select(WorkflowRun).order_by(WorkflowRun.started_at.desc()).limit(limit)
    if not principal.is_platform_admin:
        stmt = stmt.where(WorkflowRun.organization_id == principal.organization_id)
    return [out.workflow(r) for r in db.scalars(stmt)]


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str, principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    run = tenant_scope.get_workflow(db, principal, workflow_id)
    return out.workflow(run) | {"graph": GRAPH_META.get(run.workflow_type, []), "tasks": _tasks(db, run.id)}


@router.get("/{workflow_id}/events")
def events(workflow_id: str, after: int = 0, principal: Principal = Depends(current_principal),
           db: Session = Depends(get_db)) -> list[dict]:
    run = tenant_scope.get_workflow(db, principal, workflow_id)
    rows = db.scalars(select(WorkflowEvent).where(WorkflowEvent.workflow_run_id == run.id, WorkflowEvent.seq > after)
                      .order_by(WorkflowEvent.seq))
    return [{"seq": e.seq, "type": e.event_type, "payload": e.payload, "at": out.iso(e.created_at)} for e in rows]


@router.post("/{workflow_id}/resume")
def resume(workflow_id: str, principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    """Continue a failed run from its last checkpoint; nodes that already completed are not repeated."""
    run = tenant_scope.get_workflow(db, principal, workflow_id)
    return out.workflow(runtime.resume(db, run))


def _poll(run_id: str, after: int) -> tuple[list[tuple[int, str, dict]], str]:
    with SessionLocal() as db:
        rows = db.scalars(select(WorkflowEvent).where(WorkflowEvent.workflow_run_id == run_id, WorkflowEvent.seq > after)
                          .order_by(WorkflowEvent.seq)).all()
        status = db.scalar(select(WorkflowRun.status).where(WorkflowRun.id == run_id)) or "failed"
        return [(e.seq, e.event_type, e.payload) for e in rows], status


@router.get("/{workflow_id}/stream")
async def stream(workflow_id: str, request: Request, after: int = 0,
                 principal: Principal = Depends(stream_principal), db: Session = Depends(get_db)) -> StreamingResponse:
    """Server-Sent Events for one run. Events are read from the persisted log, so a client that reconnects
    with `after=<last seq>` (or Last-Event-ID) misses nothing."""
    run = tenant_scope.get_workflow(db, principal, workflow_id)
    run_id = run.id
    last = int(request.headers.get("last-event-id") or after)
    db.close()

    async def generate() -> AsyncIterator[str]:
        nonlocal last
        idle = 0
        while not await request.is_disconnected():
            rows, status = await run_in_threadpool(_poll, run_id, last)
            for seq, event_type, payload in rows:
                last = seq
                yield f"id: {seq}\nevent: {event_type}\ndata: {json.dumps(payload)}\n\n"
            if status in TERMINAL and not rows:
                yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
                return
            idle = 0 if rows else idle + 1
            if idle and idle % 25 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
