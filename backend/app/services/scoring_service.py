"""Deterministic scoring and financial arithmetic. No model output is used as a number anywhere in this module.

Every function is pure (plain data in, plain data out) so results can be reproduced independently.
"""
from __future__ import annotations

import operator
from decimal import Decimal
from typing import Any

from app.services.text_utils import loose

_OPS = {">=": operator.ge, "==": operator.eq, "<=": operator.le, "<": operator.lt, ">": operator.gt}
CITIES = ("Islamabad", "Rawalpindi", "Lahore", "Karachi", "Peshawar", "Quetta", "Multan", "Faisalabad",
          "Hyderabad", "Gujranwala", "Sialkot", "Gujrat", "Sukkur", "Abbottabad", "Muzaffarabad", "Gilgit")


def _d(value: Any) -> Decimal:
    return Decimal(str(value))


# --------------------------------------------------------------------------- financial arithmetic
def corrected_schedule(price_schedule: list[dict[str, Any]], declared_total: float | None) -> dict[str, Any]:
    """Arithmetic check and correction as published in the tender (ITB 27.1):
    (1) where unit price x quantity differs from the line total, the unit price prevails and the total is
        corrected; (4) where the stated grand total differs from the price schedule, the schedule prevails."""
    rows: list[dict[str, Any]] = []
    corrections: list[dict[str, Any]] = []
    evaluated = Decimal(0)
    for row in price_schedule:
        computed = _d(row["unit_price"]) * _d(row["quantity"])
        quoted = _d(row.get("total_price", computed))
        if quoted != computed:
            corrections.append({"item": row["item"], "rule": "ITB 27.1(1): unit price prevails",
                                "quoted_total": float(quoted), "corrected_total": float(computed),
                                "difference": float(computed - quoted)})
        evaluated += computed
        rows.append({**row, "computed_total": float(computed), "matches": quoted == computed})
    quoted_total = _d(declared_total) if declared_total is not None else None
    if quoted_total is not None and quoted_total != evaluated:
        corrections.append({"item": "Grand total", "rule": "ITB 27.1(4): price schedule prevails",
                            "quoted_total": float(quoted_total), "corrected_total": float(evaluated),
                            "difference": float(evaluated - quoted_total)})
    return {"rows": rows, "corrections": corrections, "evaluated_total": float(evaluated),
            "quoted_total": float(quoted_total) if quoted_total is not None else None}


# --------------------------------------------------------------------------- facts from structured evidence
def financial_position(attributes: dict[str, Any]) -> dict[str, Any] | None:
    keys = ("total_assets", "total_liabilities", "current_assets", "current_liabilities")
    if not all(isinstance(attributes.get(k), int | float) for k in keys):
        return None
    net_worth = _d(attributes["total_assets"]) - _d(attributes["total_liabilities"])
    working_capital = _d(attributes["current_assets"]) - _d(attributes["current_liabilities"])
    return {"net_worth": float(net_worth), "working_capital": float(working_capital),
            "positive_count": int(net_worth > 0) + int(working_capital > 0)}


def compute_facts(evidence: list[dict[str, Any]], *, item_statuses: dict[str, str],
                  criterion_texts: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Scoring facts from the structured attributes of the evidence included in a bid.
    Each fact: {value, basis: [evidence ids], detail, uncertainty}. `value` is None when it cannot be established."""
    by_type: dict[str, list[dict[str, Any]]] = {}
    for item in evidence:
        by_type.setdefault(item["evidence_type"], []).append(item)

    def single(kind: str, attribute: str, label: str) -> dict[str, Any]:
        rows = by_type.get(kind, [])
        values = [r["attributes"].get(attribute) for r in rows if isinstance(r["attributes"].get(attribute), int | float)]
        if not values:
            return {"value": None, "basis": [r["id"] for r in rows], "detail": f"No {label} stated in the bid.",
                    "uncertainty": f"{label.capitalize()} could not be established from the submitted documents."}
        return {"value": values[0], "basis": [r["id"] for r in rows], "detail": f"{label.capitalize()}: {values[0]:g}",
                "uncertainty": None}

    facts: dict[str, dict[str, Any]] = {}

    contracts: dict[str, list[dict[str, Any]]] = {}
    for row in by_type.get("completed_contract", []):
        if row["attributes"].get("status") == "completed":
            contracts.setdefault(loose(str(row["attributes"].get("client", row["id"]))), []).append(row)
    conflicting = [rows for rows in contracts.values()
                   if len({r["attributes"].get("value_pkr") for r in rows}) > 1]
    facts["completed_contracts"] = {
        "value": len(contracts), "basis": [r["id"] for rows in contracts.values() for r in rows],
        "detail": f"{len(contracts)} distinct completed contract(s) documented",
        "uncertainty": (f"{len(conflicting)} contract(s) are documented with conflicting values across documents."
                        if conflicting else None)}

    financials = by_type.get("audited_financials", [])
    position = financial_position(financials[0]["attributes"]) if financials else None
    facts["financial_positive_count"] = (
        {"value": position["positive_count"], "basis": [financials[0]["id"]],
         "detail": f"Net worth = total assets - total liabilities = PKR {position['net_worth']:,.0f}; working "
                   f"capital = current assets - current liabilities = PKR {position['working_capital']:,.0f}",
         "uncertainty": None, "calculation": position}
        if position else
        {"value": None, "basis": [f["id"] for f in financials], "detail": "Financial statement figures not available.",
         "uncertainty": "Net worth and working capital could not be calculated from the submitted documents."})

    facts["adverse_instances"] = single("litigation_declaration", "adverse_instances", "adverse instances declared")
    facts["delayed_current_contracts"] = single("current_contracts_statement", "delayed", "delayed current contracts")
    facts["technical_staff"] = single("staff_list", "technical_staff", "technical staff members")

    required = [c for c in CITIES if c.lower() in criterion_texts.get("support_offices_matched", "").lower()]
    offices = by_type.get("office_proof", [])
    held = {loose(c) for o in offices for c in o["attributes"].get("cities", [])}
    matched = [c for c in required if loose(c) in held]
    facts["support_offices_matched"] = {
        "value": len(matched) if offices else None, "basis": [o["id"] for o in offices],
        "detail": f"Support office in {', '.join(matched) or 'none'} of the required {', '.join(required) or '(none named)'}",
        "uncertainty": None if offices else "No office evidence submitted.", "required": required}

    deviating = sorted(i for i, s in item_statuses.items() if s == "partially_compliant")
    unknown = sorted(i for i, s in item_statuses.items() if s not in ("compliant", "partially_compliant"))
    facts["noncompliant_items"] = {
        "value": len(deviating), "basis": [], "detail": (
            f"{len(item_statuses) - len(deviating) - len(unknown)} of {len(item_statuses)} items evidenced as "
            f"meeting the specification; deviations: {', '.join(deviating) or 'none'}"),
        "uncertainty": (f"Specification compliance could not be established for: {', '.join(unknown)}."
                        if unknown else None),
        "deviating_items": deviating, "unverified_items": unknown}
    return facts


# --------------------------------------------------------------------------- scoring
def score_criterion(weight: float, bands: list[dict[str, Any]], fact_value: float | None) -> tuple[float | None, str | None]:
    """Marks for one criterion: the first published band whose test holds. No band -> 0. Unknown fact -> None."""
    if fact_value is None:
        return None, None
    for band in bands:
        if _OPS[band["op"]](float(fact_value), float(band["value"])):
            marks = float(band["marks"])
            if not 0 <= marks <= weight:
                raise ValueError(f"band '{band['label']}' awards {marks} outside 0-{weight}")
            return marks, band["label"]
    return 0.0, "No published band applies"


def weighted_total(scores: list[tuple[float, float, float]]) -> float:
    """Total = sum(w_i * s_i), with s_i = marks_i / max_i normalised to [0, 1] and w_i the criterion weight.
    `scores` is [(marks, max_marks, weight)]. Raises on out-of-range input."""
    total = Decimal(0)
    for marks, maximum, weight in scores:
        if maximum <= 0 or not 0 <= marks <= maximum:
            raise ValueError(f"score {marks} outside 0-{maximum}")
        total += _d(weight) * (_d(marks) / _d(maximum))
    return float(total.quantize(Decimal("0.01")))


def rank_bids(bids: list[dict[str, Any]], *, selection_method: str, pass_mark: float | None) -> list[dict[str, Any]]:
    """Ranking under the published selection technique. Only LCBS is implemented, because it is the only
    technique commonly published in PPRA tenders; anything else must be configured explicitly by a human.
    Each bid: {bid_id, technical_total, complete, gate_result, non_responsive, evaluated_total}."""
    if selection_method != "LCBS":
        raise ValueError(f"Selection method '{selection_method}' has no configured formula")
    ranked: list[dict[str, Any]] = []
    for bid in bids:
        reasons = []
        if bid["gate_result"] == "fails_mandatory_gate":
            reasons.append("fails a mandatory eligibility condition")
        elif bid["gate_result"] == "pending_human_verification":
            reasons.append("mandatory eligibility pending human verification")
        if bid.get("non_responsive"):
            reasons.append("non-responsive on a mandatory technical criterion")
        if not bid["complete"]:
            reasons.append("technical scoring incomplete")
        elif pass_mark is not None and bid["technical_total"] < pass_mark:
            reasons.append(f"technical score {bid['technical_total']:g} below pass mark {pass_mark:g}")
        ranked.append({**bid, "qualified": not reasons, "reasons": reasons, "rank": None})
    qualified = sorted((b for b in ranked if b["qualified"]), key=lambda b: (b["evaluated_total"], b["bid_id"]))
    for position, bid in enumerate(qualified, start=1):
        bid["rank"] = position
    # Ranked bids first; the rest by technical marks, so the table reads the same on every run.
    return sorted(ranked, key=lambda b: (b["rank"] is None, b["rank"] or 0, -(b.get("technical_total") or 0), b["bid_id"]))
