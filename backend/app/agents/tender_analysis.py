"""Tender Analysis Agent: tender documents -> structured, cited requirements register and rubric proposal."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import delete, select

from app.agents.runtime import agent_task
from app.agents.state import WorkflowState, merge_summary, principal_of
from app.core import audit
from app.db.enums import ExtractionStatus, RubricStatus, Severity, TenderStatus
from app.db.models import (
    Approval,
    Document,
    DocumentPage,
    EvaluationCriterion,
    EvaluationRubric,
    IntegrityFinding,
    Tender,
    TenderRequirement,
)
from app.db.session import session_scope
from app.document_processing.chunking import clean_page_text
from app.document_processing.structure import parse_item_specifications, parse_required_registrations
from app.llm import prompts
from app.llm.client import ModelUnavailable, get_llm
from app.llm.structured_output import StructuredOutputError, generate
from app.schemas.agents import ContradictionReport, RubricExtraction, SectionExtraction
from app.services import rules, tender_service
from app.services.text_utils import excerpt_on_page, loose, similarity

AGENT = "Tender Analysis Agent"
# Sections that carry procurement-specific content. Standard ITB / GCC clauses and blank forms are skipped
# (and reported as skipped) so the model's attention goes where this tender differs from the template.
_SPECIFIC = re.compile(
    r"request for bids|invitation|data sheet|eligib|evaluation|qualification|items/lot|specification|"
    r"price schedule|schedule of requirements|corrigendum|addendum|amendment|scope", re.I)
_ITEM_SPEC = re.compile(r"specification", re.I)
_PLACEHOLDER = re.compile(r"\[(enter|insert|tick|indicate|name,)\b", re.I)
_EVALUATION = re.compile(r"evaluation criteria|qualification criteria|scoring", re.I)
_NON_RESPONSIVE = re.compile(r"non-?\s?responsive", re.I)
MAX_PAGES = 60


def _tender_pages(db, tender: Tender) -> list[tuple[Document, DocumentPage]]:
    current = tender_service.version(db, tender)
    if not current.source_document_ids:
        return []
    rows = list(db.execute(
        select(Document, DocumentPage).join(DocumentPage, DocumentPage.document_id == Document.id)
        .where(Document.id.in_(current.source_document_ids))
        .order_by(Document.created_at, DocumentPage.page_number)))
    # The bidding document is the authority on requirements. Sources that publish only a notice (World Bank,
    # TED) are analysed from that notice; an advertisement is never mixed in when a bidding document exists.
    bidding = [row for row in rows if row[0].classification == "tender_document"]
    return bidding or [row for row in rows if row[0].classification == "tender_notice"]


def _groups(pages: list[tuple[Document, DocumentPage]], budget: int) -> list[list[tuple[Document, DocumentPage]]]:
    """Consecutive pages of one section, packed up to a character budget, so the model sees a section whole."""
    groups: list[list[tuple[Document, DocumentPage]]] = []
    size = 0
    for doc, page in pages:
        same = groups and groups[-1][-1][0].id == doc.id and groups[-1][-1][1].section == page.section
        if not same or size + page.char_count > budget:
            groups.append([])
            size = 0
        groups[-1].append((doc, page))
        size += page.char_count
    return groups


def extract_requirements(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "extract_requirements") as task, session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        current = tender_service.version(db, tender)
        public = tender_service.is_public_source(tender)
        if public and tender_service.requirements(db, tender):
            raise RuntimeError("This public notice already has a requirements register")
        if current.status != "draft" and not public:
            raise RuntimeError("This tender version is approved and immutable; use an amendment")
        pages = _tender_pages(db, tender)
        if not pages:
            raise RuntimeError("The tender has no processed documents to analyse")

        # 1. Item specifications: recognised structurally, no model involved.
        spec_pages = [(d, p) for d, p in pages if p.section and _ITEM_SPEC.search(p.section)]
        items = parse_item_specifications([(p.page_number, p.text) for _, p in spec_pages])
        spec_doc = spec_pages[0][0] if spec_pages else None
        parsed_spec_pages = {p.page_number for _, p in spec_pages} if items else set()
        task.tool("item_specification_parser", f"{len(items)} item specification block(s) parsed structurally",
                  pages=sorted(parsed_spec_pages))

        # 2. Everything else that is specific to this tender: section by section through the model.
        has_sections = any(p.section for _, p in pages)
        selected = [(d, p) for d, p in pages
                    if p.char_count >= 120 and p.page_number not in parsed_spec_pages
                    and (not has_sections or p.section is None or _SPECIFIC.search(p.section))][:MAX_PAGES]
        skipped = sorted({p.section for _, p in pages if p.section and not _SPECIFIC.search(p.section)})
        llm = get_llm()
        strong = llm.reasoning_endpoint is not llm.chat_endpoint
        groups = _groups(selected, budget=22000 if strong else 7000)
        task.tool("section_selector", f"{len(selected)} of {len(pages)} pages in {len(groups)} section group(s) "
                  "carry tender-specific content", skipped_standard_sections=skipped)

        def run(group: list[tuple[Document, DocumentPage]]) -> tuple[list, SectionExtraction | None, str | None]:
            body = "\n\n".join(f"[Page {p.page_number}]\n{clean_page_text(p.text)}" for _, p in group)
            label = f"pp{group[0][1].page_number}-{group[-1][1].page_number}"
            user = (f"Tender: {tender.title}\nDocument: {group[0][0].original_filename}\n"
                    f"Section: {group[0][1].section or 'n/a'}\n\n<section_text>\n{body}\n</section_text>")
            try:
                parsed, meta = generate(SectionExtraction, system=prompts.REQUIREMENTS_SYSTEM, user=user,
                                        prompt_version=prompts.REQUIREMENTS_V, tier="reasoning", max_tokens=6000)
                task.note_llm(meta)
                return group, parsed, None
            except (ModelUnavailable, StructuredOutputError) as exc:
                return group, None, f"{label}: {type(exc).__name__}: {str(exc)[:120]}"

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(run, groups))
        failures = [err for *_, err in results if err]
        if groups and len(failures) == len(results):
            raise ModelUnavailable(f"requirement extraction failed on every section ({failures[0]})")

        # Re-analysis of a draft version replaces the previous unapproved extraction.
        db.execute(delete(TenderRequirement).where(TenderRequirement.tender_version_id == current.id))
        db.execute(delete(IntegrityFinding).where(IntegrityFinding.tender_id == tender.id,
                                                  IntegrityFinding.scope == "tender_document"))
        drafts: list[TenderRequirement] = []
        seen: set[str] = set()
        injections: list[tuple[Document, DocumentPage, str]] = []
        for doc, page in pages:  # screen every page, including the ones not sent to the model
            injections += [(doc, page, hit) for hit in rules.find_injections(page.text)]
        for group, parsed, _ in results:
            if parsed is None:
                continue
            by_number = {p.page_number: (d, p) for d, p in group}
            for text in parsed.suspicious_instructions:
                injections += [(d, p, text) for d, p in group if excerpt_on_page(text, p.text)[0]][:1]
            for item in parsed.requirements:
                fingerprint = loose(item.source_excerpt)[:160]
                if len(fingerprint) < 12 or fingerprint in seen or _PLACEHOLDER.search(item.source_excerpt):
                    continue
                seen.add(fingerprint)
                doc, page = by_number.get(item.page_number, group[0])
                if not excerpt_on_page(item.source_excerpt, page.text)[0]:
                    # the model cited the wrong page of the group: use the page the excerpt is really on
                    doc, page = next(((d, p) for d, p in group if excerpt_on_page(item.source_excerpt, p.text)[0]),
                                     (doc, page))
                drafts.append(TenderRequirement(
                    tender_id=tender.id, tender_version_id=current.id, req_key="",
                    description=item.description.strip(), source_excerpt=item.source_excerpt.strip(),
                    requirement_type=item.requirement_type, mandatory=item.mandatory,
                    rule=rules.mine_rule(item.source_excerpt, requirement_type=item.requirement_type,
                                         evidence_types=list(item.evidence_types)),
                    source_document_id=doc.id, page_number=page.page_number, section=page.section,
                    extraction_status=ExtractionStatus.NEEDS_REVIEW.value, review_note=item.ambiguity))
        for spec in items:
            drafts.append(TenderRequirement(
                tender_id=tender.id, tender_version_id=current.id, req_key="",
                description=f"The offered {spec.item} must meet the published technical specification.",
                source_excerpt=spec.excerpt,
                requirement_type="technical", mandatory=True,
                rule={"check": "item_specification", "item": spec.item, "unspsc": spec.unspsc,
                      "specification": spec.specification, "evidence_types": ["oem_datasheet"]},
                source_document_id=spec_doc.id, page_number=spec.page_number,
                section=next((p.section for _, p in spec_pages if p.page_number == spec.page_number), None),
                extraction_status=ExtractionStatus.NEEDS_REVIEW.value))
        # Required registrations listed as a block on the eligibility page: one requirement each.
        for doc, page in pages:
            for line in parse_required_registrations(page.text) if page.section and "eligib" in page.section.lower() else []:
                rule = rules.mine_rule(line, requirement_type="registration", evidence_types=[])
                covered = any(d.page_number == page.page_number and set(d.rule.get("evidence_types", []))
                              & set(rule["evidence_types"]) for d in drafts)
                if rule["evidence_types"] and not covered:
                    drafts.append(TenderRequirement(
                        tender_id=tender.id, tender_version_id=current.id, req_key="",
                        description=f"The bidder must hold the required registration: {line}.",
                        source_excerpt=line, requirement_type="registration", mandatory=True, rule=rule,
                        source_document_id=doc.id, page_number=page.page_number, section=page.section,
                        extraction_status=ExtractionStatus.NEEDS_REVIEW.value))
        drafts.sort(key=lambda r: (r.page_number or 0))
        for index, row in enumerate(drafts, start=1):
            row.req_key = f"REQ-{index:03d}"
        db.add_all(drafts)

        recorded = set()
        for doc, page, text in injections:
            if (doc.id, text) in recorded:
                continue
            recorded.add((doc.id, text))
            db.add(IntegrityFinding(
                visibility_org_id=tender.authority_id, tender_id=tender.id, scope="tender_document",
                severity=Severity.HIGH.value, category="prompt_injection", affected_object=f"document:{doc.id}",
                description="Text in the tender document attempts to instruct an AI system. It was treated as "
                            "data and not followed.",
                evidence_refs=[{"document_id": doc.id, "page": page.page_number, "excerpt": text[:300]}],
                recommended_action="Review the source document and confirm it has not been tampered with.",
                detector="rule+model", workflow_run_id=state["run_id"]))
        task.finish(
            f"Extracted {len(drafts)} requirements ({len(items)} item specifications parsed structurally, "
            f"{len(drafts) - len(items)} from {len(groups)} section group(s))"
            + (f"; {len(failures)} group(s) could not be analysed" if failures else ""),
            requirements=len(drafts), item_specifications=len(items), section_groups=len(groups),
            failures=failures, suspicious_instructions=len(recorded))
        if failures:
            task.status = "escalated"
        return merge_summary(state, requirements=len(drafts), extraction_failures=len(failures))


def validate_citations(state: WorkflowState) -> dict:
    """Deterministic: a requirement keeps its citation only if its excerpt is really on the cited page."""
    with agent_task(state, "Citation Validator", "validate_citations", kind="deterministic") as task, \
            session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        rows = tender_service.requirements(db, tender)
        page_text = {(p.document_id, p.page_number): p.text for _, p in _tender_pages(db, tender)}
        verified = 0
        for row in rows:
            ok, ratio = excerpt_on_page(row.source_excerpt, page_text.get((row.source_document_id, row.page_number), ""))
            if ok and not row.review_note:
                row.extraction_status = ExtractionStatus.VERIFIED_CITATION.value
                verified += 1
            elif not ok:
                row.extraction_status = ExtractionStatus.NEEDS_REVIEW.value
                row.review_note = ((row.review_note + " ") if row.review_note else "") + (
                    f"Citation check: excerpt not found verbatim on page {row.page_number} (match {ratio:.0%}).")
        rate = verified / len(rows) if rows else 0.0
        task.tool("citation_check", "excerpt located on cited page by normalised text match",
                  verified=verified, total=len(rows))
        task.finish(f"{verified}/{len(rows)} citations verified against the source pages; "
                    f"{len(rows) - verified} sent to human review",
                    verified=verified, total=len(rows), citation_rate=round(rate, 3))
        return merge_summary(state, citations_verified=verified)


def detect_contradictions(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "detect_contradictions") as task, session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        rows = tender_service.requirements(db, tender)
        by_key = {r.req_key: r for r in rows}
        flagged: dict[str, str] = {}

        # Deterministic: different values mined for the same single-valued rule.
        for check, label in (("submission_deadline", "submission deadlines"), ("bid_security_amount", "bid security amounts"),
                             ("bid_validity_days", "bid validity periods")):
            values = {str(r.rule.get("value")): r.req_key for r in rows if r.rule.get("check") == check}
            if len(values) > 1:
                for key in values.values():
                    flagged[key] = f"Conflicting {label} across the tender: {', '.join(sorted(values))}."
        page_text = {(p.document_id, p.page_number): p.text for _, p in _tender_pages(db, tender)}
        for row in rows:
            if row.rule.get("check") == "submission_deadline":
                conflict = rules.deadline_time_conflict(page_text.get((row.source_document_id, row.page_number), ""))
                if conflict:
                    flagged[row.req_key] = conflict
        task.tool("rule_conflicts", "compared single-valued rules and deadline passages", conflicts=len(flagged))

        candidates = [r for r in rows if r.requirement_type in ("deadline", "submission", "financial", "eligibility",
                                                               "registration", "certification")]
        if candidates:
            listing = "\n".join(f"{r.req_key} (p{r.page_number}): {r.source_excerpt[:260]}" for r in candidates[:70])
            try:
                report, meta = generate(ContradictionReport, system=prompts.CONTRADICTION_SYSTEM,
                                        user=f"Tender: {tender.title}\n\n<requirements>\n{listing}\n</requirements>",
                                        prompt_version=prompts.CONTRADICTION_V, tier="reasoning", max_tokens=1200)
                task.note_llm(meta)
                for item in report.contradictions:
                    for key in item.req_keys:
                        if key in by_key:
                            flagged.setdefault(key, item.explanation)
            except (ModelUnavailable, StructuredOutputError) as exc:
                task.tool("contradiction_model", f"skipped: {type(exc).__name__}")
        for key, note in flagged.items():
            row = by_key[key]
            row.review_note = ((row.review_note + " ") if row.review_note else "") + f"Possible contradiction: {note}"
            row.extraction_status = ExtractionStatus.NEEDS_REVIEW.value
        task.finish(f"{len(flagged)} requirement(s) flagged for possible contradiction", flagged=sorted(flagged))
        return merge_summary(state, contradictions=len(flagged))


def propose_rubric(state: WorkflowState) -> dict:
    with agent_task(state, AGENT, "propose_rubric") as task, session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        current = tender_service.version(db, tender)
        pages = [(d, p) for d, p in _tender_pages(db, tender) if p.section and _EVALUATION.search(p.section)
                 and p.char_count > 120]
        existing = tender_service.rubric(db, tender)
        if existing and existing.status == RubricStatus.APPROVED.value:
            task.finish("An approved rubric already exists for this version; it was not changed")
            return {}
        if existing:
            db.delete(existing)
            db.flush()
        if not pages:
            task.escalate("No evaluation-criteria section was found. The rubric must be configured by a human.")
            return merge_summary(state, rubric_criteria=0)
        text = "\n\n".join(f"[Page {p.page_number}]\n{clean_page_text(p.text)}" for _, p in pages)[:14000]
        parsed, meta = generate(RubricExtraction, system=prompts.RUBRIC_SYSTEM,
                                user=f"Tender: {tender.title}\n\n<evaluation_pages>\n{text}\n</evaluation_pages>",
                                prompt_version=prompts.RUBRIC_V, tier="reasoning", max_tokens=3500)
        task.note_llm(meta)
        page_lookup = {p.page_number: (d, p) for d, p in pages}
        rubric = EvaluationRubric(
            tender_id=tender.id, tender_version_id=current.id, version=1,
            selection_method=parsed.selection_method,
            technical_total=parsed.technical_total or sum(c.max_marks for c in parsed.criteria),
            pass_mark=parsed.pass_mark,
            # A financial formula is recorded only when the tender states the method; never invented.
            financial_formula=({"method": "lowest_evaluated_cost", "basis": "Least Cost Based Selection (LCBS)",
                                "arithmetic_correction": "unit_price_prevails"}
                               if parsed.selection_method == "LCBS" else {}),
            source_note="Proposed by the Tender Analysis Agent from the published evaluation criteria. "
                        "Requires human approval before use.",
        )
        db.add(rubric)
        db.flush()
        requirement_rows = tender_service.requirements(db, tender)
        taken: set[str] = set()
        for position, c in enumerate(parsed.criteria, start=1):
            doc, page = page_lookup.get(c.page_number, pages[0])
            cited, _ = excerpt_on_page(c.source_excerpt, page.text)
            # Impact-graph edge criterion -> requirement: the scored requirement whose wording matches best.
            scored = sorted(((similarity(r.source_excerpt, c.source_excerpt[:400]), r) for r in requirement_rows
                             if r.requirement_type == "evaluation" and r.req_key not in taken),
                            key=lambda pair: pair[0], reverse=True)
            linked = []
            if scored and scored[0][0] >= 0.3:
                best = scored[0][1]
                linked = [best.req_key]
                taken.add(best.req_key)
                best.rule = {**best.rule, "criterion": f"C{position}", "fact_key": c.fact_key,
                             "evidence_types": rules.FACT_EVIDENCE.get(c.fact_key, best.rule.get("evidence_types", []))}
            db.add(EvaluationCriterion(
                rubric_id=rubric.id, crit_key=f"C{position}", name=c.name, description=c.source_excerpt,
                weight=c.max_marks, scoring_method="all_or_nothing" if len(c.bands) <= 1 else "bands",
                bands=[b.model_dump() for b in c.bands], fact_key=c.fact_key,
                mandatory_gate=c.non_responsive_if_zero or bool(_NON_RESPONSIVE.search(c.source_excerpt)), requirement_keys=linked,
                source_document_id=doc.id, page_number=page.page_number,
                source_excerpt=c.source_excerpt if cited else "", position=position))
        db.flush()
        problems = tender_service.validate_rubric(rubric, tender_service.criteria(db, rubric.id))
        task.tool("rubric_validator", "weights, bands and pass mark checked deterministically", problems=problems)
        summary = (f"Proposed {len(parsed.criteria)} criteria totalling "
                   f"{sum(c.max_marks for c in parsed.criteria):g} marks (pass mark {parsed.pass_mark}, "
                   f"method {parsed.selection_method})")
        if problems:
            task.escalate(summary + f"; {len(problems)} validation problem(s) need a human", problems=problems)
        else:
            task.finish(summary, criteria=len(parsed.criteria), problems=[])
        return merge_summary(state, rubric_criteria=len(parsed.criteria), rubric_problems=problems)


def request_approval(state: WorkflowState) -> dict:
    with agent_task(state, "Audit and Decision Agent", "request_human_approval", kind="human_gate") as task, \
            session_scope() as db:
        tender = db.get(Tender, state["tender_id"])
        principal = principal_of(state)
        if tender.status == TenderStatus.DRAFT.value:
            tender.status = TenderStatus.ANALYZED.value
        rows = tender_service.requirements(db, tender)
        if tender_service.is_public_source(tender):
            # No procuring authority works on this notice in TENDEROS, so there is nobody to approve it here.
            accepted = tender_service.accept_public_register(db, tender)
            review = sum(r.extraction_status == ExtractionStatus.NEEDS_REVIEW.value for r in rows)
            audit.record(db, principal, "PUBLIC_TENDER_ANALYSED", "tender", tender.id, workflow_run_id=state["run_id"],
                         visible_to=[principal.organization_id],
                         metadata={"requirements": accepted, "needs_review": review, **state.get("summary", {})})
            task.finish((f"Requirements register ready: {accepted} requirements extracted from the published "
                         f"document ({review} flagged for a human read). Not confirmed by the procuring agency.")
                        if accepted else
                        "The document available from the source states no requirements a bidder could be checked "
                        "against. Open the source notice for the full bidding documents.",
                        requirements=accepted, needs_review=review)
            return {"awaiting_human": None}
        for gate in ("approve_requirements", "approve_rubric"):
            exists = db.scalars(select(Approval).where(Approval.object_id == tender.id, Approval.gate == gate,
                                                       Approval.decision == "pending")).first()
            if not exists:
                db.add(Approval(object_type="tender", object_id=tender.id, gate=gate,
                                organization_id=tender.authority_id, requested_by=AGENT))
        review = sum(r.extraction_status == ExtractionStatus.NEEDS_REVIEW.value for r in rows)
        audit.record(db, principal, "TENDER_ANALYSIS_COMPLETED", "tender", tender.id,
                     workflow_run_id=state["run_id"],
                     metadata={"requirements": len(rows), "needs_review": review, **state.get("summary", {})})
        task.finish(f"Analysis ready for review: {len(rows)} requirements ({review} need human review). "
                    "Awaiting approval of requirements and rubric by a procurement officer.",
                    requirements=len(rows), needs_review=review)
        return {"awaiting_human": "approve_requirements_and_rubric"}
