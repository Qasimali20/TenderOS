"""Private demo workspaces: each visitor gets an isolated copy; the template never changes."""
from __future__ import annotations

from sqlalchemy import func, select

from app.db.models import AuditEvent, Bid, Evaluation, EvidenceMapping, Organization, Tender, TenderRequirement, User
from app.services import bid_service, demo_service
from app.tests.test_security import _assess


def _template(world, supports):
    for org in (world.authority, world.supplier_a, world.supplier_b):
        org.name = f"{org.name} (sample)"
    world.tender.reference_number = demo_service.TENDER_REF
    for user, email in ((world.officer, "officer@sample-authority.test"), (world.evaluator, "evaluator@sample-authority.test"),
                        (world.approver, "approver@sample-authority.test"), (world.admin_a, "admin@margalla-sample.test")):
        user.email = email
    world.standard_evidence(world.supplier_a)
    _assess(world, world.supplier_a, supports)
    bid = bid_service.get_or_create(world.db, world.tender, world.supplier_a.id)
    bid.status, world.tender.status = "opened", "bids_opened"
    world.db.add(Evaluation(tender_id=world.tender.id, rubric_id=world.db.scalar(select(func.min(EvidenceMapping.id))) and
                            __import__("app.services.tender_service", fromlist=["x"]).rubric(world.db, world.tender).id,
                            tender_version_number=1, results={"bids": [{"bid_id": bid.id}]}))
    world.db.commit()
    return bid


def test_each_visitor_gets_an_isolated_copy_and_the_template_is_untouched(client, world, supports):
    template_bid = _template(world, supports)
    assert client.get("/api/demo").json()["available"] is True
    before = {t: world.db.scalar(select(func.count()).select_from(t)) for t in (Organization, Tender, TenderRequirement, Bid, EvidenceMapping)}

    first = client.post("/api/demo/sign-in", json={"persona": "officer"}).json()
    second = client.post("/api/demo/sign-in", json={"persona": "officer"}).json()
    assert first["workspace"] != second["workspace"] and first["landing"].startswith("/app/workbench/TND-")
    a, b = ({"Authorization": f"Bearer {r['token']}"} for r in (first, second))
    tender_a, tender_b = first["landing"].rsplit("/", 1)[1], second["landing"].rsplit("/", 1)[1]
    assert len({tender_a, tender_b, world.tender.id}) == 3

    # Each copy is complete: same requirement count, own identifiers, own evaluation that points at its own bid.
    world.db.expire_all()
    for table, count in before.items():
        expected = count + 6 if table is Organization else count * 3  # one of the four organisations is not a sample one
        assert world.db.scalar(select(func.count()).select_from(table)) == expected, table.__name__
    assert client.get(f"/api/tenders/{tender_a}/requirements", headers=a).status_code == 200
    evaluation = client.get(f"/api/tenders/{tender_a}/evaluation", headers=a).json()
    copied_bid = evaluation["results"]["bids"][0]["bid_id"]
    assert copied_bid != template_bid.id and world.db.get(Bid, copied_bid).tender_id == tender_a

    # Documents in a copy open: the copy has its own document record, backed by the template's stored file.
    evidence = client.get("/api/supplier/evidence", headers={"Authorization": f"Bearer {client.post('/api/demo/sign-in', json={'persona': 'supplier', 'workspace': first['workspace']}).json()['token']}"}).json()
    assert evidence and client.get(f"/api/documents/{evidence[0]['document_id']}/pages/1/image",
                                   headers={"Authorization": f"Bearer {client.post('/api/demo/sign-in', json={'persona': 'supplier', 'workspace': first['workspace']}).json()['token']}"}).status_code == 200
    template_evidence = client.get("/api/supplier/evidence", headers=world.headers(world.admin_a)).json()
    assert evidence[0]["document_id"] != template_evidence[0]["document_id"]

    # A copied bidder keeps its legal name, so a certificate issued to it still passes the legal-entity rule.
    from app.db.models import SupplierProfile
    copied_supplier = world.db.scalars(select(User).where(User.email == f"admin+{first['workspace'].lower()}@margalla-sample.test")).one()
    assert world.db.get(SupplierProfile, copied_supplier.organization_id).legal_name == world.db.get(SupplierProfile, world.supplier_a.id).legal_name

    # Isolation: one visitor's copy is invisible to another, and to the template's own users.
    assert client.get(f"/api/tenders/{tender_b}/evaluation", headers=a).status_code == 404
    assert client.get(f"/api/tenders/{tender_a}", headers=world.headers(world.officer)).status_code == 404
    guide = client.get("/api/demo/guide", headers=a).json()
    assert guide == {"demo": True, "workspace": first["workspace"], "role": "procurement_officer", "tender_id": tender_a,
                     "tender_version": 1, "tender_status": "bids_opened", "amendment_id": None, "amendment_status": None,
                     "evaluation_status": "in_review", "evaluation_version": 1}
    assert client.get("/api/demo/guide", headers=world.headers(world.outsider)).json() == {"demo": False}

    # Returning to the same copy in another role reuses it; copies cannot be entered with a password.
    again = client.post("/api/demo/sign-in", json={"persona": "supplier", "workspace": first["workspace"]}).json()
    assert again["workspace"] == first["workspace"] and again["user"]["role"] == "supplier_admin"
    assert again["landing"] == f"/app/bid-studio/{tender_a}"
    copy_user = world.db.scalars(select(User).where(User.email == f"officer+{first['workspace'].lower()}@sample-authority.test")).one()
    assert copy_user.password_hash is None

    # Changing a copy does not change the template; removing a copy removes only that copy.
    world.db.get(Tender, tender_a).title = "changed in a copy"
    world.db.commit()
    world.db.refresh(world.tender)
    assert world.tender.title == "Test IT tender"
    demo_service.delete_scenario(world.db, demo_service.copy_org_ids(world.db, first["workspace"]))
    world.db.commit()
    assert world.db.get(Tender, tender_a) is None and world.db.get(Tender, tender_b) is not None
    assert world.db.scalar(select(func.count()).select_from(Organization).where(Organization.name.like("%(sample)"))) == 3
    assert world.db.scalars(select(AuditEvent).where(AuditEvent.event_type == "DEMO_WORKSPACE_ENTERED")).first()


def test_demo_is_unavailable_without_a_template_and_template_can_be_locked(client, world, monkeypatch):
    assert client.get("/api/demo").json()["available"] is False
    assert client.post("/api/demo/sign-in", json={"persona": "officer"}).status_code == 503
    assert client.post("/api/demo/sign-in", json={"persona": "admin"}).status_code == 422
    from app.api import auth
    from app.core.passwords import hash_password

    world.authority.name = "Test Authority (sample)"
    world.officer.password_hash = hash_password("a-long-sample-password")
    world.db.commit()
    body = {"email": world.officer.email, "password": "a-long-sample-password"}
    assert client.post("/api/auth/login", json=body).status_code == 200
    monkeypatch.setattr(auth.get_settings(), "demo_lock_template", True)
    locked = client.post("/api/auth/login", json=body)
    assert locked.status_code == 403 and "Try the demo" in locked.json()["detail"]


def test_a_demo_copy_is_invisible_outside_its_own_workspace(client, world, supports):
    """Every copy publishes its own sample tender. It must not reach other visitors, registered organisations,
    the public tool server, or be confused with a registered organisation."""
    _template(world, supports)
    world.supplier_b.name = "Beta Traders"  # a registered supplier, not part of the sample scenario
    world.db.commit()
    registered = world.headers(world.admin_b)
    first = client.post("/api/demo/sign-in", json={"persona": "supplier"}).json()
    second = client.post("/api/demo/sign-in", json={"persona": "supplier"}).json()
    a, b = ({"Authorization": f"Bearer {r['token']}"} for r in (first, second))
    tender_a, tender_b = first["landing"].rsplit("/", 1)[1], second["landing"].rsplit("/", 1)[1]

    def sample_ids(headers):
        rows = client.get("/api/tenders", headers=headers).json()
        return {t["id"] for t in (rows if isinstance(rows, list) else rows["items"]) if t["reference_number"] == demo_service.TENDER_REF}

    # A visitor's supplier sees its own copy only: not the template, not another visitor's copy.
    assert sample_ids(a) == {tender_a} and sample_ids(b) == {tender_b}
    for path in ("", "/requirements", "/amendments"):
        assert client.get(f"/api/tenders/{tender_b}{path}", headers=a).status_code == 404
    assert client.get(f"/api/tenders/{world.tender.id}", headers=a).status_code == 404
    # A registered supplier sees the public sample template, never a visitor's copy.
    assert sample_ids(registered) == {world.tender.id}
    assert client.get(f"/api/tenders/{tender_a}", headers=registered).status_code == 404
    # The public tool server resolves the sample reference to the template, and no copy by its identifier.
    call = lambda ref: client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {  # noqa: E731
        "name": "get_tender", "arguments": {"tender_id": ref}}}).text
    assert world.tender.id in call(demo_service.TENDER_REF) and tender_a not in call(demo_service.TENDER_REF)
    assert "No published tender" in call(tender_a)

    # Nobody can register as, or into, the sample scenario.
    reserved = {"organization_type": "supplier", "name": "Mallory", "password": "a-long-enough-password-1"}
    assert client.post("/api/auth/register", json=reserved | {"organization_name": f"Evil (sample · {first['workspace']})",
                                                              "email": "mallory@example.org"}).status_code == 422
    assert client.post("/api/auth/register", json=reserved | {"organization_name": "Honest Ltd",
                                                              "email": f"admin+{first['workspace'].lower()}@margalla-sample.test"}).status_code == 422

    # A demo workspace is anonymous, so its agent runs are capped like an unverified organisation's.
    from app.core import rate_limit
    from app.core.auth import principal_for_user
    from app.db.models import WorkflowRun
    from fastapi import HTTPException
    import pytest
    user, org = demo_service.user_for(world.db, first["workspace"], "admin@margalla-sample.test")
    principal = principal_for_user(user, org)
    assert principal.organization_verified
    cap = rate_limit.get_settings().unverified_daily_workflows
    world.db.add_all([WorkflowRun(organization_id=org.id, workflow_type="bid_preparation", status="completed", title="run",
                                  object_type="bid", object_id="BID-x", started_by=user.id) for _ in range(cap)])
    world.db.commit()
    rate_limit._hits.clear()
    with pytest.raises(HTTPException) as refused:
        rate_limit.expensive(principal, world.db)
    assert refused.value.status_code == 429 and "fresh demo workspace" in refused.value.detail
