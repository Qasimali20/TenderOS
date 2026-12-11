"""Controlled vocabularies. Stored as plain strings; validated at the schema layer."""
from __future__ import annotations

from enum import StrEnum


class OrgType(StrEnum):
    AUTHORITY = "authority"
    SUPPLIER = "supplier"
    PLATFORM = "platform"


class Role(StrEnum):
    SUPPLIER_ADMIN = "supplier_admin"
    BID_MANAGER = "bid_manager"
    PROCUREMENT_OFFICER = "procurement_officer"
    EVALUATOR = "evaluator"
    APPROVER = "approver"
    PLATFORM_ADMIN = "platform_admin"


class Provenance(StrEnum):
    """Where a record came from: a public procurement portal, or an upload by a user of the platform."""

    REAL_PUBLIC = "real_public"
    USER_UPLOAD = "user_upload"


class TenderStatus(StrEnum):
    DRAFT = "draft"
    ANALYZED = "analyzed"
    PUBLISHED = "published"
    BIDS_OPENED = "bids_opened"
    EVALUATED = "evaluated"
    CLOSED = "closed"


class RequirementType(StrEnum):
    ELIGIBILITY = "eligibility"
    REGISTRATION = "registration"
    CERTIFICATION = "certification"
    TECHNICAL = "technical"
    FINANCIAL = "financial"
    EXPERIENCE = "experience"
    SUBMISSION = "submission"
    DEADLINE = "deadline"
    FORM = "form"
    EVALUATION = "evaluation"
    OTHER = "other"


class ExtractionStatus(StrEnum):
    VERIFIED_CITATION = "verified_citation"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"


class ComplianceStatus(StrEnum):
    COMPLIANT = "compliant"
    PARTIALLY_COMPLIANT = "partially_compliant"
    MISSING = "missing"
    EXPIRED = "expired"
    CONFLICTING = "conflicting"
    REQUIRES_VERIFICATION = "requires_verification"
    NOT_APPLICABLE = "not_applicable"


class GateResult(StrEnum):
    PASSES = "passes_mandatory_gate"
    FAILS = "fails_mandatory_gate"
    PENDING = "pending_human_verification"


class BidStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved_by_supplier"
    SUBMITTED = "submitted_sealed"
    OPENED = "opened"
    EVALUATED = "evaluated"


class RubricStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    SUPERSEDED = "superseded"


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_HUMAN = "waiting_human"
    COMPLETED = "completed"
    FAILED = "failed"
    ESCALATED = "escalated"


class InferenceMode(StrEnum):
    LIVE = "live"
    FIXTURE = "fixture"
    DETERMINISTIC = "deterministic"


class AmendmentStatus(StrEnum):
    UPLOADED = "uploaded"
    ANALYZED = "analyzed"
    APPROVED = "approved"
    REJECTED = "rejected"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"
