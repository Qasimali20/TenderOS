"""Bid Preparation Agent: draft technical-bid sections strictly from the supplier's own valid evidence."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from app.agents import compliance
from app.agents.runtime import agent_task
from app.agents.state import WorkflowState, merge_summary
from app.db.models import Bid, SupplierEvidence, SupplierProfile, Tender
from app.db.session import session_scope
from app.llm import prompts
from app.llm.client import ModelUnavailable
from app.llm.structured_output import StructuredOutputError, generate
from app.schemas.agents import DraftSection
from app.services import compliance_service, evidence_service, tender_service

AGENT = "Bid Preparation Agent"
# (key, title, evidence types the section may draw on, what the section must cover)
SECTIONS: list[tuple[str, str, tuple[str, ...], str]] = [
    ("eligibility", "Bidder profile and eligibility",
     ("ntn_certificate", "gst_certificate", "active_taxpayer_status", "cnic", "company_registration",
      "non_blacklisting_undertaking", "quality_certificate", "bid_security"),
     "Who the bidder is, its registrations and the eligibility documents enclosed."),
    ("technical", "Technical compliance and warranty",
     ("oem_datasheet", "warranty_certificate", "manufacturer_authorization"),
     "The items offered (name each item with its offered model), the warranty offered and manufacturer "
     "authorization."),
    ("experience", "Relevant experience and past performance",
     ("completed_contract", "litigation_declaration", "current_contracts_statement"),
     "Completed contracts of a similar nature, contract performance history and current commitments."),
    ("financial", "Financial capacity", ("audited_financials",),
     "The financial position shown in the audited statements, using only the figures stated there."),
    ("support", "Staffing and after-sales support", ("staff_list", "office_proof"),
     "Technical staff for installation, commissioning and training, and after-sales support offices."),
]


def ensure_assessment(state: WorkflowState) -> dict:
    """Drafting needs a compliance matrix for the tender's current version; build one if it is missing."""
    with agent_task(state, compliance.AGENT, "ensure_compliance_matrix") as task, session_scope() as db:
        bid = db.get(Bid, state["bid_id"])
        tender = db.get(Tender, bid.tender_id)
        current = [m for m in compliance_service.current_mappings(db, tender.id, bid.supplier_id)
                   if m.tender_version_number == tender.current_version]
        if current:
            task.finish(f"Compliance matrix for tender version {tender.current_version} is up to date "
                        f"({len(current)} requirements)")
            return {}
        counts = compliance.assess_requirements(db, task, tender=tender, supplier_id=bid.supplier_id,
                                                run_id=state["run_id"], reason="Assessed for bid preparation")
        task.finish(f"Built the compliance matrix: {sum(counts.values())} requirement(s) assessed", status_counts=counts)
        return merge_summary(state, status_counts=counts)


def draft_sections(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "draft_sections") as task, session_scope() as db:
        bid = db.get(Bid, state["bid_id"])
        tender = db.get(Tender, bid.tender_id)
        profile = db.get(SupplierProfile, bid.supplier_id)
        mappings = compliance_service.current_mappings(db, tender.id, bid.supplier_id)
        requirements = {r.req_key: r for r in tender_service.requirements(db, tender)}
        # Evidence that failed a rule check (expired, wrong legal entity, below threshold) may not be relied on.
        invalid = {c["evidence_id"] for m in mappings for c in m.checks if not c["passed"]}
        library = [e for e in evidence_service.list_evidence(db, bid.supplier_id) if e.verification_status != "rejected"]
        usable = [e for e in library if e.id not in invalid]
        task.tool("evidence_filter", f"{len(usable)} of {len(library)} evidence items are usable; "
                  f"{len(invalid)} excluded for failing a rule check", excluded=sorted(invalid))

        def facts(e: SupplierEvidence) -> str:
            attributes = {k: v for k, v in e.attributes.items() if k != "page_start"}
            text = evidence_service.evidence_text(db, e)
            return (f"<evidence id=\"{e.id}\" type=\"{e.evidence_type}\" title=\"{e.title}\" issuer=\"{e.issuer or ''}\" "
                    f"valid_until=\"{e.expiry_date or 'n/a'}\">\nstated facts: {json.dumps(attributes, default=str)}\n"
                    f"text: {text[:500 if e.evidence_type == 'oem_datasheet' else 900]}\n</evidence>")

        prepared = []
        for key, title, types, brief in SECTIONS:
            items = [e for e in usable if e.evidence_type in types]
            relevant = [r for r in requirements.values()
                        if set(r.rule.get("evidence_types", [])) & set(types)]
            gaps = [f"{m.req_key}: {requirements[m.req_key].description} (status: {m.status.replace('_', ' ')})"
                    for m in mappings if m.req_key in {r.req_key for r in relevant}
                    and m.status in ("missing", "expired", "conflicting", "partially_compliant")]
            prepared.append((key, title, brief, items, relevant, gaps, [facts(e) for e in items]))

        def run(item) -> dict:
            key, title, brief, items, relevant, gaps, fact_blocks = item
            if not items:
                return {"key": key, "title": title, "status": "draft", "paragraphs": [],
                        "questions": [f"No usable evidence is on file for '{title}'. What should this section rely on?"]}
            needs = "\n".join(f"- {r.req_key}: {r.description}" for r in relevant[:25])
            user = (f"TENDER: {tender.title} ({tender.reference_number}), procuring agency {tender.buyer_name}\n"
                    f"BIDDER: {profile.legal_name}\nSECTION: {title}\nCOVER: {brief}\n\nTENDER REQUIREMENTS THIS SECTION "
                    f"ANSWERS:\n{needs}\n\nKNOWN GAPS (do not paper over these; ask the supplier about them):\n"
                    + ("\n".join(f"- {g}" for g in gaps) or "- none") + "\n\nEVIDENCE:\n" + "\n".join(fact_blocks)[:11000])
            try:
                draft, meta = generate(DraftSection, system=prompts.DRAFT_SYSTEM, user=user,
                                       prompt_version=prompts.DRAFT_V, max_tokens=1500)
                task.note_llm(meta)
            except (ModelUnavailable, StructuredOutputError) as exc:
                return {"key": key, "title": title, "status": "draft", "paragraphs": [],
                        "questions": [f"Drafting unavailable for this section ({type(exc).__name__})."]}
            valid = {e.id for e in items}
            paragraphs = []
            for claim in draft.paragraphs:
                cited = [i for i in claim.evidence_ids if i in valid]  # citations to unknown ids are dropped
                paragraphs.append({"text": claim.text.strip(), "evidence_ids": cited, "support": "unchecked",
                                   "reason": "" if cited else "No valid evidence cited."})
            return {"key": key, "title": title, "status": "draft", "paragraphs": paragraphs,
                    "questions": list(draft.questions_for_supplier)}

        with ThreadPoolExecutor(max_workers=5) as pool:
            sections = list(pool.map(run, prepared))
        bid.draft_sections = sections
        bid.questions = [q for s in sections for q in s.pop("questions", [])]
        bid.tender_version_number = tender.current_version
        bid.stale_reason = None
        paragraphs = sum(len(s["paragraphs"]) for s in sections)
        task.finish(f"Drafted {len(sections)} section(s), {paragraphs} evidence-cited statement(s), "
                    f"{len(bid.questions)} question(s) for the supplier. All content is DRAFT until approved.",
                    sections=len(sections), statements=paragraphs, questions=len(bid.questions))
        return merge_summary(state, draft_statements=paragraphs)

