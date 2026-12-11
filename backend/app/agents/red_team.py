"""Red Team / Integrity Agent: challenge a bid or an evaluation.

Rule-based detectors come first (arithmetic, validity dates, legal entity, contradictions, missing mandatory
items, instruction-like text). The model adds claim checking and a bounded critique. Findings are advice for
humans; they never change a status or a score by themselves.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import update

from app.agents.runtime import TaskHandle, agent_task
from app.agents.state import WorkflowState, merge_summary
from app.db.enums import ComplianceStatus as S
from app.db.enums import Severity
from app.db.models import Bid, EvidenceMapping, IntegrityFinding, SupplierEvidence, Tender, TenderRequirement
from app.db.session import session_scope
from app.llm import prompts
from app.llm.client import ModelUnavailable
from app.llm.structured_output import StructuredOutputError, generate
from app.schemas.agents import ClaimCheck, Critique
from app.services import compliance_service, evidence_service, rules, scoring_service, tender_service
from app.services.text_utils import loose

AGENT = "Red Team / Integrity Agent"
_SPECULATIVE = re.compile(r"\b(may|might|could|possibly|likely|suggests?|appears? to|potentially|if the)\b", re.I)


def _finding(severity: Severity, category: str, description: str, action: str, *, affected: str,
             req_key: str | None = None, refs: list[dict[str, Any]] | None = None, detector: str = "rule") -> dict[str, Any]:
    return {"severity": severity.value, "category": category, "description": description,
            "recommended_action": action, "affected_object": affected, "req_key": req_key,
            "evidence_refs": refs or [], "detector": detector}


def _ref(evidence: SupplierEvidence, excerpt: str = "") -> dict[str, Any]:
    return {"evidence_id": evidence.id, "document_id": evidence.document_id,
            "page": evidence_service.evidence_page(evidence), "title": evidence.title, "excerpt": excerpt}


def price_findings(bid: Bid) -> list[dict[str, Any]]:
    out = []
    for c in scoring_service.corrected_schedule(bid.price_schedule, bid.declared_total)["corrections"]:
        out.append(_finding(
            Severity.HIGH, "incorrect_arithmetic",
            f"Price schedule arithmetic error - {c['item']}: quoted PKR {c['quoted_total']:,.0f}, but the "
            f"calculation gives PKR {c['corrected_total']:,.0f} (difference PKR {c['difference']:,.0f}). "
            f"Under {c['rule']}.",
            "Correct the price schedule so every line total equals unit price x quantity and the bid total "
            "equals the sum of the lines.", affected="price_schedule"))
    return out


def contract_contradictions(evidence: list[SupplierEvidence]) -> list[dict[str, Any]]:
    groups: dict[str, list[SupplierEvidence]] = {}
    for item in evidence:
        if item.evidence_type == "completed_contract" and item.attributes.get("client"):
            groups.setdefault(loose(str(item.attributes["client"])), []).append(item)
    out = []
    for rows in groups.values():
        values = sorted({r.attributes.get("value_pkr") for r in rows if r.attributes.get("value_pkr") is not None})
        if len(values) > 1:
            out.append(_finding(
                Severity.HIGH, "contradiction",
                f"The contract with {rows[0].attributes['client']} is stated with different values in different "
                f"documents: {' vs '.join(f'PKR {v:,.0f}' for v in values)}.",
                "Reconcile the contract value and provide one consistent, verifiable record.",
                affected="evidence", refs=[_ref(r) for r in rows]))
    return out


def mapping_findings(mappings: list[EvidenceMapping], requirements: dict[str, TenderRequirement],
                     evidence: dict[str, SupplierEvidence]) -> list[dict[str, Any]]:
    out = []
    for m in mappings:
        req = requirements.get(m.req_key)
        if req is None:
            continue
        refs = [_ref(evidence[i]) for i in m.supplier_evidence_ids if i in evidence]
        severity = Severity.CRITICAL if req.mandatory else Severity.MEDIUM
        if m.status == S.EXPIRED.value:
            out.append(_finding(severity, "expired_document", f"{m.req_key}: {m.rationale}", m.next_action,
                                affected="evidence", req_key=m.req_key, refs=refs))
        elif m.status == S.CONFLICTING.value:
            out.append(_finding(severity, "entity_mismatch", f"{m.req_key}: {m.rationale}", m.next_action,
                                affected="evidence", req_key=m.req_key, refs=refs))
        elif m.status == S.MISSING.value and req.mandatory:
            out.append(_finding(Severity.CRITICAL, "missing_mandatory",
                                f"{m.req_key}: mandatory requirement has no supporting evidence - {req.description}",
                                m.next_action, affected="bid", req_key=m.req_key))
        elif m.status == S.PARTIALLY_COMPLIANT.value and req.mandatory:
            out.append(_finding(Severity.HIGH, "evidence_mismatch", f"{m.req_key}: {m.rationale}", m.next_action,
                                affected="evidence", req_key=m.req_key, refs=refs))
    return out


def injection_findings(db, evidence: list[SupplierEvidence]) -> list[dict[str, Any]]:
    out = []
    for item in evidence:
        hits = rules.find_injections(evidence_service.evidence_text(db, item))
        if hits:
            out.append(_finding(
                Severity.HIGH, "prompt_injection",
                f"'{item.title}' contains text that tries to instruct an AI system or evaluator. It was treated "
                "as data and had no effect on any status or score.",
                "Disregard the instruction text; consider asking the bidder to explain it.",
                affected=f"evidence:{item.id}", refs=[_ref(item, hits[0][:300])]))
    return out


def store(db, findings: list[dict[str, Any]], *, visibility_org_id: str, tender_id: str, bid_id: str | None,
          scope: str, run_id: str) -> int:
    """Replace the current findings of this scope for this bid (history is kept with is_current = False)."""
    db.execute(update(IntegrityFinding).where(
        IntegrityFinding.visibility_org_id == visibility_org_id, IntegrityFinding.tender_id == tender_id,
        IntegrityFinding.bid_id == bid_id, IntegrityFinding.scope == scope,
        IntegrityFinding.is_current.is_(True)).values(is_current=False))
    seen = set()
    for f in findings:
        key = (f["category"], f["description"][:120])
        if key in seen:
            continue
        seen.add(key)
        db.add(IntegrityFinding(visibility_org_id=visibility_org_id, tender_id=tender_id, bid_id=bid_id, scope=scope,
                                workflow_run_id=run_id, **f))
    return len(seen)


def _check_claims(db, bid: Bid, evidence: dict[str, SupplierEvidence], task: TaskHandle) -> list[dict[str, Any]]:
    """Every sentence of the draft must be backed by the evidence it cites."""
    sections = [dict(s, paragraphs=[dict(p) for p in s["paragraphs"]]) for s in bid.draft_sections]
    jobs = [(s, p) for s in sections for p in s["paragraphs"]]
    texts = {i: evidence_service.evidence_text(db, e) for i, e in evidence.items()}

    def run(job: tuple[dict, dict]) -> None:
        _, paragraph = job
        cited = [i for i in paragraph.get("evidence_ids", []) if i in evidence]
        if not cited:
            paragraph.update(support="no", reason="No evidence is cited for this statement.")
            return
        budget = max(450, 7200 // len(cited))  # every cited document is shown, sharing one budget
        body = "\n\n".join(f"<evidence id=\"{i}\" title=\"{evidence[i].title}\">\n{texts[i][:budget]}\n</evidence>"
                           for i in cited[:16])
        try:
            check, meta = generate(ClaimCheck, system=prompts.CLAIM_CHECK_SYSTEM,
                                   user=f"SENTENCE: {paragraph['text']}\n\nCITED EVIDENCE:\n{body}",
                                   prompt_version=prompts.CLAIM_CHECK_V, max_tokens=250)
            task.note_llm(meta)
            paragraph.update(support=check.supported, reason=check.reason)
        except (ModelUnavailable, StructuredOutputError) as exc:
            paragraph.update(support="unchecked", reason=f"Claim check unavailable ({type(exc).__name__}).")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(run, jobs))
    bid.draft_sections = sections
    out = []
    for section, paragraph in jobs:
        if paragraph["support"] in ("no", "partly"):
            out.append(_finding(
                Severity.HIGH if paragraph["support"] == "no" else Severity.MEDIUM, "unsupported_claim",
                f"Draft section '{section['title']}': \"{paragraph['text'][:220]}\" - {paragraph['reason']}",
                "Correct the statement or add evidence that states it.", affected=f"draft:{section['key']}",
                refs=[_ref(evidence[i]) for i in paragraph.get("evidence_ids", []) if i in evidence],
                detector="model"))
    return out


def _critique(system: str, version: str, user: str, valid_refs: set[str], task: TaskHandle,
              affected: str) -> list[dict[str, Any]]:
    try:
        critique, meta = generate(Critique, system=system, user=user, prompt_version=version, tier="reasoning",
                                  max_tokens=1200)
        task.note_llm(meta)
    except (ModelUnavailable, StructuredOutputError) as exc:
        task.tool("critique_model", f"skipped ({type(exc).__name__}); rule-based findings still apply")
        return []
    out = []
    discarded = 0
    for f in critique.findings[:3]:
        # Discard a critique that cannot be tied to a real object, or that is stated as speculation.
        if f.reference not in valid_refs or _SPECULATIVE.search(f.description):
            discarded += 1
            continue
        out.append(_finding(Severity(f.severity), f.category, f.description, f.recommended_action,
                            affected=affected, req_key=f.reference if f.reference.startswith("REQ-") else None,
                            detector="model"))
    task.tool("critique_filter", "model critique kept only when tied to a real object and stated as fact",
              kept=len(out), discarded=discarded + max(0, len(critique.findings) - 3))
    return out


def review_bid_draft(state: WorkflowState) -> dict:
    """Supplier-side review before submission. Findings are visible to the supplier only."""
    with agent_task(state, AGENT, "red_team_review") as task, session_scope() as db:
        bid = db.get(Bid, state["bid_id"])
        tender = db.get(Tender, bid.tender_id)
        evidence = {e.id: e for e in evidence_service.list_evidence(db, bid.supplier_id)}
        requirements = {r.req_key: r for r in tender_service.requirements(db, tender)}
        mappings = compliance_service.current_mappings(db, tender.id, bid.supplier_id)
        findings = (price_findings(bid) + contract_contradictions(list(evidence.values()))
                    + mapping_findings(mappings, requirements, evidence))
        task.tool("rule_detectors", "arithmetic, validity dates, legal entity, contradictions, missing mandatory",
                  findings=len(findings))
        claim_findings = _check_claims(db, bid, evidence, task)
        task.tool("claim_checker", "each draft sentence checked against the evidence it cites",
                  unsupported=len(claim_findings))
        matrix = "\n".join(f"{m.req_key} [{m.status}] {requirements[m.req_key].description[:110]} | evidence: "
                           f"{', '.join(r['title'] for r in m.evidence_refs)[:120] or 'none'}"
                           for m in mappings if m.req_key in requirements and m.status != S.NOT_APPLICABLE.value)
        known = "\n".join(f"- {f['description'][:160]}" for f in findings + claim_findings) or "- none"
        model_findings = _critique(
            prompts.CRITIQUE_BID_SYSTEM, prompts.CRITIQUE_BID_V,
            f"COMPLIANCE MATRIX:\n{matrix[:9000]}\n\nKNOWN FINDINGS:\n{known[:3000]}",
            set(requirements) | set(evidence), task, "bid")
        total = store(db, findings + claim_findings + model_findings, visibility_org_id=bid.supplier_id,
                      tender_id=tender.id, bid_id=bid.id, scope="bid_draft", run_id=state["run_id"])
        task.finish(f"{total} finding(s): {len(findings)} from rules, {len(claim_findings)} unsupported claim(s), "
                    f"{len(model_findings)} from model critique", findings=total)
        return merge_summary(state, red_team_findings=total)
