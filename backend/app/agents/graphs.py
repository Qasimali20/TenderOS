"""LangGraph workflow definitions. Deterministic nodes do parsing, validation, scoring and access checks;
model-backed agents do interpretation, drafting and critique; consequential steps end at a human gate."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agents import (
    amendment,
    audit_decision,
    bid_evaluation,
    bid_preparation,
    compliance,
    opportunity,
    red_team,
    tender_analysis,
)
from app.agents.state import WorkflowState


def _linear(*nodes: tuple[str, object]) -> StateGraph:
    graph = StateGraph(WorkflowState)
    previous = START
    for name, fn in nodes:
        graph.add_node(name, fn)
        graph.add_edge(previous, name)
        previous = name
    graph.add_edge(previous, END)
    return graph


GRAPHS: dict[str, StateGraph] = {
    "tender_analysis": _linear(
        ("extract_requirements", tender_analysis.extract_requirements),
        ("validate_citations", tender_analysis.validate_citations),
        ("detect_contradictions", tender_analysis.detect_contradictions),
        ("propose_rubric", tender_analysis.propose_rubric),
        ("request_human_approval", tender_analysis.request_approval),
    ),
    "opportunity_matching": _linear(("match_opportunities", opportunity.match_opportunities)),
    "supplier_assessment": _linear(
        ("map_evidence", compliance.map_evidence),
        ("mandatory_gate", compliance.gate_summary),
    ),
    "bid_preparation": _linear(
        ("ensure_compliance_matrix", bid_preparation.ensure_assessment),
        ("draft_sections", bid_preparation.draft_sections),
        ("red_team_review", red_team.review_bid_draft),
        ("bid_readiness_report", audit_decision.bid_readiness),
    ),
    "bid_evaluation": _linear(
        ("check_bid_evidence", bid_evaluation.check_bid_evidence),
        ("eligibility_gates", bid_evaluation.eligibility_gates),
        ("score_bids", bid_evaluation.score_bids),
        ("red_team_review", bid_evaluation.red_team_review),
        ("evaluation_report", audit_decision.evaluation_report),
    ),
    "amendment_analysis": _linear(
        ("extract_changes", amendment.extract_changes),
        ("validate_change_set", amendment.validate_change_set),
        ("preview_impact", amendment.preview_impact),
        ("request_human_approval", amendment.request_decision),
    ),
    "amendment_reassessment": _linear(
        ("propagate_impact", amendment.propagate_impact),
        ("reassess_affected", amendment.reassess_affected),
        ("impact_report", amendment.impact_report),
    ),
}

# Shape of each workflow for the Agent Control Center (node -> responsible agent, kind).
def _meta(*rows: tuple[str, str, str]) -> list[dict[str, str]]:
    return [{"node": node, "agent": agent, "kind": kind} for node, agent, kind in rows]


_TA, _CA, _RT, _AD = "Tender Analysis Agent", "Compliance Agent", "Red Team / Integrity Agent", "Audit and Decision Agent"
GRAPH_META: dict[str, list[dict[str, str]]] = {
    "tender_analysis": _meta(
        ("extract_requirements", _TA, "agent"), ("validate_citations", "Citation Validator", "deterministic"),
        ("detect_contradictions", _TA, "agent"), ("propose_rubric", _TA, "agent"),
        ("request_human_approval", _AD, "human_gate")),
    "opportunity_matching": _meta(("match_opportunities", "Opportunity Intelligence Agent", "agent")),
    "supplier_assessment": _meta(("map_evidence", _CA, "agent"),
                                 ("mandatory_gate", "Eligibility Rule Engine", "deterministic")),
    "bid_preparation": _meta(
        ("ensure_compliance_matrix", _CA, "agent"), ("draft_sections", "Bid Preparation Agent", "agent"),
        ("red_team_review", _RT, "agent"), ("bid_readiness_report", _AD, "human_gate")),
    "bid_evaluation": _meta(
        ("check_bid_evidence", "Bid Evaluation Agent", "agent"),
        ("eligibility_gates", "Eligibility Rule Engine", "deterministic"),
        ("score_bids", "Deterministic Scoring Engine", "deterministic"), ("red_team_review", _RT, "agent"),
        ("evaluation_report", _AD, "human_gate")),
    "amendment_analysis": _meta(
        ("extract_changes", _TA, "agent"), ("validate_change_set", "Change Set Validator", "deterministic"),
        ("preview_impact", "Impact Graph", "deterministic"), ("request_human_approval", _AD, "human_gate")),
    "amendment_reassessment": _meta(
        ("propagate_impact", "Impact Graph", "deterministic"), ("reassess_affected", _CA, "agent"),
        ("impact_report", _AD, "agent")),
}
