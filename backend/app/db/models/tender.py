from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at, pk


class Tender(Base):
    __tablename__ = "tenders"

    id: Mapped[str] = pk("TND")
    authority_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    reference_number: Mapped[str] = mapped_column(String(120), index=True)
    title: Mapped[str] = mapped_column(String(400))
    buyer_name: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str] = mapped_column(String(120), default="", index=True)
    location: Mapped[str] = mapped_column(String(120), default="")
    procedure: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    published_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    estimated_value: Mapped[float | None] = mapped_column(Float)
    bid_security: Mapped[float | None] = mapped_column(Float)
    eligibility_summary: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    provenance: Mapped[str] = mapped_column(String(20), default="user_upload")
    source_name: Mapped[str | None] = mapped_column(String(120))
    source_url: Mapped[str | None] = mapped_column(String(600))
    source_ref: Mapped[str | None] = mapped_column(String(120), unique=True)  # idempotency key for ingestion
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    extraction_warnings: Mapped[list] = mapped_column(JSONB, default=list)
    bids_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bids_opened_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at()


class TenderVersion(Base):
    """Immutable snapshot. A revision always creates a new row; earlier rows are never rewritten."""

    __tablename__ = "tender_versions"
    __table_args__ = (UniqueConstraint("tender_id", "version_number"),)

    id: Mapped[str] = pk("TV")
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    source_document_ids: Mapped[list] = mapped_column(JSONB, default=list)
    amendment_id: Mapped[str | None] = mapped_column(String(40))
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    change_summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | superseded
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class TenderRequirement(Base):
    """`req_key` is the stable lineage id (REQ-014) that survives across versions; `id` is per version."""

    __tablename__ = "tender_requirements"
    __table_args__ = (
        UniqueConstraint("tender_version_id", "req_key"),
        Index("ix_tender_requirements_tender_key", "tender_id", "req_key"),
    )

    id: Mapped[str] = pk("RQ")
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    tender_version_id: Mapped[str] = mapped_column(ForeignKey("tender_versions.id"), index=True)
    req_key: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)  # normalized interpretation
    source_excerpt: Mapped[str] = mapped_column(Text, default="")  # original text, verbatim
    requirement_type: Mapped[str] = mapped_column(String(30), index=True)
    mandatory: Mapped[bool] = mapped_column(Boolean, default=False)
    # Machine-checkable parameters, e.g. {"rule": "min_warranty_years", "value": 1}
    rule: Mapped[dict] = mapped_column(JSONB, default=dict)
    source_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))
    page_number: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(200))
    extraction_status: Mapped[str] = mapped_column(String(30), default="needs_review")
    review_note: Mapped[str | None] = mapped_column(Text)  # ambiguity / contradiction flag
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    change_type: Mapped[str] = mapped_column(String(20), default="original")  # original|unchanged|added|modified|removed
    previous_requirement_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = created_at()


class EvaluationRubric(Base):
    __tablename__ = "evaluation_rubrics"

    id: Mapped[str] = pk("RUB")
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    tender_version_id: Mapped[str] = mapped_column(ForeignKey("tender_versions.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    selection_method: Mapped[str] = mapped_column(String(40), default="")  # LCBS | QCBS | QBS
    technical_total: Mapped[float] = mapped_column(Float, default=100)
    pass_mark: Mapped[float | None] = mapped_column(Float)
    # Only populated from the published tender or explicit human configuration; never invented.
    financial_formula: Mapped[dict] = mapped_column(JSONB, default=dict)
    source_note: Mapped[str] = mapped_column(Text, default="")
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class EvaluationCriterion(Base):
    __tablename__ = "evaluation_criteria"

    id: Mapped[str] = pk("CRT")
    rubric_id: Mapped[str] = mapped_column(ForeignKey("evaluation_rubrics.id", ondelete="CASCADE"), index=True)
    crit_key: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    weight: Mapped[float] = mapped_column(Float)  # maximum marks
    scoring_method: Mapped[str] = mapped_column(String(30), default="bands")  # bands | all_or_nothing
    # [{"label": "...", "marks": 20, "when": {"fact": "completed_contracts", "op": ">=", "value": 5}}]
    bands: Mapped[list] = mapped_column(JSONB, default=list)
    fact_key: Mapped[str | None] = mapped_column(String(60))
    mandatory_gate: Mapped[bool] = mapped_column(Boolean, default=False)
    requirement_keys: Mapped[list] = mapped_column(JSONB, default=list)  # impact-graph edge to requirements
    source_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"))
    page_number: Mapped[int | None] = mapped_column(Integer)
    source_excerpt: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)


class Amendment(Base):
    __tablename__ = "amendments"

    id: Mapped[str] = pk("AMD")
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    source_document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    title: Mapped[str] = mapped_column(String(300), default="")
    base_version: Mapped[int] = mapped_column(Integer)
    resulting_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="uploaded")
    provenance: Mapped[str] = mapped_column(String(20), default="user_upload")
    change_set: Mapped[dict] = mapped_column(JSONB, default=dict)  # proposed, pending human approval
    impact: Mapped[dict] = mapped_column(JSONB, default=dict)
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()
