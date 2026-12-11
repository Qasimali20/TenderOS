from __future__ import annotations

from typing import Any, TypedDict

from app.core.auth import Principal
from app.db.enums import OrgType, Role


class Actor(TypedDict):
    user_id: str
    name: str
    email: str
    role: str
    organization_id: str
    organization_name: str
    organization_type: str


class WorkflowState(TypedDict, total=False):
    """Typed LangGraph state. It carries identifiers and small summaries only; business data lives in
    PostgreSQL so a resumed run always reads current, authorised rows."""

    run_id: str
    actor: Actor
    tender_id: str
    supplier_id: str
    bid_id: str
    amendment_id: str
    evaluation_id: str
    params: dict[str, Any]
    summary: dict[str, Any]
    awaiting_human: str | None


def actor_of(principal: Principal) -> Actor:
    return Actor(user_id=principal.user_id, name=principal.name, email=principal.email,
                 role=principal.role.value, organization_id=principal.organization_id,
                 organization_name=principal.organization_name,
                 organization_type=principal.organization_type.value)


def principal_of(state: WorkflowState) -> Principal:
    a = state["actor"]
    return Principal(user_id=a["user_id"], name=a["name"], email=a["email"], role=Role(a["role"]),
                     organization_id=a["organization_id"], organization_name=a["organization_name"],
                     organization_type=OrgType(a["organization_type"]))


def merge_summary(state: WorkflowState, **updates: Any) -> dict[str, Any]:
    return {"summary": {**state.get("summary", {}), **updates}}
