from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at, pk


class Bid(Base):
    __tablename__ = "bids"
    __table_args__ = (UniqueConstraint("tender_id", "supplier_id"),)

    id: Mapped[str] = pk("BID")
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    tender_version_number: Mapped[int] = mapped_column(Integer, default=1)  # version the bid was prepared against
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # Supplier-entered schedules (numbers come from the supplier, never from a model).
    price_schedule: Mapped[list] = mapped_column(JSONB, default=list)
    declared_total: Mapped[float | None] = mapped_column(Float)
    declared_facts: Mapped[dict] = mapped_column(JSONB, default=dict)
    draft_sections: Mapped[list] = mapped_column(JSONB, default=list)
    questions: Mapped[list] = mapped_column(JSONB, default=list)
    readiness: Mapped[dict] = mapped_column(JSONB, default=dict)
    stale_reason: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class BidDocument(Base):
    __tablename__ = "bid_documents"
    __table_args__ = (UniqueConstraint("bid_id", "supplier_evidence_id"),)

    id: Mapped[str] = pk("BDOC")
    bid_id: Mapped[str] = mapped_column(ForeignKey("bids.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    supplier_evidence_id: Mapped[str | None] = mapped_column(ForeignKey("supplier_evidence.id"))
    classification: Mapped[str] = mapped_column(String(60), default="supporting_evidence")


class EvidenceMapping(Base):
    """Requirement -> supplier evidence result. Rows are append-only per tender version:
    a reassessment inserts a new current row and marks the old one superseded."""

    __tablename__ = "evidence_mappings"
    __table_args__ = (
        Index("ix_evidence_mappings_lookup", "tender_id", "supplier_id", "is_current"),
    )

    id: Mapped[str] = pk("MAP")
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"))
    tender_version_number: Mapped[int] = mapped_column(Integer)
    requirement_id: Mapped[str] = mapped_column(ForeignKey("tender_requirements.id"), index=True)
    req_key: Mapped[str] = mapped_column(String(20))
    supplier_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    # "supplier": the supplier's own pre-submission assessment (visible to that supplier only).
    # "authority": the authority's eligibility check of an opened bid (private evaluation data).
    perspective: Mapped[str] = mapped_column(String(12), default="supplier", index=True)
    bid_id: Mapped[str | None] = mapped_column(ForeignKey("bids.id"))
    supplier_evidence_ids: Mapped[list] = mapped_column(JSONB, default=list)
    evidence_refs: Mapped[list] = mapped_column(JSONB, default=list)  # [{evidence_id, document_id, page, excerpt}]
    status: Mapped[str] = mapped_column(String(30))
    rationale: Mapped[str] = mapped_column(Text, default="")
    checks: Mapped[list] = mapped_column(JSONB, default=list)  # deterministic rule outcomes
    missing_information: Mapped[list] = mapped_column(JSONB, default=list)
    next_action: Mapped[str] = mapped_column(Text, default="")
    review_required: Mapped[bool] = mapped_column(Boolean, default=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    superseded_reason: Mapped[str | None] = mapped_column(Text)
    workflow_run_id: Mapped[str | None] = mapped_column(String(40))
    inference_mode: Mapped[str] = mapped_column(String(20), default="deterministic")
    created_at: Mapped[datetime] = created_at()


class Evaluation(Base):
    """One evaluation round of a tender against exactly one approved rubric version."""

    __tablename__ = "evaluations"

    id: Mapped[str] = pk("EVAL")
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    rubric_id: Mapped[str] = mapped_column(ForeignKey("evaluation_rubrics.id"))
    tender_version_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="in_review")  # in_review|scores_approved|approved|rejected|stale
    results: Mapped[dict] = mapped_column(JSONB, default=dict)  # deterministic ranking + calculations
    stale_reason: Mapped[str | None] = mapped_column(Text)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    workflow_run_id: Mapped[str | None] = mapped_column(String(40))
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


class BidAssessment(Base):
    """The model/rule proposal and the human-approved score are kept in separate columns."""

    __tablename__ = "bid_assessments"
    __table_args__ = (Index("ix_bid_assessments_eval", "evaluation_id", "bid_id"),)

    id: Mapped[str] = pk("ASM")
    evaluation_id: Mapped[str] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"))
    bid_id: Mapped[str] = mapped_column(ForeignKey("bids.id"), index=True)
    criterion_id: Mapped[str] = mapped_column(ForeignKey("evaluation_criteria.id"))
    crit_key: Mapped[str] = mapped_column(String(20))
    proposed_score: Mapped[float | None] = mapped_column(Float)
    approved_score: Mapped[float | None] = mapped_column(Float)
    band_label: Mapped[str | None] = mapped_column(String(300))
    fact_value: Mapped[dict] = mapped_column(JSONB, default=dict)
    rationale: Mapped[str] = mapped_column(Text, default="")
    evidence_refs: Mapped[list] = mapped_column(JSONB, default=list)
    uncertainty: Mapped[str | None] = mapped_column(Text)
    evaluator_note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | approved | overridden | stale
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at()


class IntegrityFinding(Base):
    """Red Team output. `visibility_org_id` scopes who may read it (supplier's own review vs authority's)."""

    __tablename__ = "integrity_findings"

    id: Mapped[str] = pk("FIND")
    visibility_org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    tender_id: Mapped[str] = mapped_column(ForeignKey("tenders.id"), index=True)
    bid_id: Mapped[str | None] = mapped_column(ForeignKey("bids.id"), index=True)
    scope: Mapped[str] = mapped_column(String(30))  # bid_draft | evaluation | tender_document
    severity: Mapped[str] = mapped_column(String(10))
    category: Mapped[str] = mapped_column(String(40))
    affected_object: Mapped[str] = mapped_column(String(80), default="")
    req_key: Mapped[str | None] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    evidence_refs: Mapped[list] = mapped_column(JSONB, default=list)
    recommended_action: Mapped[str] = mapped_column(Text, default="")
    detector: Mapped[str] = mapped_column(String(20), default="rule")  # rule | model
    status: Mapped[str] = mapped_column(String(20), default="open")
    workflow_run_id: Mapped[str | None] = mapped_column(String(40))
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = created_at()
