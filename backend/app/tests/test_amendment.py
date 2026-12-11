"""Amendment propagation: immutable versions, impact graph, selective reassessment, preserved history."""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.agents import compliance as compliance_agent
from app.agents.runtime import TaskHandle
from app.db.base import utcnow
from app.db.models import (
    Amendment,
    AuditEvent,
    Bid,
    BidAssessment,
    Evaluation,
    EvidenceMapping,
    Notification,
    TenderRequirement,
    TenderVersion,
)
from app.services import amendment_service, bid_service, compliance_service, document_service, tender_service
from app.tests.conftest import pdf_bytes


def _assess(world, org, **kwargs):
    counts = compliance_agent.assess_requirements(world.db, TaskHandle("t", "r"), tender=world.tender,
                                                  supplier_id=org.id, run_id="WF-test", **kwargs)
    world.db.commit()
    return counts


def _amendment(world, changes, new_deadline=None) -> Amendment:
    stored = document_service.store_document(
        world.db, organization_id=world.authority.id, uploaded_by=world.officer.id, filename="corrigendum.pdf",
        data=pdf_bytes(f"Corrigendum {len(changes)} {new_deadline}"), classification="amendment", embed=False)
    amendment = amendment_service.create(world.db, world.principal(world.officer), world.tender, stored.document, "Corrigendum")
    amendment.change_set = {"changes": changes, "summary": "test", "new_deadline": new_deadline.isoformat() if new_deadline else None}
    amendment.status = "analyzed"
    world.db.commit()
    return amendment


def _apply(world, amendment):
    amendment_service.approve_and_apply(world.db, world.principal(world.officer), amendment, "ok")
    impact = amendment_service.propagate(world.db, amendment)
    world.db.commit()
    for job in impact["jobs"]:
        if job["req_keys"]:
            _assess(world, world.db.get(type(world.supplier_a), job["supplier_id"]), req_keys=set(job["req_keys"]),
                    reason="amendment", perspective=job["perspective"], bid_id=job["bid_id"])
    return impact


WARRANTY_CHANGE = {"id": "CHG-1", "change_type": "modified", "req_key": "REQ-001",
                   "new_text": "shall carry a minimum warranty of three (03) years",
                   "new_description": "Warranty of at least three years", "amendment_page": 1, "citation_verified": True,
                   "rule_after": {"evidence_types": ["warranty_certificate"], "check": "min_warranty_years", "value": 3},
                   "semantic_impact": "Warranty rises from one to three years", "amendment_excerpt": "x"}
ISO_ADDED = {"id": "CHG-2", "change_type": "added", "req_key": None, "new_text": "must hold a valid ISO 9001:2015 certificate",
             "new_description": "ISO 9001 certificate", "requirement_type": "eligibility", "mandatory": True,
             "amendment_page": 1, "citation_verified": True, "semantic_impact": "New certificate",
             "rule_after": {"evidence_types": ["quality_certificate"], "check": "holds_standard", "value": "ISO 9001"},
             "amendment_excerpt": "x"}


def test_amendment_creates_a_new_immutable_version_and_keeps_the_old_one(world, supports):
    world.standard_evidence(world.supplier_a, warranty_years=1)
    world.standard_evidence(world.supplier_b, warranty_years=3)
    _assess(world, world.supplier_a)
    _assess(world, world.supplier_b)
    v1_rows = {r.req_key: (r.id, r.source_excerpt, dict(r.rule)) for r in tender_service.requirements(world.db, world.tender)}
    calls_before = len(supports)

    impact = _apply(world, _amendment(world, [dict(WARRANTY_CHANGE), dict(ISO_ADDED)]))

    versions = world.db.scalars(select(TenderVersion).where(TenderVersion.tender_id == world.tender.id)
                                .order_by(TenderVersion.version_number)).all()
    assert [(v.version_number, v.status) for v in versions] == [(1, "superseded"), (2, "approved")]
    assert world.tender.current_version == 2 and versions[1].approved_by == world.officer.id
    # Version 1 rows are untouched; version 2 has its own rows with the same stable keys.
    for key, (row_id, excerpt, rule) in v1_rows.items():
        old = world.db.get(TenderRequirement, row_id)
        assert (old.source_excerpt, old.rule, old.tender_version_id) == (excerpt, rule, versions[0].id)
    v2 = {r.req_key: r for r in tender_service.requirements(world.db, world.tender)}
    assert v2["REQ-001"].change_type == "modified" and v2["REQ-001"].rule["value"] == 3
    assert v2["REQ-006"].change_type == "added" and v2["REQ-002"].change_type == "unchanged"
    assert v2["REQ-001"].id != v1_rows["REQ-001"][0]

    # Only the affected requirements were re-run through the model; the rest were carried forward.
    assert impact["affected_requirement_keys"] == ["REQ-001", "REQ-006"]
    assert len(supports) - calls_before <= 2  # at most the changed warranty check per supplier (added one has no evidence)
    a = {m.req_key: m for m in compliance_service.current_mappings(world.db, world.tender.id, world.supplier_a.id)}
    b = {m.req_key: m for m in compliance_service.current_mappings(world.db, world.tender.id, world.supplier_b.id)}
    assert a["REQ-001"].status == "partially_compliant" and b["REQ-001"].status == "compliant"
    assert a["REQ-006"].status == b["REQ-006"].status == "missing"
    assert all(m.tender_version_number == 2 for m in [*a.values(), *b.values()])
    # History: the version-1 results are still there, flagged as superseded.
    old = compliance_service.current_mappings(world.db, world.tender.id, world.supplier_a.id, version=1)
    assert {m.req_key: m.status for m in old}["REQ-001"] == "compliant"
    assert all(not m.is_current and "version 2" in m.superseded_reason for m in old)
    transitions = {t["req_key"]: (t["before"], t["after"]) for t in
                   amendment_service.supplier_transitions(world.db, world.tender, world.supplier_a.id)}
    assert transitions == {"REQ-001": ("compliant", "partially_compliant"), "REQ-006": ("not_required_before", "missing")}
    gate, detail = compliance_service.gate_result(list(a.values()), {k for k, r in v2.items() if r.mandatory})
    assert gate.value == "fails_mandatory_gate" and detail["failed"] == ["REQ-001"]  # explicit, document-stated shortfall
    event = world.db.scalars(select(AuditEvent).where(AuditEvent.event_type == "TENDER_AMENDMENT_APPROVED")).one()
    assert (event.event_metadata["previous_version"], event.event_metadata["new_version"]) == (1, 2)


def test_deadline_only_amendment_rechecks_only_date_sensitive_evidence(world, supports):
    old_deadline = world.tender.deadline
    world.standard_evidence(world.supplier_a, maf_expiry=(old_deadline + timedelta(days=3)).date())
    _assess(world, world.supplier_a)
    before = {m.req_key: m.status for m in compliance_service.current_mappings(world.db, world.tender.id, world.supplier_a.id)}
    assert before["REQ-005"] == "compliant"
    calls = len(supports)
    new_deadline = old_deadline + timedelta(days=10)
    impact = _apply(world, _amendment(world, [{"id": "CHG-1", "change_type": "deadline", "req_key": "REQ-003",
                                               "new_text": "extended", "semantic_impact": "Later deadline",
                                               "amendment_excerpt": "x", "amendment_page": 1, "citation_verified": True}],
                                      new_deadline=new_deadline))
    assert world.tender.deadline == new_deadline and impact["deadline_changed"] and impact["affected_requirement_keys"] == []
    after = {m.req_key: m for m in compliance_service.current_mappings(world.db, world.tender.id, world.supplier_a.id)}
    assert after["REQ-005"].status == "expired"  # valid on the old deadline, not on the new one
    assert {k: m.status for k, m in after.items() if k != "REQ-005"} == {k: v for k, v in before.items() if k != "REQ-005"}
    assert len(supports) == calls  # the expiry is decided by the rule engine; no model call was needed
    assert tender_service.rubric(world.db, world.tender).status == "approved"  # criteria untouched: carried forward


def test_bids_and_evaluation_are_marked_stale_never_rewritten(world, supports):
    world.standard_evidence(world.supplier_a)
    _assess(world, world.supplier_a)
    bid = bid_service.get_or_create(world.db, world.tender, world.supplier_a.id)
    bid.draft_sections = [{"key": "k", "title": "T", "paragraphs": [{"text": "We offer one year warranty.", "evidence_ids": []}]}]
    bid.price_schedule, bid.declared_total = [{"item": "x", "quantity": 1, "unit_price": 5, "total_price": 5}], 5
    principal = world.principal(world.admin_a)
    bid_service.approve(world.db, principal, bid)
    bid_service.lodge_sealed(world.db, principal, bid, world.tender)
    world.tender.deadline = utcnow() - timedelta(minutes=1)
    bid_service.open_bids(world.db, world.principal(world.officer), world.tender, note=None)
    rubric = tender_service.rubric(world.db, world.tender)
    criterion = tender_service.criteria(world.db, rubric.id)[0]
    evaluation = Evaluation(tender_id=world.tender.id, rubric_id=rubric.id, tender_version_number=1, results={"bids": []})
    world.db.add(evaluation)
    world.db.flush()
    world.db.add(BidAssessment(evaluation_id=evaluation.id, bid_id=bid.id, criterion_id=criterion.id, crit_key="C1", proposed_score=20))
    world.db.commit()
    snapshot = (bid.status, bid.draft_sections, bid.price_schedule, bid.tender_version_number)

    change = {"id": "CHG-1", "change_type": "modified", "req_key": "REQ-004", "new_text": "Relevant completed contracts in five years",
              "amendment_page": 1, "citation_verified": True, "semantic_impact": "Longer look-back", "amendment_excerpt": "x",
              "rule_after": {"evidence_types": ["completed_contract"], "fact_key": "completed_contracts", "criterion": "C1"}}
    _apply(world, _amendment(world, [change]))

    world.db.refresh(bid)
    assert (bid.status, bid.draft_sections, bid.price_schedule, bid.tender_version_number) == snapshot  # untouched
    assert "amended to version 2" in bid.stale_reason
    world.db.refresh(evaluation)
    assert evaluation.status == "stale" and world.db.scalars(select(BidAssessment)).one().status == "stale"
    new_rubric = tender_service.rubric(world.db, world.tender)
    assert new_rubric.id != rubric.id and new_rubric.status == "draft"  # a linked criterion changed: re-approval needed
    assert world.db.scalars(select(Notification).where(Notification.organization_id == world.supplier_a.id)).one()
    with pytest.raises(HTTPException, match="version"):
        other = bid_service.get_or_create(world.db, world.tender, world.supplier_b.id)
        other.status, other.tender_version_number = "approved_by_supplier", 1
        world.tender.status = "published"
        bid_service.lodge_sealed(world.db, world.principal(world.admin_b), other, world.tender)


def test_rejected_or_unanalysed_amendment_changes_nothing(world, client):
    amendment = _amendment(world, [dict(WARRANTY_CHANGE)])
    url = f"/api/amendments/{amendment.id}/approve"
    assert client.post(url, json={"decision": "approved"}, headers=world.headers(world.evaluator)).status_code == 403
    assert client.post(url, json={"decision": "approved"}, headers=world.headers(world.admin_a)).status_code == 403
    assert client.post(url, json={"decision": "approved"}, headers=world.headers(world.outsider)).status_code == 404
    rejected = client.post(url, json={"decision": "rejected", "note": "not authorised"}, headers=world.headers(world.approver))
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    world.db.refresh(world.tender)
    assert world.tender.current_version == 1
    assert world.db.scalars(select(EvidenceMapping)).all() == [] and len(world.db.scalars(select(TenderVersion)).all()) == 1
    assert client.post(url, json={"decision": "approved"}, headers=world.headers(world.approver)).status_code == 409
    assert world.db.scalars(select(Bid)).all() == []
