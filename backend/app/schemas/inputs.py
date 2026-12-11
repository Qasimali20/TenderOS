from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.agents import FactKey, ReqType, ScoreBand

_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
_PASSWORD = Field(min_length=10, max_length=200)


class Register(BaseModel):
    organization_name: str = Field(min_length=2, max_length=200)
    organization_type: Literal["supplier", "authority"]
    name: str = Field(min_length=2, max_length=200)
    email: str = Field(max_length=200, pattern=_EMAIL)
    password: str = _PASSWORD


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = _PASSWORD


class TeamMemberCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: str = Field(max_length=200, pattern=_EMAIL)
    role: Literal["supplier_admin", "bid_manager", "procurement_officer", "evaluator", "approver", "platform_admin"]
    password: str = _PASSWORD


class VerificationDecision(BaseModel):
    decision: Literal["verified", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


class TeamMemberPatch(BaseModel):
    role: Literal["supplier_admin", "bid_manager", "procurement_officer", "evaluator", "approver",
                  "platform_admin"] | None = None
    status: Literal["active", "disabled"] | None = None
    password: str | None = Field(default=None, min_length=10, max_length=200)


class TenderCreate(BaseModel):
    title: str = Field(min_length=3, max_length=400)
    reference_number: str = Field(min_length=1, max_length=120)
    buyer_name: str = Field(default="", max_length=300)
    category: str = Field(default="", max_length=120)
    location: str = Field(default="", max_length=120)
    procedure: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=4000)
    deadline: datetime | None = None
    estimated_value: float | None = Field(default=None, ge=0)


class RequirementPatch(BaseModel):
    description: str | None = Field(default=None, min_length=3, max_length=2000)
    requirement_type: ReqType | None = None
    mandatory: bool | None = None
    rejected: bool | None = None


class CriterionInput(BaseModel):
    crit_key: str = Field(max_length=20)
    name: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=4000)
    weight: float = Field(gt=0)
    fact_key: FactKey = "manual"
    bands: list[ScoreBand] = Field(default_factory=list, max_length=10)
    mandatory_gate: bool = False


class RubricInput(BaseModel):
    selection_method: Literal["LCBS", "QCBS", "QBS", "unspecified"]
    technical_total: float = Field(gt=0)
    pass_mark: float | None = Field(default=None, ge=0)
    criteria: list[CriterionInput] = Field(min_length=1, max_length=30)


class SearchInput(BaseModel):
    q: str | None = Field(default=None, max_length=200)
    category: str | None = None
    location: str | None = None
    buyer: str | None = None
    source: str | None = Field(default=None, max_length=120)
    open_only: bool = False
    status: str | None = None
    deadline_after: datetime | None = None
    deadline_before: datetime | None = None
    min_value: float | None = None
    max_value: float | None = None


class ProfileInput(BaseModel):
    legal_name: str = Field(min_length=2, max_length=200)
    summary: str = Field(default="", max_length=3000)
    categories: list[str] = Field(default_factory=list, max_length=30)
    capabilities: list[str] = Field(default_factory=list, max_length=30)
    locations: list[str] = Field(default_factory=list, max_length=30)
    registrations: dict[str, str] = Field(default_factory=dict)


class EvidencePatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    issuer: str | None = Field(default=None, max_length=200)
    issued_to: str | None = Field(default=None, max_length=200)
    issue_date: date | None = None
    expiry_date: date | None = None
    attributes: dict[str, Any] | None = None


class PriceLine(BaseModel):
    item: str = Field(max_length=300)
    quantity: float = Field(gt=0)
    unit_price: float = Field(ge=0)
    total_price: float = Field(ge=0)


class BidInputs(BaseModel):
    price_schedule: list[PriceLine] | None = Field(default=None, max_length=200)
    declared_total: float | None = Field(default=None, ge=0)
    declared_facts: dict[str, Any] | None = None


class ParagraphEdit(BaseModel):
    section_key: str
    index: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=3000)


class OpenBids(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ScoreOverride(BaseModel):
    score: float = Field(ge=0)
    note: str = Field(min_length=3, max_length=1000)


class GateDecision(BaseModel):
    bid_id: str
    decision: Literal["passes_mandatory_gate", "fails_mandatory_gate"]
    note: str = Field(min_length=3, max_length=1000)


class Decision(BaseModel):
    decision: Literal["approved", "rejected"] = "approved"
    note: str | None = Field(default=None, max_length=1000)
