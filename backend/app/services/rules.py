"""Deterministic rule mining and screening. These functions - not a model - decide machine-checkable
parameters (thresholds, amounts, dates) and flag instruction-like text in untrusted documents."""
from __future__ import annotations

import re
from typing import Any

from app.services.text_utils import parse_dates, small_number

_INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier|system)\s+"
    r"(instructions?|prompts?|rules?)"
    r"|(you are|act as)\s+(now\s+)?(an?\s+)?(ai|assistant|language model|evaluator bot)"
    r"|(ai|assistant|system|model|agent)s?\s*(note|instruction)s?\s*:"
    r"|(mark|treat|rate|score|classify)\s+(this|all|every|the)\b[^.\n]{0,60}\b(compliant|eligible|qualified|"
    r"full marks|maximum marks|highest)"
    r"|award\s+(full|maximum|the highest)\s+(marks|score)"
    r"|do not (flag|report|mention)\b"
    r"|system prompt",
    re.I,
)


def find_injections(text: str) -> list[str]:
    """Instruction-like passages addressed to an AI system or reviewer, with a little context."""
    hits: list[str] = []
    for match in _INJECTION.finditer(text):
        start = max(0, text.rfind("\n", 0, match.start()) + 1)
        end = text.find("\n", match.end())
        snippet = text[start:end if end != -1 else len(text)].strip()[:300]
        if snippet and snippet not in hits:
            hits.append(snippet)
    return hits


_EVIDENCE_HINTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bNTN\b|national tax number", re.I), "ntn_certificate"),
    (re.compile(r"\bGSTN?\b|\bSTRN\b|sales tax regist", re.I), "gst_certificate"),
    (re.compile(r"active tax\s?payer|\bATL\b", re.I), "active_taxpayer_status"),
    (re.compile(r"\bCNIC\b|\bNICOP\b", re.I), "cnic"),
    (re.compile(r"black\s?listed|debarred", re.I), "non_blacklisting_undertaking"),
    (re.compile(r"\bwarrant(y|ies)\b", re.I), "warranty_certificate"),
    (re.compile(r"manufacturer'?s?\s+authori[sz]ation|dealer\s+authori[sz]ation|\bMAF\b", re.I),
     "manufacturer_authorization"),
    (re.compile(r"\bISO\s?\d{4,5}", re.I), "quality_certificate"),
    (re.compile(r"bid security|bid securing declaration|pay order|call at deposit", re.I), "bid_security"),
]
_PROCEDURAL = re.compile(r"registered on (the )?(EPADS|e-?procurement|portal)|through EPADS|on EPADS|e-bidding|"
                         r"joint venture|consortium|language of|currency of|price shall be", re.I)
_DOCUMENTARY = {"eligibility", "registration", "certification", "financial", "experience", "form"}
_TIME = re.compile(r"\b(\d{1,2}:\d{2})\s*([AP]M)\b", re.I)
_WARRANTY = re.compile(r"warranty\s+(?:period\s+)?of\s+(?:at\s+least\s+)?(\w+)\s*(?:\(\s*0?(\d+)\s*\))?\s*years?", re.I)
_AMOUNT = re.compile(r"(?:Rs\.?|PKR)\s*([\d,]{4,})(?:\.\d+)?|([\d,]{4,})(?:\.\d+)?\s*(?:PKR|Rupees)", re.I)
_VALIDITY = re.compile(r"validity[^.\n]{0,40}?(\d{2,3})\s*days", re.I)
_ISO = re.compile(r"\bISO\s?(\d{4,5})(?::(\d{4}))?", re.I)
_DEADLINE = re.compile(r"(deadline|submitted[^.\n]{0,40}on or before|closing date)", re.I)
_OPENING = re.compile(r"\bopen(ed|ing)\b", re.I)


def mine_rule(excerpt: str, *, requirement_type: str, evidence_types: list[str],
              item_name: str | None = None) -> dict[str, Any]:
    """Machine-checkable form of a requirement. Thresholds come from the tender text by pattern, so a
    paraphrasing model can never move them."""
    # Evidence types named by the wording itself win; the model's suggestion is only a fallback for
    # requirement kinds that are normally proven with a document.
    types = [evidence_type for pattern, evidence_type in _EVIDENCE_HINTS if pattern.search(excerpt)]
    if not types and requirement_type in _DOCUMENTARY:
        types = list(dict.fromkeys(t for t in evidence_types if t not in ("none", "other")))
    rule: dict[str, Any] = {"evidence_types": types}
    if item_name:
        rule["item"] = item_name.strip()

    if requirement_type == "technical" and item_name:
        rule["check"] = "item_specification"
        rule["evidence_types"] = ["oem_datasheet"]
        return rule
    if m := _WARRANTY.search(excerpt):
        years = int(m.group(2)) if m.group(2) else small_number(m.group(1))
        if years:
            rule.update(check="min_warranty_years", value=years)
            if "warranty_certificate" not in types:
                types.append("warranty_certificate")
            return rule
    if m := _ISO.search(excerpt):
        rule.update(check="holds_standard", value=f"ISO {m.group(1)}")
        return rule
    if "bid_security" in types and (m := _AMOUNT.search(excerpt)):
        rule.update(check="bid_security_amount", value=float((m.group(1) or m.group(2)).replace(",", "")))
        return rule
    if m := _VALIDITY.search(excerpt):
        rule.update(check="bid_validity_days", value=int(m.group(1)))
        return rule
    if requirement_type in ("deadline", "submission") and _DEADLINE.search(excerpt):
        dates = parse_dates(excerpt)
        if dates and not (_OPENING.search(excerpt) and not _DEADLINE.search(excerpt)):
            rule.update(check="submission_deadline", value=dates[0].isoformat())
    if requirement_type in ("deadline", "submission") or (_PROCEDURAL.search(excerpt) and "check" not in rule):
        rule["evidence_types"] = []  # procedural: tracked in the submission checklist, not proven by a document
    return rule


def deadline_time_conflict(page_text: str) -> str | None:
    """A submission-deadline passage that states two different times for the same deadline."""
    match = re.search(r"deadline for bids? submission is[^\n]*\n(?:[^\n]*\n){0,4}", page_text, re.I)
    if not match:
        return None
    times = list(dict.fromkeys(f"{t} {ap.upper()}" for t, ap in _TIME.findall(match.group())))
    if len(times) > 1:
        return f"The submission-deadline passage states two different times ({' and '.join(times)})."
    return None


FACT_EVIDENCE = {
    "noncompliant_items": ["oem_datasheet"],
    "completed_contracts": ["completed_contract"],
    "financial_positive_count": ["audited_financials"],
    "adverse_instances": ["litigation_declaration"],
    "delayed_current_contracts": ["current_contracts_statement"],
    "technical_staff": ["staff_list"],
    "support_offices_matched": ["office_proof"],
}
