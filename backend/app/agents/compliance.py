"""Compliance Agent: map approved tender requirements to one supplier's evidence.

Statuses are decided by `compliance_service.resolve` (deterministic). The model only reads the candidate
documents and says whether their text supports the requirement.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agents.runtime import TaskHandle, agent_task
from app.agents.state import WorkflowState, merge_summary, principal_of
from app.core import audit
from app.db.enums import ComplianceStatus, Severity
from app.db.models import (
    EvidenceMapping,
    IntegrityFinding,
    SupplierEvidence,
    SupplierProfile,
    Tender,
    TenderRequirement,
)
from app.db.session import session_scope
from app.llm import prompts
from app.llm.client import ModelUnavailable
from app.llm.structured_output import StructuredOutputError, generate
from app.schemas.agents import Corroboration
from app.services import compliance_service, evidence_service, rules, tender_service
from app.services.text_utils import excerpt_on_page

AGENT = "Compliance Agent"
PROCEDURAL_NOTE = ("Procedural condition with no documentary evidence to map. It is confirmed in the bid form "
                   "and submission checklist.")


@dataclass(slots=True)
class _Job:
    requirement: TenderRequirement
    results: list[compliance_service.CandidateResult]
    texts: dict[str, str]
    corroboration: Corroboration | None = None
    error: str | None = None
    mode: str = "deterministic"


def _corroborate(job: _Job, task: TaskHandle) -> None:
    clean = [r for r in job.results if r.clean][:4]
    if not clean:
        return
    req = job.requirement
    spec = req.rule.get("specification")
    budget = 5200 if len(clean) == 1 else 1800
    evidence = "\n\n".join(
        f"<evidence id=\"{r.evidence.id}\" type=\"{r.evidence.evidence_type}\" title=\"{r.evidence.title}\">\n"
        f"{job.texts[r.evidence.id][:budget]}\n</evidence>" for r in clean)
    user = (f"REQUIREMENT {req.req_key} ({req.requirement_type}, {'mandatory' if req.mandatory else 'scored'}):\n"
            f"{req.description}\nTender wording: \"{req.source_excerpt}\"\n"
            + (f"Full required specification for the item:\n{spec}\n\nCompare every stated parameter. If the "
               "evidence states a value below a required minimum, or omits a required feature, the verdict is "
               "partially_supports and the reason must name the parameter. Clauses that oblige the bidder to "
               "submit a separate document (for example a Manufacturer Authorization Letter) are checked under "
               "their own requirement against that document: do not lower the verdict because the datasheet does "
               "not contain it.\n" if spec else "")
            + ("This is a SCORED criterion, not a pass/fail condition. The verdict is `supports` when the evidence "
               "is the kind of document the criterion asks for and states the relevant facts, whatever marks those "
               "facts would earn; scoring is done separately.\n" if req.requirement_type == "evaluation" else "")
            + f"\nSUPPLIER EVIDENCE:\n{evidence}")
    try:
        job.corroboration, meta = generate(Corroboration, system=prompts.CORROBORATE_SYSTEM, user=user,
                                           prompt_version=prompts.CORROBORATE_V, max_tokens=1200 if spec else 500,
                                           tier="reasoning" if spec else "default")
        task.note_llm(meta)
        job.mode = meta.mode
    except (ModelUnavailable, StructuredOutputError) as exc:
        job.error = f"{type(exc).__name__}"


def assess_requirements(db: Session, task: TaskHandle, *, tender: Tender, supplier_id: str, run_id: str,
                        req_keys: set[str] | None = None, reason: str | None = None,
                        perspective: str = "supplier", bid_id: str | None = None,
                        restrict_to: set[str] | None = None) -> dict[str, int]:
    """Assess (or reassess a subset of) the current version's approved requirements for one supplier.
    Previous results are kept: superseded rows are flagged, never deleted."""
    profile = db.get(SupplierProfile, supplier_id)
    reference = tender.deadline.date() if tender.deadline else None
    requirements = [r for r in tender_service.requirements(db, tender)
                    if r.approved and (req_keys is None or r.req_key in req_keys)]
    jobs: list[_Job] = []
    for req in requirements:
        found = compliance_service.candidates(db, supplier_id, req, restrict_to)
        results = [compliance_service.run_checks(req, e, profile, reference) for e in found]
        jobs.append(_Job(req, results, {e.id: evidence_service.evidence_text(db, e) for e in found}))
    task.tool("evidence_lookup", f"typed evidence lookup for {len(jobs)} requirement(s) in the supplier's own library",
              with_candidates=sum(bool(j.results) for j in jobs))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda j: _corroborate(j, task), jobs))

    counts: dict[str, int] = {}
    injected: dict[str, tuple[SupplierEvidence, str]] = {}
    for job in jobs:
        req = job.requirement
        if not compliance_service.is_evidence_based(req):
            resolution = compliance_service.Resolution(ComplianceStatus.NOT_APPLICABLE, PROCEDURAL_NOTE, [], "", False)
        else:
            resolution = compliance_service.resolve(req, job.results, job.corroboration, job.error)
        refs = []
        for result in job.results:
            e = result.evidence
            excerpt = ""
            if job.corroboration and job.corroboration.supporting_excerpt and excerpt_on_page(
                    job.corroboration.supporting_excerpt, job.texts[e.id])[0]:
                excerpt = job.corroboration.supporting_excerpt[:400]
            refs.append({"evidence_id": e.id, "document_id": e.document_id, "page": evidence_service.evidence_page(e),
                         "title": e.title, "excerpt": excerpt})
            for hit in rules.find_injections(job.texts[e.id]):
                injected.setdefault(f"{e.id}:{hit[:60]}", (e, hit))
        db.execute(update(EvidenceMapping).where(
            EvidenceMapping.tender_id == tender.id, EvidenceMapping.supplier_id == supplier_id,
            EvidenceMapping.req_key == req.req_key, EvidenceMapping.is_current.is_(True),
            EvidenceMapping.perspective == perspective,
        ).values(is_current=False, superseded_reason=reason or "Reassessed"))
        db.add(EvidenceMapping(
            tender_id=tender.id, tender_version_number=tender.current_version, requirement_id=req.id,
            req_key=req.req_key, supplier_id=supplier_id, perspective=perspective, bid_id=bid_id,
            supplier_evidence_ids=[r.evidence.id for r in job.results], evidence_refs=refs,
            status=resolution.status.value, rationale=resolution.rationale,
            checks=[{**c.as_dict(), "evidence_id": r.evidence.id} for r in job.results for c in r.checks],
            missing_information=resolution.missing_information, next_action=resolution.next_action,
            review_required=resolution.review_required, workflow_run_id=run_id, inference_mode=job.mode))
        counts[resolution.status.value] = counts.get(resolution.status.value, 0) + 1
    if perspective == "supplier":
        _screen_library(db, tender, supplier_id, run_id, injected)
    return counts


def _screen_library(db: Session, tender: Tender, supplier_id: str, run_id: str,
                    injected: dict[str, tuple[SupplierEvidence, str]]) -> None:
    """Every document in the supplier's library is screened for instruction-like text, mapped or not."""
    for evidence in evidence_service.list_evidence(db, supplier_id):
        for hit in rules.find_injections(evidence_service.evidence_text(db, evidence)):
            injected.setdefault(f"{evidence.id}:{hit[:60]}", (evidence, hit))
    existing = {f.evidence_refs[0].get("evidence_id") for f in db.scalars(select(IntegrityFinding).where(
        IntegrityFinding.tender_id == tender.id, IntegrityFinding.visibility_org_id == supplier_id,
        IntegrityFinding.category == "prompt_injection", IntegrityFinding.is_current.is_(True))) if f.evidence_refs}
    for evidence, hit in injected.values():
        if evidence.id in existing:
            continue
        existing.add(evidence.id)
        db.add(IntegrityFinding(
            visibility_org_id=supplier_id, tender_id=tender.id, scope="bid_draft", severity=Severity.HIGH.value,
            category="prompt_injection", affected_object=f"evidence:{evidence.id}",
            description=f"'{evidence.title}' contains text that tries to instruct an AI system. It was treated as "
                        "data and ignored; it had no effect on any status.",
            evidence_refs=[{"evidence_id": evidence.id, "document_id": evidence.document_id,
                            "page": evidence_service.evidence_page(evidence), "excerpt": hit[:300]}],
            recommended_action="Remove the instruction text from the document before submitting it.",
            detector="rule", workflow_run_id=run_id))


def map_evidence(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "map_evidence") as task, session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        params = state.get("params", {})
        keys = set(params["req_keys"]) if params.get("req_keys") else None
        counts = assess_requirements(db, task, tender=tender, supplier_id=state["supplier_id"],
                                     run_id=state["run_id"], req_keys=keys, reason=params.get("reason"))
        total = sum(counts.values())
        task.finish(f"Assessed {total} requirement(s): " + ", ".join(f"{v} {k.replace('_', ' ')}"
                                                                     for k, v in sorted(counts.items())),
                    status_counts=counts, tender_version=tender.current_version)
        return merge_summary(state, status_counts=counts)


def gate_summary(state: WorkflowState) -> dict:
    """Deterministic mandatory-gate screening over the mappings just produced."""
    with agent_task(state, "Eligibility Rule Engine", "mandatory_gate", kind="deterministic") as task, \
            session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        requirements = [r for r in tender_service.requirements(db, tender) if r.approved]
        mappings = compliance_service.current_mappings(db, tender.id, state["supplier_id"])
        open_critical = len(db.scalars(select(IntegrityFinding.id).where(
            IntegrityFinding.tender_id == tender.id, IntegrityFinding.visibility_org_id == state["supplier_id"],
            IntegrityFinding.is_current.is_(True), IntegrityFinding.status == "open",
            IntegrityFinding.severity.in_(("critical", "high")))).all())
        report = compliance_service.readiness(mappings, requirements, open_critical)
        audit.record(db, principal_of(state), "SUPPLIER_COMPLIANCE_ASSESSED", "tender", tender.id,
                     workflow_run_id=state["run_id"],
                     metadata={"tender_version": tender.current_version, "gate_result": report["gate_result"],
                               "status_counts": report["status_counts"]})
        task.finish(f"Mandatory gate: {report['gate_result'].replace('_', ' ')} - "
                    f"{report['mandatory_verified']}/{report['mandatory_total']} mandatory requirements verified, "
                    f"{report['needing_human_review']} item(s) need human review", **report)
        return merge_summary(state, readiness=report)
