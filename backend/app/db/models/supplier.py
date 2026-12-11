from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at, pk, utcnow


class SupplierProfile(Base):
    __tablename__ = "supplier_profiles"

    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    legal_name: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text, default="")
    categories: Mapped[list] = mapped_column(JSONB, default=list)
    capabilities: Mapped[list] = mapped_column(JSONB, default=list)
    locations: Mapped[list] = mapped_column(JSONB, default=list)
    registrations: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SupplierEvidence(Base):
    """One piece of supplier evidence. `attributes` holds facts stated on the document itself,
    entered by the supplier or extracted and then confirmed - never inferred."""

    __tablename__ = "supplier_evidence"

    id: Mapped[str] = pk("EVD")
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    evidence_type: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(300))
    issuer: Mapped[str | None] = mapped_column(String(200))
    issued_to: Mapped[str | None] = mapped_column(String(200))
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    # unverified | supplier_declared | verified | rejected
    verification_status: Mapped[str] = mapped_column(String(30), default="supplier_declared")
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = created_at()


class OpportunityMatch(Base):
    """Opportunity Intelligence result for one (supplier, tender). Relevance and eligibility screening are
    stored separately on purpose: semantic fit never implies eligibility."""

    __tablename__ = "opportunity_matches"

    id: Mapped[str] = pk("OPP")
    supplier_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    relevance: Mapped[str] = mapped_column(String(10))
    relevance_score: Mapped[float] = mapped_column(default=0.0)
    reasons_for: Mapped[list] = mapped_column(JSONB, default=list)
    reasons_against: Mapped[list] = mapped_column(JSONB, default=list)
    preparation_complexity: Mapped[str] = mapped_column(String(10), default="medium")
    eligibility_screening: Mapped[dict] = mapped_column(JSONB, default=dict)
    inference_mode: Mapped[str] = mapped_column(String(20), default="live")
    is_current: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = created_at()
