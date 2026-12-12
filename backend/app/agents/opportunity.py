"""Opportunity Intelligence Agent: how relevant is a tender to a supplier, and - separately - what does an
explicit screening of the mandatory conditions show?"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select, update

from app.agents.runtime import agent_task
from app.agents.state import WorkflowState, merge_summary
from app.core.tenant_scope import published_tenders
from app.db.models import OpportunityMatch, Organization, SupplierProfile, Tender
from app.db.session import session_scope
from app.llm import prompts
from app.llm.client import ModelUnavailable, get_llm
from app.llm.structured_output import StructuredOutputError, generate
from app.schemas.agents import OpportunityFit
from app.services import compliance_service, tender_service

AGENT = "Opportunity Intelligence Agent"


def _screen(db, tender: Tender, supplier_id: str) -> dict:
    """Explicit check of mandatory, evidence-based conditions. Never derived from semantic similarity."""
    requirements = [r for r in tender_service.requirements(db, tender)
                    if r.approved and r.mandatory and compliance_service.is_evidence_based(r)]
    if not requirements:
        return {"status": "not_screened",
                "note": "This tender's requirements have not been analysed and approved in TENDEROS yet, so "
                        "mandatory conditions could not be screened."}
    gaps = [{"req_key": r.req_key, "description": r.description} for r in requirements
            if not compliance_service.candidates(db, supplier_id, r)]
    return {"status": "gaps_found" if gaps else "no_gaps_found", "mandatory_checked": len(requirements),
            "without_evidence": gaps,
            "note": "Screening only: it shows whether evidence of the right type is on file for each mandatory "
                    "condition. It is not an eligibility decision."}


def match_opportunities(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "match_opportunities") as task, session_scope() as db:
        supplier_id = state["supplier_id"]
        profile = db.get(SupplierProfile, supplier_id)
        if profile is None:
            raise RuntimeError("Create the supplier profile before matching opportunities")
        ids = state.get("params", {}).get("tender_ids")
        organisation = db.get(Organization, supplier_id)
        stmt = select(Tender).where(published_tenders(organisation.name if organisation else None))
        tenders = list(db.scalars(stmt.where(Tender.id.in_(ids)) if ids else stmt))
        profile_text = (f"{profile.legal_name}. {profile.summary} Categories: {', '.join(profile.categories)}. "
                        f"Capabilities: {', '.join(profile.capabilities)}. Locations: {', '.join(profile.locations)}.")
        tender_text = {t.id: f"{t.title}. Buyer: {t.buyer_name}. Category: {t.category}. Location: {t.location}. "
                             f"Procedure: {t.procedure}. {t.description[:600]}" for t in tenders}
        similarity: dict[str, float] = {}
        try:
            vectors, _ = get_llm().embed([profile_text, *tender_text.values()])
            for tender, vector in zip(tenders, vectors[1:], strict=True):
                similarity[tender.id] = round(sum(a * b for a, b in zip(vectors[0], vector, strict=True)), 4)
            task.tool("embedding_similarity", "profile-to-tender cosine similarity (ranking signal only)")
        except ModelUnavailable:
            task.tool("embedding_similarity", "unavailable; ranking uses the model's relevance label only")
        def fit_for(tender: Tender):
            try:
                fit, meta = generate(OpportunityFit, system=prompts.OPPORTUNITY_SYSTEM,
                                     user=f"<tender>\n{tender_text[tender.id]}\n</tender>\n\n<supplier_profile>\n"
                                          f"{profile_text}\n</supplier_profile>",
                                     prompt_version=prompts.OPPORTUNITY_V, max_tokens=500)
                task.note_llm(meta)
                return tender, fit, meta
            except (ModelUnavailable, StructuredOutputError) as exc:
                task.tool("relevance_model", f"{tender.reference_number}: skipped ({type(exc).__name__})")
                return tender, None, None

        with ThreadPoolExecutor(max_workers=6) as pool:
            fits = list(pool.map(fit_for, tenders))
        matched = 0
        for tender, fit, meta in fits:
            if fit is None:
                continue
            db.execute(update(OpportunityMatch).where(
                OpportunityMatch.supplier_id == supplier_id, OpportunityMatch.tender_id == tender.id,
                OpportunityMatch.is_current.is_(True)).values(is_current=False))
            db.add(OpportunityMatch(
                supplier_id=supplier_id, tender_id=tender.id, relevance=fit.relevance,
                relevance_score=similarity.get(tender.id, 0.0), reasons_for=fit.reasons_for,
                reasons_against=fit.reasons_against, preparation_complexity=fit.preparation_complexity,
                eligibility_screening=_screen(db, tender, supplier_id), inference_mode=meta.mode))
            matched += 1
        task.finish(f"Ranked {matched} of {len(tenders)} open tender(s) against the supplier profile; mandatory "
                    "conditions screened separately where the tender has an approved requirements register",
                    matched=matched, tenders=len(tenders))
        return merge_summary(state, opportunities_matched=matched)
