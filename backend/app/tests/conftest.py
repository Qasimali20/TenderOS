"""Test harness: an isolated database (tenderos_test), no model endpoints, deterministic stand-ins for
model calls. Environment is set before any application module is imported."""
from __future__ import annotations

import os
import tempfile

_BASE = os.environ.get("TEST_DATABASE_SERVER", "postgresql+psycopg://tenderos:tenderos@localhost:5437")
os.environ.update(
    APP_ENV="test", DATABASE_URL=f"{_BASE}/tenderos_test", INFERENCE_MODE="fixture", SECRET_KEY="test-secret-key-for-the-isolated-test-database",
    DOCUMENT_STORAGE_PATH=tempfile.mkdtemp(prefix="tenderos-test-docs-"), LLM_BASE_URL="", REASONING_BASE_URL="",
    EMBEDDING_BASE_URL="", OCR_BASE_URL="", VISION_BASE_URL="", RERANKER_BASE_URL="",
    EXPENSIVE_CALLS_PER_MINUTE="1000", WELLKNOWN_HANDLE="", WELLKNOWN_API_KEY="", PROXY_SHARED_SECRET="",
)

from datetime import date, datetime, timedelta  # noqa: E402

import pymupdf  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()


def _ensure_database() -> None:
    admin = create_engine(f"{_BASE}/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        if not connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = 'tenderos_test'")):
            connection.execute(text("CREATE DATABASE tenderos_test"))
    admin.dispose()


_ensure_database()

from fastapi.testclient import TestClient  # noqa: E402

from app.agents import compliance as compliance_agent  # noqa: E402
from app.core.auth import Principal, issue_token  # noqa: E402
from app.db.base import Base, utcnow  # noqa: E402
from app.db.enums import OrgType, Role  # noqa: E402
from app.db.models import (  # noqa: E402
    EvaluationCriterion,
    EvaluationRubric,
    Organization,
    SupplierEvidence,
    SupplierProfile,
    Tender,
    TenderRequirement,
    TenderVersion,
    User,
)
from app.db.session import SessionLocal, engine  # noqa: E402
from app.llm.client import CallMeta  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.agents import Corroboration  # noqa: E402
from app.services import document_service  # noqa: E402

TRIGGER = """
CREATE OR REPLACE FUNCTION audit_events_immutable() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'audit_events is append-only'; END; $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_audit_events_immutable ON audit_events;
CREATE TRIGGER trg_audit_events_immutable BEFORE UPDATE OR DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION audit_events_immutable();
"""


@pytest.fixture(scope="session", autouse=True)
def schema():
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text(TRIGGER))
    yield


@pytest.fixture(autouse=True)
def clean(schema):
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def client():
    return TestClient(app)


def pdf_bytes(body: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(40, 40, 555, 800), body, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


class World:
    """A small two-supplier, one-authority world with a published tender, built without any model call."""

    def __init__(self, db) -> None:
        self.db = db
        self.authority = self._org("Test Authority", OrgType.AUTHORITY)
        self.other_authority = self._org("Other Authority", OrgType.AUTHORITY)
        self.supplier_a = self._org("Alpha Supplies", OrgType.SUPPLIER)
        self.supplier_b = self._org("Beta Traders", OrgType.SUPPLIER)
        self.officer = self._user(self.authority, Role.PROCUREMENT_OFFICER, "officer@t.test")
        self.evaluator = self._user(self.authority, Role.EVALUATOR, "evaluator@t.test")
        self.approver = self._user(self.authority, Role.APPROVER, "approver@t.test")
        self.outsider = self._user(self.other_authority, Role.PROCUREMENT_OFFICER, "outsider@t.test")
        self.admin_a = self._user(self.supplier_a, Role.SUPPLIER_ADMIN, "admin@a.test")
        self.manager_a = self._user(self.supplier_a, Role.BID_MANAGER, "manager@a.test")
        self.admin_b = self._user(self.supplier_b, Role.SUPPLIER_ADMIN, "admin@b.test")
        for org in (self.supplier_a, self.supplier_b):
            db.add(SupplierProfile(organization_id=org.id, legal_name=org.name, categories=["IT equipment"]))
        self.tender = self._tender()
        db.commit()

    def _org(self, name: str, kind: OrgType) -> Organization:
        org = Organization(name=name, organization_type=kind.value, verification_status="verified")
        self.db.add(org)
        self.db.flush()
        return org

    def _user(self, org: Organization, role: Role, email: str) -> User:
        user = User(organization_id=org.id, role=role.value, email=email, name=email.split("@")[0])
        self.db.add(user)
        self.db.flush()
        return user

    def _tender(self) -> Tender:
        deadline = utcnow() + timedelta(days=7)
        tender = Tender(authority_id=self.authority.id, reference_number="T-1", title="Test IT tender",
                        status="published", deadline=deadline, provenance="user_upload")
        self.db.add(tender)
        self.db.flush()
        self.version = TenderVersion(tender_id=tender.id, version_number=1, deadline=deadline, status="approved")
        self.db.add(self.version)
        self.db.flush()
        specs = [
            ("REQ-001", "Warranty of at least one year", "shall carry a minimum warranty of one (01) year", "eligibility",
             True, {"evidence_types": ["warranty_certificate"], "check": "min_warranty_years", "value": 1}),
            ("REQ-002", "NTN registration", "FBR (NTN)", "registration", True, {"evidence_types": ["ntn_certificate"]}),
            ("REQ-003", "Submission deadline", "The deadline for Bids submission is: Friday", "submission", True,
             {"evidence_types": [], "check": "submission_deadline", "value": deadline.isoformat()}),
            ("REQ-004", "Completed contracts", "Relevant successfully completed contracts", "evaluation", False,
             {"evidence_types": ["completed_contract"], "fact_key": "completed_contracts", "criterion": "C1"}),
            ("REQ-005", "Manufacturer authorization", "Manufacturer Authorization form", "certification", True,
             {"evidence_types": ["manufacturer_authorization"]}),
        ]
        for key, description, excerpt, kind, mandatory, rule in specs:
            self.db.add(TenderRequirement(
                tender_id=tender.id, tender_version_id=self.version.id, req_key=key, description=description,
                source_excerpt=excerpt, requirement_type=kind, mandatory=mandatory, rule=rule, approved=True,
                extraction_status="verified_citation", page_number=1))
        rubric = EvaluationRubric(tender_id=tender.id, tender_version_id=self.version.id, status="approved",
                                  selection_method="LCBS", technical_total=20, pass_mark=8,
                                  approved_by=self.officer.id, approved_at=utcnow())
        self.db.add(rubric)
        self.db.flush()
        self.db.add(EvaluationCriterion(
            rubric_id=rubric.id, crit_key="C1", name="Completed contracts", weight=20, fact_key="completed_contracts",
            requirement_keys=["REQ-004"], position=1,
            bands=[{"label": "2 or more", "marks": 20, "op": ">=", "value": 2},
                   {"label": "1", "marks": 8, "op": "==", "value": 1}]))
        return tender

    def principal(self, user: User) -> Principal:
        org = self.db.get(Organization, user.organization_id)
        return Principal(user.id, user.name, user.email, Role(user.role), org.id, org.name,
                         OrgType(org.organization_type))

    def headers(self, user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {issue_token(user)}"}

    def evidence(self, org: Organization, kind: str, body: str, *, expiry: date | None = None,
                 issued_to: str | None = None, verified: bool = True, **attributes) -> SupplierEvidence:
        stored = document_service.store_document(
            self.db, organization_id=org.id, uploaded_by=None, filename=f"{kind}-{len(body)}.pdf",
            data=pdf_bytes(body), classification="supplier_evidence", embed=False)
        row = SupplierEvidence(organization_id=org.id, document_id=stored.document.id, evidence_type=kind,
                               title=kind.replace("_", " "), expiry_date=expiry, issued_to=issued_to,
                               verification_status="verified" if verified else "supplier_declared",
                               attributes=attributes)
        self.db.add(row)
        self.db.commit()
        return row

    def standard_evidence(self, org: Organization, *, warranty_years: int = 1, contracts: int = 2,
                          maf_expiry: date | None = None) -> None:
        self.evidence(org, "warranty_certificate", f"Warranty of {warranty_years} years.", warranty_years=warranty_years)
        self.evidence(org, "ntn_certificate", f"NTN certificate of {org.name}.")
        self.evidence(org, "manufacturer_authorization", "Authorised dealer.",
                      expiry=maf_expiry or (utcnow() + timedelta(days=400)).date())
        for i in range(contracts):
            self.evidence(org, "completed_contract", f"Completed contract {i} for client {i}.", client=f"Client {i}",
                          value_pkr=1000 * (i + 1), status="completed")


@pytest.fixture
def world(db) -> World:
    return World(db)


@pytest.fixture
def supports(monkeypatch):
    """Stand-in for the corroboration model: always answers 'supports'. Statuses must still come out right,
    because they are decided by the rule engine."""
    calls: list[str] = []

    def fake(model_cls, *, system, user, prompt_version, **_):
        calls.append(user)
        assert model_cls is Corroboration
        return (Corroboration(verdict="supports", reason="The document states the required fact."),
                CallMeta(model="stub", mode="fixture", latency_ms=1, prompt_version=prompt_version))

    monkeypatch.setattr(compliance_agent, "generate", fake)
    return calls


__all__ = ["World", "datetime", "pdf_bytes"]
