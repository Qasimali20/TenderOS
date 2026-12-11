"""Accounts: sign-up, sign-in, team management, and the public-notice path."""
from __future__ import annotations

from sqlalchemy import select

from app.api import auth as auth_api
from app.core.passwords import hash_password, verify_password
from app.db.enums import Provenance
from app.db.models import AuditEvent, Organization, SupplierProfile, Tender, TenderRequirement, User
from app.services import bid_service, discovery_service, tender_service

PASSWORD = "correct horse battery"


def _register(client, **overrides):
    body = {"organization_name": "Acme Traders", "organization_type": "supplier", "name": "Ada Khan",
            "email": "Ada@Acme.test", "password": PASSWORD} | overrides
    return client.post("/api/auth/register", json=body)


def test_password_hashing_round_trip():
    stored = hash_password(PASSWORD)
    assert stored.startswith("scrypt$") and PASSWORD not in stored
    assert verify_password(PASSWORD, stored) and not verify_password("wrong password!", stored)
    assert not verify_password(PASSWORD, None) and not verify_password(PASSWORD, "garbage")
    assert hash_password(PASSWORD) != stored  # salted


def test_register_creates_an_organisation_and_its_administrator(client, db):
    response = _register(client)
    assert response.status_code == 201
    me = response.json()["user"]
    assert me["role"] == "supplier_admin" and me["email"] == "ada@acme.test" and "team:manage" in me["permissions"]
    user = db.scalars(select(User).where(User.email == "ada@acme.test")).one()
    assert user.password_hash and PASSWORD not in user.password_hash
    assert db.get(SupplierProfile, user.organization_id).legal_name == "Acme Traders"
    token = response.json()["token"]
    assert client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).json()["organization_name"] == "Acme Traders"
    # The same email (any case) or organisation name cannot be registered twice.
    assert _register(client, organization_name="Other Co").status_code == 409
    assert _register(client, email="someone@else.test", organization_name="acme traders").status_code == 409
    authority = _register(client, organization_name="City Works", organization_type="authority", email="po@city.test")
    assert authority.json()["user"]["role"] == "procurement_officer"


def test_register_rejects_weak_input(client):
    assert _register(client, password="short").status_code == 422
    assert _register(client, email="not-an-email").status_code == 422
    assert _register(client, organization_type="platform").status_code == 422  # no self-service platform admins


def test_login_checks_the_password_and_account_state(client, db):
    _register(client)
    ok = client.post("/api/auth/login", json={"email": "ADA@acme.test", "password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["user"]["name"] == "Ada Khan"
    wrong = client.post("/api/auth/login", json={"email": "ada@acme.test", "password": "wrong password!"})
    unknown = client.post("/api/auth/login", json={"email": "nobody@acme.test", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401 and wrong.json() == unknown.json()  # no account oracle
    user = db.scalars(select(User).where(User.email == "ada@acme.test")).one()
    user.status = "disabled"
    db.commit()
    assert client.post("/api/auth/login", json={"email": "ada@acme.test", "password": PASSWORD}).status_code == 401
    assert client.get("/api/me", headers={"Authorization": f"Bearer {ok.json()['token']}"}).status_code == 401
    assert db.scalars(select(AuditEvent).where(AuditEvent.event_type == "USER_SIGNED_IN")).first()


def test_sign_in_attempts_are_throttled(client, monkeypatch):
    monkeypatch.setattr(auth_api, "_MAX_ATTEMPTS", 3)
    auth_api._attempts.clear()
    codes = [client.post("/api/auth/login", json={"email": "x@y.test", "password": "nope nope nope"}).status_code
             for _ in range(4)]
    auth_api._attempts.clear()
    assert codes == [401, 401, 401, 429]


def test_team_management_is_scoped_to_the_organisation(client, world):
    auth_api._attempts.clear()
    admin, manager, other = world.headers(world.admin_a), world.headers(world.manager_a), world.headers(world.admin_b)
    new = {"name": "New Colleague", "email": "new@a.test", "role": "bid_manager", "password": PASSWORD}
    assert client.post("/api/team", json=new, headers=manager).status_code == 403          # not an administrator
    assert client.post("/api/team", json=new | {"role": "evaluator"}, headers=admin).status_code == 422  # wrong org type
    created = client.post("/api/team", json=new, headers=admin)
    assert created.status_code == 201
    member = created.json()["id"]
    assert client.post("/api/auth/login", json={"email": "new@a.test", "password": PASSWORD}).status_code == 200
    assert {m["email"] for m in client.get("/api/team", headers=admin).json()["members"]} >= {"new@a.test", "admin@a.test"}
    assert all(m["email"] != "new@a.test" for m in client.get("/api/team", headers=other).json()["members"])
    assert client.patch(f"/api/team/{member}", json={"status": "disabled"}, headers=other).status_code == 404
    assert client.patch(f"/api/team/{world.admin_a.id}", json={"status": "disabled"}, headers=admin).status_code == 409
    assert client.patch(f"/api/team/{member}", json={"status": "disabled"}, headers=admin).json()["status"] == "disabled"
    assert client.post("/api/auth/login", json={"email": "new@a.test", "password": PASSWORD}).status_code == 401


def _public_tender(world) -> Tender:
    org = discovery_service.public_source_org(world.db)
    tender = tender_service.create_tender(world.db, authority_id=org.id, fields={
        "reference_number": "P-1", "title": "Public notice", "provenance": Provenance.REAL_PUBLIC.value,
        "source_name": "PPRA EPMS (Pakistan)", "source_ref": "TS000TEST", "source_url": "https://example.test/n"})
    current = tender_service.version(world.db, tender)
    tender.status, current.status = "published", "approved"
    world.db.commit()
    return tender


def test_public_notice_register_is_shared_and_not_lodged_here(client, world):
    tender = _public_tender(world)
    supplier, officer = world.headers(world.admin_a), world.headers(world.officer)
    assert client.get(f"/api/tenders/{tender.id}", headers=supplier).json()["public_source"] is True
    assert client.get(f"/api/tenders/{tender.id}", headers=officer).status_code == 404   # not this authority's tender
    # Analysis is refused without a bidding document, and never open to authority users of other tenders.
    assert client.post(f"/api/tenders/{tender.id}/analyze", headers=supplier).status_code == 409
    current = tender_service.version(world.db, tender)
    world.db.add(TenderRequirement(tender_id=tender.id, tender_version_id=current.id, req_key="REQ-001",
                                   description="Bidders must be registered", source_excerpt="must be registered",
                                   requirement_type="eligibility", mandatory=True))
    world.db.flush()
    assert tender_service.accept_public_register(world.db, tender) == 1
    world.db.commit()
    listed = client.get(f"/api/tenders/{tender.id}/requirements", headers=world.headers(world.admin_b)).json()
    assert [r["req_key"] for r in listed] == ["REQ-001"]                                  # shared by all suppliers
    assert client.post(f"/api/tenders/{tender.id}/analyze", headers=supplier).status_code == 409  # only once
    bid = bid_service.get_or_create(world.db, tender, world.supplier_a.id)
    bid.status = "approved_by_supplier"
    world.db.commit()
    lodged = client.post(f"/api/supplier/bids/{bid.id}/lodge", headers=supplier)
    assert lodged.status_code == 409 and "submit it there" in lodged.json()["detail"]
    assert world.db.scalars(select(Organization).where(Organization.name == discovery_service.PUBLIC_SOURCE_ORG)).one()


def test_unverified_organisations_cannot_deal_with_others_until_the_platform_verifies_them(client, world, db):
    from app.db.enums import OrgType, Role
    from app.tests.conftest import pdf_bytes

    auth_api._attempts.clear()
    admin_org = Organization(name="Platform", organization_type=OrgType.PLATFORM.value, verification_status="verified")
    db.add(admin_org)
    db.flush()
    platform_admin = world._user(admin_org, Role.PLATFORM_ADMIN, "root@p.test")
    db.commit()
    registered = _register(client, organization_name="New Traders", email="owner@new.test")
    token = {"Authorization": f"Bearer {registered.json()['token']}"}
    assert registered.json()["user"]["organization_verified"] is False
    new_org = db.scalars(select(Organization).where(Organization.name == "New Traders")).one()

    # Private work is allowed; lodging a bid with an authority is not.
    bid = bid_service.get_or_create(db, world.tender, new_org.id)
    bid.status = "approved_by_supplier"
    db.commit()
    refused = client.post(f"/api/supplier/bids/{bid.id}/lodge", headers=token)
    assert refused.status_code == 403 and "must be verified" in refused.json()["detail"]

    submitted = client.post("/api/organization/verification", headers=token, data={"registration_number": "SECP-0001"},
                            files={"file": ("registration.pdf", pdf_bytes("Certificate of incorporation"), "application/pdf")})
    assert submitted.status_code == 200 and submitted.json()["verification_status"] == "pending"
    assert client.get("/api/admin/organizations", headers=token).status_code == 403            # not for ordinary users
    root = world.headers(platform_admin)
    listing = client.get("/api/admin/organizations", headers=root).json()
    assert listing[0]["name"] == "New Traders" and listing[0]["contact"]["email"] == "owner@new.test"  # pending first
    assert client.get(f"/api/documents/{listing[0]['verification_document_id']}", headers=root).status_code == 200
    url = f"/api/admin/organizations/{new_org.id}/verification"
    assert client.post(url, json={"decision": "rejected"}, headers=root).status_code == 422       # a reason is required
    assert client.post(url, json={"decision": "rejected", "note": "Number does not match"}, headers=root).json()["verification_status"] == "rejected"
    assert client.post(f"/api/supplier/bids/{bid.id}/lodge", headers=token).status_code == 403
    assert client.post(url, json={"decision": "verified"}, headers=root).json()["verification_status"] == "verified"
    assert client.get("/api/me", headers=token).json()["organization_verified"] is True
    assert client.post(f"/api/supplier/bids/{bid.id}/lodge", headers=token).status_code != 403    # the gate is open now
    assert db.scalars(select(AuditEvent).where(AuditEvent.event_type == "ORGANIZATION_VERIFICATION_DECIDED")).first()


def test_unverified_authority_cannot_publish(client, world, db):
    world.authority.verification_status = "unverified"
    db.commit()
    response = client.post(f"/api/tenders/{world.tender.id}/publish", headers=world.headers(world.officer))
    assert response.status_code == 403 and "publish a tender" in response.json()["detail"]
