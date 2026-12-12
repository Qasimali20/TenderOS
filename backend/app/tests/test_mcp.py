"""The public tool server: protocol shape, and that it exposes only published data."""
from __future__ import annotations

from datetime import timedelta

from app.db.base import utcnow


def rpc(client, method, params=None, msg_id=1):
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        body["params"] = params
    return client.post("/api/mcp", json=body)


def call(client, name, arguments):
    return rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]


def test_handshake_and_tool_listing(client, world):
    init = rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "t", "version": "0"}}).json()["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "tenderos"
    assert rpc(client, "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"] == "2025-06-18"
    assert client.post("/api/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    tools = rpc(client, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == {"search_tenders", "get_tender", "list_requirements", "get_evaluation_rubric",
                                          "list_amendments", "check_bid_readiness"}
    assert all(t["annotations"]["readOnlyHint"] and t["inputSchema"]["type"] == "object" for t in tools)
    assert rpc(client, "nope").json()["error"]["code"] == -32601
    assert client.post("/api/mcp", content=b"{not json").status_code == 400
    assert client.get("/api/mcp").status_code == 405


def test_requirements_are_cited_and_public_only(client, world):
    found = call(client, "search_tenders", {"query": "Test IT"})["structuredContent"]
    assert found["tenders"][0]["tender_id"] == world.tender.id and found["tenders"][0]["has_requirements_register"]
    register = call(client, "list_requirements", {"tender_id": "T-1", "mandatory_only": True})["structuredContent"]
    assert register["count"] == 4 and all(r["cited_page"] == 1 and r["quoted_from_document"] for r in register["requirements"])
    rubric = call(client, "get_evaluation_rubric", {"tender_id": world.tender.id})["structuredContent"]
    assert rubric["pass_mark"] == 8 and rubric["criteria"][0]["max_marks"] == 20
    # An unpublished tender does not exist as far as the tool server is concerned.
    world.tender.status = "analyzed"
    world.db.commit()
    hidden = call(client, "get_tender", {"tender_id": world.tender.id})
    assert hidden["isError"] and "No published tender" in hidden["content"][0]["text"]
    assert call(client, "search_tenders", {"query": "Test IT"})["structuredContent"]["count"] == 0
    bad = call(client, "search_tenders", {"limit": 500})
    assert bad["isError"] and "limit" in bad["content"][0]["text"]


def test_readiness_screening_applies_rules_to_declared_facts(client, world):
    soon, past = (utcnow() + timedelta(days=400)).date().isoformat(), (utcnow() - timedelta(days=5)).date().isoformat()
    result = call(client, "check_bid_readiness", {"tender_id": world.tender.id, "company_name": "Alpha Supplies", "evidence": [
        {"evidence_type": "warranty_certificate", "warranty_years": 1},
        {"evidence_type": "ntn_certificate", "issued_to": "Someone Else Ltd"},
        {"evidence_type": "manufacturer_authorization", "expiry_date": past},
    ]})["structuredContent"]
    statuses = {r["key"]: r["status"] for r in result["requirements"]}
    assert statuses == {"REQ-001": "rule_checks_pass", "REQ-002": "wrong_legal_entity", "REQ-005": "expired"}
    ok = call(client, "check_bid_readiness", {"tender_id": world.tender.id, "company_name": "Alpha Supplies", "evidence": [
        {"evidence_type": "warranty_certificate", "warranty_years": 0.5},
        {"evidence_type": "manufacturer_authorization", "expiry_date": soon}]})["structuredContent"]
    assert {r["key"]: r["status"] for r in ok["requirements"]} == {
        "REQ-001": "below_threshold", "REQ-002": "missing", "REQ-005": "rule_checks_pass"}
    assert "not an eligibility decision" in ok["limits"]
