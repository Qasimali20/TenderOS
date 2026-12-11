"""Deterministic compliance rules. Code - not a model - decides statuses and mandatory-gate outcomes.

The Compliance Agent contributes one thing only: a corroboration verdict on whether a document's text
supports a requirement. That verdict is an input to `resolve`; it can lower confidence, but it can never
turn an expired, mismatched or below-threshold document into a compliant one.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ComplianceStatus as S
from app.db.enums import GateResult
from app.db.models import EvidenceMapping, SupplierEvidence, SupplierProfile, TenderRequirement
from app.schemas.agents import Corroboration
from app.services.text_utils import loose

# Rule checks whose failure is an explicit, document-stated shortfall (not merely missing or unclear evidence).
EXPLICIT_THRESHOLD_CHECKS = {"min_warranty_years", "bid_security_amount", "holds_standard"}


@dataclass(slots=True)
class Check:
    name: str
    passed: bool
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


@dataclass(slots=True)
class CandidateResult:
    evidence: SupplierEvidence
    checks: list[Check] = field(default_factory=list)

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]

    @property
    def clean(self) -> bool:
        return not self.failed


@dataclass(slots=True)
class Resolution:
    status: S
    rationale: str
    missing_information: list[str]
    next_action: str
    review_required: bool


def is_evidence_based(requirement: TenderRequirement) -> bool:
    return bool(requirement.rule.get("evidence_types"))


def candidates(db: Session, supplier_id: str, requirement: TenderRequirement,
               restrict_to: set[str] | None = None) -> list[SupplierEvidence]:
    """Typed evidence for a requirement. `restrict_to` limits the search to the evidence actually included
    in an opened bid, so an authority-side check never reads beyond what the supplier submitted."""
    types = requirement.rule.get("evidence_types") or []
    if not types:
        return []
    stmt = select(SupplierEvidence).where(
        SupplierEvidence.organization_id == supplier_id, SupplierEvidence.evidence_type.in_(types),
        SupplierEvidence.verification_status != "rejected").order_by(SupplierEvidence.created_at)
    if restrict_to is not None:
        stmt = stmt.where(SupplierEvidence.id.in_(restrict_to))
    rows = list(db.scalars(stmt))
    item = requirement.rule.get("item")
    if item:
        rows = [r for r in rows if loose(str(r.attributes.get("item", ""))) == loose(item)]
    return rows


def run_checks(requirement: TenderRequirement, evidence: SupplierEvidence, profile: SupplierProfile | None,
               reference: date | None) -> CandidateResult:
    result = CandidateResult(evidence)
    rule, attrs = requirement.rule, evidence.attributes
    if evidence.expiry_date and reference:
        valid = evidence.expiry_date >= reference
        result.checks.append(Check(
            "validity_on_deadline", valid,
            f"valid until {evidence.expiry_date:%d %b %Y}; bid deadline {reference:%d %b %Y}" if valid else
            f"expired on {evidence.expiry_date:%d %b %Y}, before the bid deadline of {reference:%d %b %Y}"))
    if evidence.issued_to and profile:
        same = loose(evidence.issued_to) == loose(profile.legal_name)
        result.checks.append(Check(
            "legal_entity", same,
            "issued to the bidding entity" if same else
            f"issued to '{evidence.issued_to}', not to the bidder '{profile.legal_name}'"))
    check, value = rule.get("check"), rule.get("value")
    if check == "min_warranty_years":
        offered = attrs.get("warranty_years")
        ok = isinstance(offered, int | float) and offered >= value
        result.checks.append(Check(check, ok, f"certificate states {offered} year(s); tender requires at least {value}"
                                   if offered is not None else "warranty period is not stated on the certificate"))
    elif check == "holds_standard":
        held = str(attrs.get("standard", ""))
        ok = loose(held).startswith(loose(str(value)))
        result.checks.append(Check(check, ok, f"certificate is for {held or 'an unstated standard'}; tender requires {value}"))
    elif check == "bid_security_amount":
        amount = attrs.get("amount")
        ok = isinstance(amount, int | float) and amount >= value
        result.checks.append(Check(check, ok, f"instrument amount PKR {amount:,.0f}; required PKR {value:,.0f}"
                                   if isinstance(amount, int | float) else "amount is not stated on the instrument"))
    return result


def resolve(requirement: TenderRequirement, results: list[CandidateResult],
            corroboration: Corroboration | None, corroboration_error: str | None = None) -> Resolution:
    """Combine deterministic checks and the corroboration verdict into one controlled status."""
    wanted = ", ".join(t.replace("_", " ") for t in requirement.rule.get("evidence_types", [])) or "supporting evidence"
    if not results:
        return Resolution(S.MISSING, f"No {wanted} was found in the evidence library for this requirement.",
                          [wanted], f"Upload {wanted}.", requirement.mandatory)
    clean = [r for r in results if r.clean]
    if not clean:
        failed = [c for r in results for c in r.failed]
        names = {c.name for c in failed}
        detail = "; ".join(dict.fromkeys(c.detail for c in failed))
        if "legal_entity" in names:
            return Resolution(S.CONFLICTING, f"The evidence does not belong to the bidding entity: {detail}.",
                              ["Evidence issued to the bidder's own legal entity"],
                              "Provide the document in the bidder's own name or explain the relationship.", True)
        if names == {"validity_on_deadline"}:
            return Resolution(S.EXPIRED, f"The evidence is not valid on the bid deadline: {detail}.",
                              ["A document valid on the bid submission deadline"], "Renew the document and upload it.", True)
        return Resolution(S.PARTIALLY_COMPLIANT, f"The evidence falls short of the requirement: {detail}.",
                          ["Evidence meeting the stated threshold"], "Obtain evidence that meets the threshold.", True)
    if corroboration is None:
        return Resolution(S.REQUIRES_VERIFICATION,
                          "Evidence of the right type is on file and passes the rule checks, but its content could "
                          f"not be corroborated automatically ({corroboration_error or 'model unavailable'}).",
                          ["Human review of the document content"], "Review the document against the requirement.", True)
    reason = corroboration.reason.strip()
    if corroboration.verdict == "supports":
        if all(r.evidence.verification_status == "verified" for r in clean):
            return Resolution(S.COMPLIANT, reason, [], "No action needed.", False)
        return Resolution(S.REQUIRES_VERIFICATION,
                          f"{reason} The document is supplier-declared and has not been independently verified.",
                          ["Independent verification of the document"], "Verify the document with its issuer.", True)
    if corroboration.verdict == "unclear":
        return Resolution(S.REQUIRES_VERIFICATION, reason, corroboration.missing_information,
                          "Clarify or supplement the evidence.", True)
    return Resolution(S.PARTIALLY_COMPLIANT, reason, corroboration.missing_information,
                      "Provide evidence that fully establishes the requirement.", True)


def explicit_failure(mapping: EvidenceMapping) -> bool:
    """True only when a document itself states a value below a published threshold."""
    return mapping.status == S.PARTIALLY_COMPLIANT.value and any(
        c["name"] in EXPLICIT_THRESHOLD_CHECKS and not c["passed"] for c in mapping.checks)


def gate_result(mappings: list[EvidenceMapping], mandatory_keys: set[str]) -> tuple[GateResult, dict[str, list[str]]]:
    """Mandatory eligibility gate (spec 8.2): an explicit, document-stated shortfall fails the gate; missing,
    expired, conflicting or unverified evidence is pending human verification - never an automatic failure."""
    failed: list[str] = []
    pending: list[str] = []
    seen = set()
    for m in mappings:
        if m.req_key not in mandatory_keys:
            continue
        seen.add(m.req_key)
        if m.status in (S.COMPLIANT.value, S.NOT_APPLICABLE.value):
            continue
        (failed if explicit_failure(m) else pending).append(m.req_key)
    pending += sorted(mandatory_keys - seen)
    detail = {"failed": sorted(failed), "pending": sorted(pending)}
    if failed:
        return GateResult.FAILS, detail
    return (GateResult.PENDING if pending else GateResult.PASSES), detail


def current_mappings(db: Session, tender_id: str, supplier_id: str, version: int | None = None,
                     perspective: str = "supplier") -> list[EvidenceMapping]:
    stmt = select(EvidenceMapping).where(EvidenceMapping.tender_id == tender_id,
                                         EvidenceMapping.supplier_id == supplier_id,
                                         EvidenceMapping.perspective == perspective)
    stmt = stmt.where(EvidenceMapping.is_current.is_(True)) if version is None else stmt.where(
        EvidenceMapping.tender_version_number == version)
    return list(db.scalars(stmt.order_by(EvidenceMapping.req_key, EvidenceMapping.created_at)))


def readiness(mappings: list[EvidenceMapping], requirements: list[TenderRequirement],
              open_critical_findings: int) -> dict[str, Any]:
    """Transparent bid-readiness counts (no opaque confidence score)."""
    mandatory = {r.req_key for r in requirements if r.mandatory}
    by_key = {m.req_key: m for m in mappings}
    evidence_based = [r for r in requirements if is_evidence_based(r)]
    covered = [r for r in evidence_based if by_key.get(r.req_key) and by_key[r.req_key].supplier_evidence_ids]
    status_counts: dict[str, int] = {}
    for m in mappings:
        status_counts[m.status] = status_counts.get(m.status, 0) + 1
    gate, detail = gate_result(mappings, mandatory)

    def count(*statuses: S) -> int:
        return sum(1 for k in mandatory if by_key.get(k) and by_key[k].status in {s.value for s in statuses})

    return {
        "mandatory_total": len(mandatory),
        "mandatory_verified": count(S.COMPLIANT, S.NOT_APPLICABLE),
        "mandatory_missing": count(S.MISSING),
        "mandatory_expired": count(S.EXPIRED),
        "mandatory_conflicting": count(S.CONFLICTING),
        "mandatory_partial": count(S.PARTIALLY_COMPLIANT),
        "needing_human_review": sum(1 for m in mappings if m.review_required),
        "evidence_coverage": {"covered": len(covered), "total": len(evidence_based)},
        "open_critical_findings": open_critical_findings,
        "status_counts": status_counts,
        "gate_result": gate.value,
        "gate_detail": detail,
    }
