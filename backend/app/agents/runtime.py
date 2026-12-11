"""Workflow runtime: launches LangGraph graphs, persists checkpoints in PostgreSQL, and records every
agent task and event so the Agent Control Center can replay a run at any time."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.state import WorkflowState, actor_of
from app.config import get_settings
from app.core.auth import Principal
from app.db.base import utcnow
from app.db.enums import InferenceMode, RunStatus
from app.db.models import AgentTask, WorkflowEvent, WorkflowRun
from app.db.session import session_scope
from app.llm.client import CallMeta

log = logging.getLogger("tenderos.workflow")

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="workflow")
_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def checkpointer() -> PostgresSaver:
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                pool = ConnectionPool(
                    get_settings().psycopg_dsn, min_size=1, max_size=6, open=True,
                    kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
                )
                PostgresSaver(pool).setup()
                _pool = pool
    return PostgresSaver(_pool)


def emit(run_id: str, event_type: str, payload: dict[str, Any]) -> None:
    with session_scope() as db:
        db.add(WorkflowEvent(workflow_run_id=run_id, event_type=event_type, payload=payload))


class TaskHandle:
    """Collects what an agent did so it can be shown and audited: model, mode, tool activity, output."""

    def __init__(self, task_id: str, run_id: str) -> None:
        self.task_id = task_id
        self.run_id = run_id
        self.summary = ""
        self.output: dict[str, Any] = {}
        self.tools: list[dict[str, Any]] = []
        self.model: str | None = None
        self.prompt_version: str | None = None
        self.modes: set[str] = set()
        self.llm_calls = 0
        self.retries = 0
        self.status = RunStatus.COMPLETED.value
        self._lock = threading.Lock()

    def note_llm(self, meta: CallMeta) -> None:
        with self._lock:
            self.llm_calls += 1
            self.retries += meta.retries
            self.model = meta.model
            self.prompt_version = meta.prompt_version or self.prompt_version
            self.modes.add(meta.mode)

    def tool(self, name: str, detail: str, **data: Any) -> None:
        with self._lock:
            self.tools.append({"tool": name, "detail": detail, **data})

    def finish(self, summary: str, **output: Any) -> None:
        self.summary = summary
        self.output = output

    def escalate(self, summary: str, **output: Any) -> None:
        self.status = RunStatus.ESCALATED.value
        self.finish(summary, **output)

    @property
    def inference_mode(self) -> str:
        if not self.modes:
            return InferenceMode.DETERMINISTIC.value
        return InferenceMode.FIXTURE.value if "fixture" in self.modes else InferenceMode.LIVE.value


@contextmanager
def agent_task(state: WorkflowState, agent_name: str, node: str, *, kind: str = "agent",
               input_refs: list[str] | None = None) -> Iterator[TaskHandle]:
    run_id = state["run_id"]
    with session_scope() as db:
        task = AgentTask(workflow_run_id=run_id, agent_name=agent_name, node=node, kind=kind,
                         status=RunStatus.RUNNING.value, input_refs=input_refs or [])
        db.add(task)
        db.flush()
        task_id = task.id
    emit(run_id, "task_started", {"task_id": task_id, "agent": agent_name, "node": node, "kind": kind})
    handle = TaskHandle(task_id, run_id)
    started = time.perf_counter()
    error: str | None = None
    try:
        yield handle
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:600]
        handle.status = RunStatus.FAILED.value
        raise
    finally:
        latency = int((time.perf_counter() - started) * 1000)
        with session_scope() as db:
            task = db.get(AgentTask, task_id)
            task.status = handle.status
            task.summary = handle.summary
            task.output_json = handle.output
            task.tool_activity = handle.tools
            task.model = handle.model
            task.prompt_version = handle.prompt_version
            task.inference_mode = handle.inference_mode
            task.llm_calls = handle.llm_calls
            task.retries = handle.retries
            task.latency_ms = latency
            task.error = error
            task.completed_at = utcnow()
        emit(run_id, "task_finished", {
            "task_id": task_id, "agent": agent_name, "node": node, "status": handle.status,
            "summary": handle.summary, "latency_ms": latency, "inference_mode": handle.inference_mode,
            "error": error,
        })


def _graph(workflow_type: str):
    from app.agents.graphs import GRAPHS  # imported lazily: graphs import the agents, which import runtime

    return GRAPHS[workflow_type]


def _execute(run_id: str, initial: WorkflowState | None) -> None:
    with session_scope() as db:
        run = db.get(WorkflowRun, run_id)
        workflow_type = run.workflow_type
        run.status = RunStatus.RUNNING.value
        run.error = None
    emit(run_id, "run_started", {"workflow_type": workflow_type, "resumed": initial is None})
    config = {"configurable": {"thread_id": run_id}, "recursion_limit": 60}
    try:
        graph = _graph(workflow_type).compile(checkpointer=checkpointer())
        final: WorkflowState = graph.invoke(initial, config)
        status = RunStatus.WAITING_HUMAN if final.get("awaiting_human") else RunStatus.COMPLETED
        with session_scope() as db:
            run = db.get(WorkflowRun, run_id)
            run.status = status.value
            run.result = {**final.get("summary", {}), "awaiting_human": final.get("awaiting_human")}
            run.completed_at = utcnow()
        emit(run_id, "run_finished", {"status": status.value, "awaiting_human": final.get("awaiting_human")})
    except Exception as exc:
        log.exception("workflow %s failed", run_id)
        with session_scope() as db:
            run = db.get(WorkflowRun, run_id)
            run.status = RunStatus.FAILED.value
            run.error = f"{type(exc).__name__}: {exc}"[:800]
            run.completed_at = utcnow()
        emit(run_id, "run_finished", {"status": RunStatus.FAILED.value, "error": str(exc)[:300]})


def launch(
    db: Session,
    principal: Principal,
    workflow_type: str,
    *,
    object_type: str,
    object_id: str,
    title: str,
    state: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    wait: bool = False,
) -> WorkflowRun:
    """Create and start a run. With an idempotency key, a run that is already in flight is returned
    instead of starting a duplicate. `wait=True` runs inline (scripts and tests)."""
    if idempotency_key:
        active = db.scalars(select(WorkflowRun).where(
            WorkflowRun.idempotency_key == idempotency_key)).first()
        if active and active.status in (RunStatus.PENDING.value, RunStatus.RUNNING.value):
            return active
        if active:  # finished earlier: free the key for a fresh run, keep the old run as history
            active.idempotency_key = None
            db.flush()
    run = WorkflowRun(workflow_type=workflow_type, object_type=object_type, object_id=object_id,
                      organization_id=principal.organization_id, started_by=principal.user_id, title=title,
                      idempotency_key=idempotency_key, params=state or {})
    db.add(run)
    db.commit()
    initial: WorkflowState = {"run_id": run.id, "actor": actor_of(principal), "summary": {},
                              "awaiting_human": None, **(state or {})}
    if wait:
        _execute(run.id, initial)
        db.refresh(run)
    else:
        _executor.submit(_execute, run.id, initial)
    return run


def resume(db: Session, run: WorkflowRun, *, wait: bool = False) -> WorkflowRun:
    """Continue a failed run from its last checkpoint (completed nodes are not repeated)."""
    if run.status != RunStatus.FAILED.value:
        return run
    run.status = RunStatus.PENDING.value
    db.commit()
    if wait:
        _execute(run.id, None)
        db.refresh(run)
    else:
        _executor.submit(_execute, run.id, None)
    return run


def recover_interrupted() -> int:
    """Called once at start-up. A run still marked as running belonged to a process that has gone: close its
    unfinished tasks, then continue it from its last checkpoint (or from the beginning if it never reached
    one). Nodes commit their work atomically, so a node that was cut off left nothing behind."""
    from app.core.auth import principal_for_user
    from app.db.models import Organization, User

    with session_scope() as db:
        stuck = list(db.scalars(select(WorkflowRun).where(
            WorkflowRun.status.in_((RunStatus.RUNNING.value, RunStatus.PENDING.value)))))
        plans: list[tuple[str, WorkflowState | None]] = []
        for run in stuck:
            for task in db.scalars(select(AgentTask).where(AgentTask.workflow_run_id == run.id,
                                                           AgentTask.status == RunStatus.RUNNING.value)):
                task.status, task.error, task.completed_at = RunStatus.FAILED.value, "Interrupted by a service restart", utcnow()
            has_checkpoint = checkpointer().get_tuple({"configurable": {"thread_id": run.id}}) is not None
            initial: WorkflowState | None = None
            if not has_checkpoint:
                user = db.get(User, run.started_by) if run.started_by else None
                org = db.get(Organization, user.organization_id) if user else None
                if user is None or org is None:
                    run.status, run.error, run.completed_at = (RunStatus.FAILED.value,
                                                               "Interrupted by a service restart", utcnow())
                    continue
                initial = {"run_id": run.id, "actor": actor_of(principal_for_user(user, org)), "summary": {},
                           "awaiting_human": None, **(run.params or {})}
            run.status = RunStatus.PENDING.value
            plans.append((run.id, initial))
    for run_id, initial in plans:
        emit(run_id, "run_resumed", {"reason": "service restart"})
        _executor.submit(_execute, run_id, initial)
    if plans:
        log.info("resumed %d workflow run(s) interrupted by a restart", len(plans))
    return len(plans)
