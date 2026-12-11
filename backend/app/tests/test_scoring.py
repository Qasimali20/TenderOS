"""Deterministic scoring and financial arithmetic, checked against independent hand calculations."""
from __future__ import annotations

import pytest

from app.services import scoring_service as s

BANDS = [{"label": "5 or more", "marks": 20, "op": ">=", "value": 5}, {"label": "4", "marks": 16, "op": "==", "value": 4},
         {"label": "1", "marks": 4, "op": "==", "value": 1}]


def test_arithmetic_error_is_corrected_with_unit_price_prevailing():
    schedule = [{"item": "Tablet", "quantity": 4, "unit_price": 260_000, "total_price": 960_000},  # should be 1,040,000
                {"item": "Laptop", "quantity": 1, "unit_price": 470_500, "total_price": 470_500}]
    result = s.corrected_schedule(schedule, declared_total=1_430_500)
    assert result["evaluated_total"] == 4 * 260_000 + 470_500 == 1_510_500
    rules = [c["rule"] for c in result["corrections"]]
    assert rules == ["ITB 27.1(1): unit price prevails", "ITB 27.1(4): price schedule prevails"]
    assert result["corrections"][0]["difference"] == 80_000


def test_clean_schedule_has_no_corrections():
    schedule = [{"item": "A", "quantity": 3, "unit_price": 100.10, "total_price": 300.30}]
    result = s.corrected_schedule(schedule, declared_total=300.30)
    assert result["corrections"] == [] and result["evaluated_total"] == 300.30  # exact decimal arithmetic


def test_band_scoring_follows_published_bands_only():
    assert s.score_criterion(20, BANDS, 6) == (20.0, "5 or more")
    assert s.score_criterion(20, BANDS, 4) == (16.0, "4")
    assert s.score_criterion(20, BANDS, 3) == (0.0, "No published band applies")
    assert s.score_criterion(20, BANDS, None) == (None, None)  # unknown fact is not scored as zero


def test_band_awarding_more_than_the_weight_is_rejected():
    with pytest.raises(ValueError):
        s.score_criterion(10, [{"label": "x", "marks": 11, "op": ">=", "value": 0}], 1)


def test_weighted_total_matches_independent_calculation():
    scores = [(40, 40, 40), (4, 20, 20), (10, 10, 10), (3, 5, 5), (0, 5, 5)]
    independent = sum(weight * (marks / maximum) for marks, maximum, weight in scores)
    assert s.weighted_total(scores) == pytest.approx(independent) == 57
    with pytest.raises(ValueError):
        s.weighted_total([(21, 20, 20)])


def test_financial_position_is_computed_not_read():
    position = s.financial_position({"total_assets": 180, "total_liabilities": 95, "current_assets": 60,
                                     "current_liabilities": 70})
    assert position == {"net_worth": 85.0, "working_capital": -10.0, "positive_count": 1}
    assert s.financial_position({"total_assets": 1}) is None


def test_facts_count_distinct_contracts_and_flag_conflicting_values():
    evidence = [
        {"id": "E1", "evidence_type": "completed_contract", "attributes": {"client": "City", "value_pkr": 18, "status": "completed"}},
        {"id": "E2", "evidence_type": "completed_contract", "attributes": {"client": "City ", "value_pkr": 12, "status": "completed"}},
        {"id": "E3", "evidence_type": "completed_contract", "attributes": {"client": "Mill", "value_pkr": 3, "status": "completed"}},
        {"id": "E4", "evidence_type": "office_proof", "attributes": {"cities": ["Islamabad"]}},
    ]
    facts = s.compute_facts(evidence, item_statuses={"Laptop": "partially_compliant", "UPS": "missing", "TV": "compliant"},
                            criterion_texts={"support_offices_matched": "support offices at Islamabad and Rawalpindi"})
    assert facts["completed_contracts"]["value"] == 2 and "conflicting" in facts["completed_contracts"]["uncertainty"]
    assert facts["support_offices_matched"]["value"] == 1
    assert facts["noncompliant_items"]["value"] == 1 and facts["noncompliant_items"]["unverified_items"] == ["UPS"]
    assert facts["technical_staff"]["value"] is None  # nothing submitted: unknown, not zero


def _bid(bid_id, total, price, gate="passes_mandatory_gate", complete=True, non_responsive=False):
    return {"bid_id": bid_id, "technical_total": total, "complete": complete, "gate_result": gate,
            "non_responsive": non_responsive, "evaluated_total": price}


def test_lcbs_ranks_lowest_evaluated_cost_among_qualified_only():
    ranked = s.rank_bids([_bid("A", 100, 500), _bid("B", 77, 650), _bid("C", 60, 400),
                          _bid("D", 90, 300, gate="pending_human_verification"),
                          _bid("E", 95, 200, non_responsive=True)], selection_method="LCBS", pass_mark=70)
    assert [(b["bid_id"], b["rank"]) for b in ranked if b["qualified"]] == [("A", 1), ("B", 2)]
    by_id = {b["bid_id"]: b for b in ranked}
    assert "below pass mark" in by_id["C"]["reasons"][0]
    assert not by_id["D"]["qualified"] and not by_id["E"]["qualified"]  # cheapest bids do not win unqualified


def test_no_formula_is_invented_for_an_unconfigured_method():
    with pytest.raises(ValueError, match="no configured formula"):
        s.rank_bids([_bid("A", 100, 1)], selection_method="QCBS", pass_mark=70)
