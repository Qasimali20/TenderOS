#!/usr/bin/env python
"""Load the SAMPLE scenario used for walkthroughs: one procuring authority, one tender built from a real
public bidding document, and three sample bidders with different strengths and gaps.

    cd backend
    uv run python ../scripts/load_sample_scenario.py setup --deadline-minutes 12   # tender published, 3 sealed bids
    uv run python ../scripts/load_sample_scenario.py evaluate                      # after the deadline: open + evaluate
    uv run python ../scripts/load_sample_scenario.py remove                        # delete every sample record

Everything created here carries "(sample)" in its name. The bidding document itself is the real PPRA document
P198009; the organisations, their documents and their prices are invented for demonstration and are not
real companies. The scenario runs through the same services and agent workflows as the application.
"""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import pymupdf  # noqa: E402
from sqlalchemy import delete, or_, select, text  # noqa: E402

from app.agents import runtime  # noqa: E402
from app.config import FIXTURES_DIR, REPO_DIR, get_settings  # noqa: E402
from app.core.auth import principal_for_user  # noqa: E402
from app.core.passwords import hash_password  # noqa: E402
from app.db import models  # noqa: E402, F401
from app.db.base import Base, utcnow  # noqa: E402
from app.db.enums import OrgType, Role  # noqa: E402
from app.db.models import (  # noqa: E402
    Bid, Document, Evaluation, EvaluationRubric, Organization, SupplierEvidence, SupplierProfile, Tender, User, WorkflowRun,
)
from app.db.session import session_scope  # noqa: E402
from app.document_processing.pdf_parser import parse_pdf  # noqa: E402
from app.document_processing.structure import parse_item_specifications  # noqa: E402
from app.services import bid_service, document_service, tender_service  # noqa: E402

TAG = "(sample)"
PASSWORD = "sample-tenderos-2026"
AUTHORITY = f"Islamabad Procurement Authority {TAG}"
TENDER_REF = "SAMPLE-IT-2026-01"
SOURCE_PDF = next((FIXTURES_DIR / "tenders" / "TS0000081252E").glob("*Bidding*.pdf"), None)
FOOTER = "Sample document prepared for a TENDEROS walkthrough. Not a record of a real organisation."
QUANTITIES = [10, 10, 2, 5, 5, 2, 1, 2, 5, 1, 4, 1]
BASE_PRICES = [385_000, 245_000, 310_000, 195_000, 260_000, 185_000, 420_000, 165_000, 98_000, 290_000, 24_000, 540_000]
AUTHORITY_USERS = [(Role.PROCUREMENT_OFFICER, "Ayesha Rahman", "officer@sample-authority.test"),
                   (Role.EVALUATOR, "Bilal Hussain", "evaluator@sample-authority.test"),
                   (Role.APPROVER, "Sana Iqbal", "approver@sample-authority.test")]


def pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for body in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(56, 56, 540, 760), body, fontsize=10.5, lineheight=1.35)
        page.insert_text((56, 800), FOOTER, fontsize=7.5, color=(0.45, 0.45, 0.45))
    return doc.tobytes(deflate=True)


def offer_text(spec: str, authorised: bool) -> str:
    """A bidder's datasheet states what is offered; the tender's obligations on the bidder become statements."""
    lines = []
    for line in spec.replace("•", "\n- ").splitlines():
        low = line.lower()
        if "manufacturer authorization" in low:
            if authorised:
                lines.append("- Manufacturer authorization: a valid Manufacturer Authorization Letter in favour of the "
                             "procuring agency is lodged with this bid as a separate document.")
        elif "oem presence" in low:
            if authorised:
                lines.append("- OEM presence: the manufacturer of the offered model has a presence in Pakistan.")
        else:
            lines.append(line)
    return "\n".join(lines)


def suppliers(items: list) -> list[dict]:
    """Three sample bidders. A is complete and cheapest of the qualified bids, with a one-year warranty; B holds an
    expired quality certificate and thin experience but warrants three years; C lacks documents, offers a laptop below
    specification, and has arithmetic errors in its price schedule. So the sample corrigendum (warranty raised from
    one year to three) changes which bid still passes the mandatory gate."""
    def base(legal: str, *, ntn: str, cities: list[str], staff: int, contracts: list[tuple[str, int]], assets: tuple[int, int, int, int],
             security: int, iso_expiry: str | None, authorised: bool, delayed: int, verified: bool = True, warranty: int = 1) -> list[dict]:
        term = {1: "one (01) year", 3: "three (03) years"}[warranty]
        status = "verified" if verified else "supplier_declared"
        rows = [
            {"type": "ntn_certificate", "title": "NTN certificate", "issuer": "Federal Board of Revenue", "issue": "2019-03-11",
             "body": f"FEDERAL BOARD OF REVENUE\nTaxpayer Registration Certificate\n\nName: {legal}\nNational Tax Number (NTN): {ntn}\nStatus: Registered"},
            {"type": "gst_certificate", "title": "Sales tax registration (STRN)", "issuer": "Federal Board of Revenue", "issue": "2019-04-02",
             "body": f"FEDERAL BOARD OF REVENUE\nSales Tax Registration Certificate\n\nName: {legal}\nSTRN / GST registration number: 32-77-{ntn[:7]}\nStatus: Active"},
            {"type": "active_taxpayer_status", "title": "Active Taxpayer List status", "issuer": "Federal Board of Revenue", "issue": "2026-12-01",
             "body": f"ACTIVE TAXPAYER LIST (ATL) STATUS\n\nName: {legal}\nNTN: {ntn}\nATL status on 01 December 2026: ACTIVE"},
            {"type": "company_registration", "title": "Certificate of incorporation", "issuer": "Securities and Exchange Commission of Pakistan", "issue": "2018-09-20",
             "body": f"SECURITIES AND EXCHANGE COMMISSION OF PAKISTAN\nCertificate of Incorporation\n\nCompany: {legal}\nIncorporated under the Companies Act, 2017."},
            {"type": "warranty_certificate", "title": "Warranty undertaking", "issuer": legal, "issue": "2026-12-05", "attributes": {"warranty_years": warranty},
             "body": f"WARRANTY UNDERTAKING\n\n{legal} warrants that all items offered are brand new, unused and free from defects, and carry a warranty of {term} from the date of delivery/installation."},
            {"type": "bid_security", "title": "Bid security - pay order", "issuer": "National Bank of Pakistan", "issue": "2026-12-08", "attributes": {"amount": security, "instrument": "Pay Order"},
             "body": f"PAY ORDER\n\nPay to: the procuring agency named in the bidding document\nAmount: PKR {security:,}\nOn account of: {legal}\nPurpose: Bid security"},
            {"type": "audited_financials", "title": "Audited financial statements FY 2025-26", "issuer": "Chartered Accountants", "issue": "2026-09-30",
             "attributes": dict(zip(("total_assets", "total_liabilities", "current_assets", "current_liabilities"), assets, strict=True)),
             "body": f"AUDITED STATEMENT OF FINANCIAL POSITION - {legal}\nYear ended 30 June 2026\n\nTotal assets: PKR {assets[0]:,}\nTotal liabilities: PKR {assets[1]:,}\nCurrent assets: PKR {assets[2]:,}\nCurrent liabilities: PKR {assets[3]:,}"},
            {"type": "litigation_declaration", "title": "Declaration of litigation and contract performance", "issuer": legal, "issue": "2026-12-05", "attributes": {"adverse_instances": 0},
             "body": f"DECLARATION\n\n{legal} declares that in the last five years no contract awarded to it has been terminated for default, and no adverse litigation or arbitration award stands against it. Adverse instances: none."},
            {"type": "current_contracts_statement", "title": "Statement of current contractual commitments", "issuer": legal, "issue": "2026-12-05", "attributes": {"delayed": delayed},
             "body": f"CURRENT CONTRACTUAL COMMITMENTS - {legal}\n\nOngoing contracts: 3\nContracts running behind schedule: {delayed}"},
            {"type": "staff_list", "title": "List of technical staff", "issuer": legal, "issue": "2026-12-05", "attributes": {"technical_staff": staff},
             "body": f"TECHNICAL STAFF - {legal}\n\nNumber of qualified technical staff on payroll: {staff}\n" + "\n".join(f"{i + 1}. Technical engineer, IT hardware support" for i in range(staff))},
            {"type": "office_proof", "title": "Proof of support offices", "issuer": legal, "issue": "2026-12-05", "attributes": {"cities": cities},
             "body": f"SUPPORT OFFICES - {legal}\n\nThe company maintains staffed support offices in: {', '.join(cities)}."},
        ]
        if authorised:
            rows += [
                {"type": "manufacturer_authorization", "title": "Manufacturer authorization letter", "issuer": "Authorised distributor", "issue": "2026-11-25", "expiry": "2027-11-24",
                 "body": f"MANUFACTURER AUTHORIZATION LETTER\n\nWe authorise {legal} to bid for, supply and support our products for the procurement of IT equipment. This authorization is valid until 24 November 2027."},
                {"type": "non_blacklisting_undertaking", "title": "Undertaking of non-blacklisting", "issuer": legal, "issue": "2026-12-05",
                 "body": f"UNDERTAKING\n\n{legal} has not been blacklisted or debarred by any government department or public sector organisation."},
            ]
        if iso_expiry:
            rows.append({"type": "quality_certificate", "title": "ISO 9001:2015 certificate", "issuer": "Accredited certification body", "issue": "2023-06-01", "expiry": iso_expiry,
                         "attributes": {"standard": "ISO 9001:2015"}, "body": f"CERTIFICATE OF REGISTRATION\n\n{legal}\nQuality management system: ISO 9001:2015\nValid until: {iso_expiry}"})
        for index, (client, value) in enumerate(contracts, start=1):
            rows.append({"type": "completed_contract", "title": f"Completion certificate - {client}", "issuer": client, "issue": f"202{3 + index % 3}-0{index + 1}-15",
                         "attributes": {"status": "completed", "client": client, "value_pkr": value},
                         "body": f"COMPLETION CERTIFICATE\n\nClient: {client}\nContractor: {legal}\nScope: supply and installation of IT equipment\nContract value: PKR {value:,}\nStatus: completed satisfactorily."})
        for row in rows:
            row.setdefault("issued_to", legal)
            row["verification"] = status
        return rows

    def datasheets(prefix: str, legal: str, *, only: int | None = None, authorised: bool = True, deviation: tuple[str, str, str] | None = None) -> list[dict]:
        sheets = []
        for index, item in enumerate(items[:only] if only else items, start=1):
            spec = offer_text(item.specification, authorised)
            if deviation and item.item == deviation[0]:
                spec = spec.replace(deviation[1], deviation[2])
            sheets.append({"type": "oem_datasheet", "title": f"Technical datasheet - {item.item}", "issuer": legal, "issue": "2026-12-01", "issued_to": legal,
                           "attributes": {"item": item.item, "offered_model": f"{prefix}-{index:02d}"}, "verification": "verified", "datasheet": True,
                           "body": f"TECHNICAL COMPLIANCE STATEMENT AND DATASHEET\n\nBidder: {legal}\nItem: {item.item}\nOffered model: {prefix}-{index:02d}\n\nSpecification of the offered model:{spec}\n\nCondition: brand new, unused, in original packaging."})
        return sheets

    def schedule(factor: float, errors: dict[int, int] | None = None, only: int | None = None) -> list[dict]:
        lines = []
        for index, item in enumerate(items[:only] if only else items):
            unit = round(BASE_PRICES[index] * factor / 500) * 500
            lines.append({"item": item.item, "quantity": QUANTITIES[index], "unit_price": unit,
                          "total_price": unit * QUANTITIES[index] + (errors or {}).get(index, 0)})
        return lines

    a, b, c = f"Margalla Systems (Pvt) Ltd {TAG}", f"Indus Technologies (Pvt) Ltd {TAG}", f"Chenab Traders {TAG}"
    return [
        {"legal": a, "email": "admin@margalla-sample.test", "user": "Hamza Tariq", "registration": "SECP-0098451",
         "profile": {"summary": "Supplies and supports IT equipment for public sector offices.", "categories": ["IT equipment", "Computer hardware", "Printers and scanners"],
                     "capabilities": ["Supply", "Installation", "Commissioning", "After-sales support"], "locations": ["Islamabad", "Rawalpindi", "Lahore"]},
         "evidence": base(a, ntn="4418822-6", cities=["Islamabad", "Rawalpindi"], staff=6, security=110_000, iso_expiry="2027-05-31", authorised=True, delayed=0,
                          contracts=[("Capital Development Authority", 18_400_000), ("Higher Education Commission", 22_100_000), ("Pakistan Railways", 9_800_000),
                                     ("National Highway Authority", 14_250_000), ("Federal Board of Revenue", 31_600_000)],
                          assets=(182_000_000, 61_000_000, 96_000_000, 38_000_000)) + datasheets("MS", a),
         "prices": schedule(1.00)},
        {"legal": b, "email": "admin@indus-sample.test", "user": "Sara Qureshi", "registration": "SECP-0112907",
         "profile": {"summary": "Certified reseller of computer hardware and office equipment.", "categories": ["IT equipment", "Office equipment"],
                     "capabilities": ["Supply", "Installation"], "locations": ["Islamabad", "Karachi"]},
         "evidence": base(b, ntn="5120347-1", cities=["Islamabad"], staff=2, security=110_000, iso_expiry="2026-08-31", authorised=True, delayed=0, warranty=3,
                          contracts=[("Sindh Education Department", 7_200_000), ("Karachi Port Trust", 5_900_000)],
                          assets=(74_000_000, 39_000_000, 41_000_000, 22_000_000)) + datasheets("IT", b),
         "prices": schedule(1.06)},
        {"legal": c, "email": "admin@chenab-sample.test", "user": "Faisal Chaudhry", "registration": "FIRM-GRW-2231",
         "profile": {"summary": "General trading firm supplying electronics and office goods.", "categories": ["General trading", "Electronics"],
                     "capabilities": ["Supply"], "locations": ["Gujranwala", "Lahore"]},
         "evidence": base(c, ntn="3907561-9", cities=["Gujranwala"], staff=3, security=100_000, iso_expiry=None, authorised=False, delayed=1, verified=False,
                          contracts=[("District Government Gujranwala", 3_100_000), ("Punjab Small Industries Corporation", 2_650_000)],
                          assets=(58_000_000, 21_000_000, 33_000_000, 14_000_000)) + datasheets("CT", c, only=7, authorised=False, deviation=("Laptop", "32 GB", "16 GB")),
         "prices": schedule(0.93, errors={0: 150_000, 4: -65_000})},
    ]


def ensure_org(db, name: str, kind: OrgType, registration: str | None = None) -> Organization:
    org = db.scalars(select(Organization).where(Organization.name == name)).first()
    if org is None:
        org = Organization(name=name, organization_type=kind.value, verification_status="verified", registration_number=registration,
                           verification_note="Sample organisation created by scripts/load_sample_scenario.py", verified_at=utcnow())
        db.add(org)
        db.flush()
    return org


def ensure_user(db, org: Organization, role: Role, name: str, email: str) -> User:
    user = db.scalars(select(User).where(User.email == email)).first()
    if user is None:
        user = User(organization_id=org.id, role=role.value, name=name, email=email, password_hash=hash_password(PASSWORD))
        db.add(user)
        db.flush()
    return user


def run(db, principal, workflow: str, *, object_type: str, object_id: str, title: str, state: dict) -> None:
    started = time.perf_counter()
    result = runtime.launch(db, principal, workflow, object_type=object_type, object_id=object_id, title=title, state=state, wait=True)
    print(f"    {workflow}: {result.status} in {time.perf_counter() - started:.0f}s", flush=True)
    if result.status == "failed":
        raise SystemExit(f"{workflow} failed: {result.error}")


def setup(deadline_minutes: float) -> None:
    if SOURCE_PDF is None:
        raise SystemExit("The PPRA bidding document for TS0000081252E is not in the local store. Run the source sync first.")
    data = SOURCE_PDF.read_bytes()
    items = parse_item_specifications([(p.page_number, p.text) for p in parse_pdf(data)])
    with session_scope() as db:
        if db.scalars(select(Tender).where(Tender.reference_number == TENDER_REF)).first():
            raise SystemExit("The sample scenario is already loaded. Run 'remove' first to rebuild it.")
        authority = ensure_org(db, AUTHORITY, OrgType.AUTHORITY, "GOV-ICT-PROC-014")
        users = {role: ensure_user(db, authority, role, name, email) for role, name, email in AUTHORITY_USERS}
        officer = principal_for_user(users[Role.PROCUREMENT_OFFICER], authority)
        deadline = utcnow() + timedelta(minutes=deadline_minutes)
        tender = tender_service.create_tender(db, authority_id=authority.id, fields={
            "reference_number": TENDER_REF, "title": f"Procurement of IT Equipment {TAG}", "buyer_name": AUTHORITY, "category": "Goods / Equipments",
            "location": "Islamabad", "procedure": "Single Stage-Two Envelope", "deadline": deadline, "bid_security": 110_000,
            "description": "Sample tender run on TENDEROS. The bidding document is the real PPRA document P198009; the authority and bidders are samples.",
            "provenance": "user_upload"})
        stored = document_service.store_document(db, organization_id=authority.id, uploaded_by=officer.user_id, filename="bidding-document.pdf",
                                                 data=data, classification="tender_document")
        tender_service.attach_document(db, tender, stored.document)
        db.commit()
        tender_id = tender.id
        print(f"authority and tender {TENDER_REF} created; deadline {deadline:%H:%M:%S} UTC", flush=True)
        run(db, officer, "tender_analysis", object_type="tender", object_id=tender_id, title=f"Analyse tender {TENDER_REF}", state={"tender_id": tender_id})
        db.refresh(tender)
        tender_service.approve_requirements(db, officer, tender)
        tender_service.approve_rubric(db, officer, tender)
        tender_service.publish(db, officer, tender)
        tender_service.set_deadline(tender, tender_service.version(db, tender), deadline)
        db.commit()
        print("    requirements and rubric approved; tender published", flush=True)

    for spec in suppliers(items):
        with session_scope() as db:
            org = ensure_org(db, spec["legal"], OrgType.SUPPLIER, spec["registration"])
            user = ensure_user(db, org, Role.SUPPLIER_ADMIN, spec["user"], spec["email"])
            principal = principal_for_user(user, org)
            if db.get(SupplierProfile, org.id) is None:
                db.add(SupplierProfile(organization_id=org.id, legal_name=spec["legal"], registrations={"registration": spec["registration"]}, **spec["profile"]))
            sheets = [e for e in spec["evidence"] if e.get("datasheet")]
            sheet_doc = document_service.store_document(db, organization_id=org.id, uploaded_by=user.id, filename="technical-datasheets.pdf",
                                                        data=pdf([e["body"] for e in sheets]), classification="supplier_evidence").document if sheets else None
            page = 0
            for item in spec["evidence"]:
                attributes = dict(item.get("attributes", {}))
                if item.get("datasheet"):
                    page += 1
                    document, attributes["page_start"] = sheet_doc, page
                else:
                    document = document_service.store_document(db, organization_id=org.id, uploaded_by=user.id, filename=f"{item['title'].lower().replace(' ', '-')[:60]}.pdf",
                                                               data=pdf([item["body"]]), classification="supplier_evidence").document
                db.add(SupplierEvidence(organization_id=org.id, document_id=document.id, evidence_type=item["type"], title=item["title"], issuer=item.get("issuer"),
                                        issued_to=item.get("issued_to"), issue_date=date.fromisoformat(item["issue"]),
                                        expiry_date=date.fromisoformat(item["expiry"]) if item.get("expiry") else None,
                                        verification_status=item["verification"], attributes=attributes))
            db.flush()
            tender = db.get(Tender, tender_id)
            bid = bid_service.get_or_create(db, tender, org.id)
            bid.price_schedule = spec["prices"]
            bid.declared_total = sum(line["total_price"] for line in spec["prices"])
            bid.declared_facts = {"bid_validity_days": 120, "delivery_days": 30}
            db.commit()
            print(f"{spec['legal']}: {len(spec['evidence'])} evidence records", flush=True)
            run(db, principal, "opportunity_matching", object_type="supplier", object_id=org.id, title="Match the sample tender",
                state={"supplier_id": org.id, "params": {"tender_ids": [tender_id]}})
            run(db, principal, "bid_preparation", object_type="bid", object_id=bid.id, title=f"Prepare bid for {TENDER_REF}",
                state={"bid_id": bid.id, "tender_id": tender_id, "supplier_id": org.id})
            db.refresh(bid)
            bid_service.approve(db, principal, bid)
            bid_service.lodge_sealed(db, principal, bid, tender)
            db.commit()
            print("    bid approved and lodged, sealed", flush=True)
    write_corrigendum()
    print(f"setup complete. After {deadline_minutes:g} minutes run: load_sample_scenario.py evaluate")


def evaluate() -> None:
    with session_scope() as db:
        tender = db.scalars(select(Tender).where(Tender.reference_number == TENDER_REF)).one()
        authority = db.get(Organization, tender.authority_id)
        users = {u.role: u for u in db.scalars(select(User).where(User.organization_id == authority.id))}
        if tender.status == "published":
            wait = (tender.deadline - utcnow()).total_seconds()
            if wait > 0:
                print(f"waiting {wait:.0f}s for the submission deadline", flush=True)
                time.sleep(wait + 2)
            bid_service.open_bids(db, principal_for_user(users[Role.PROCUREMENT_OFFICER.value], authority), tender, note="Bid opening after the submission deadline")
            db.commit()
            print("bids opened", flush=True)
        run(db, principal_for_user(users[Role.EVALUATOR.value], authority), "bid_evaluation", object_type="tender", object_id=tender.id,
            title=f"Evaluate bids for {TENDER_REF}", state={"tender_id": tender.id})


def write_corrigendum() -> Path:
    path = REPO_DIR / "docs" / "sample" / "corrigendum-1-sample.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pdf([
        f"CORRIGENDUM No. 1 {TAG}\n\nTender {TENDER_REF}: Procurement of IT Equipment\n\nThe following clause of the Bidding Document is amended.\n\n"
        'For: "All items shall be brand new, unused and free from defects and shall carry a minimum warranty of one (01) year from the date of delivery/installation."\n\n'
        'Read: "All items shall be brand new, unused and free from defects and shall carry a minimum warranty of three (03) years from the date of delivery/installation."\n\n'
        "All other terms and conditions of the Bidding Document remain unchanged."]))
    return path


def remove() -> None:
    with session_scope() as db:
        orgs = list(db.scalars(select(Organization.id).where(Organization.name.like(f"%{TAG}"))))
        tenders = list(db.scalars(select(Tender.id).where(Tender.authority_id.in_(orgs))))
        bids = list(db.scalars(select(Bid.id).where(or_(Bid.supplier_id.in_(orgs), Bid.tender_id.in_(tenders)))))
        runs = list(db.scalars(select(WorkflowRun.id).where(WorkflowRun.organization_id.in_(orgs))))
        keys = {"organization_id": orgs, "supplier_id": orgs, "authority_id": orgs, "visibility_org_id": orgs, "tender_id": tenders, "bid_id": bids, "workflow_run_id": runs,
                "evaluation_id": list(db.scalars(select(Evaluation.id).where(Evaluation.tender_id.in_(tenders)))),
                "rubric_id": list(db.scalars(select(EvaluationRubric.id).where(EvaluationRubric.tender_id.in_(tenders)))),
                "document_id": list(db.scalars(select(Document.id).where(Document.organization_id.in_(orgs))))}
        own = {"organizations": orgs, "tenders": tenders, "bids": bids, "workflow_runs": runs, "evaluations": keys["evaluation_id"],
               "evaluation_rubrics": keys["rubric_id"], "documents": keys["document_id"]}
        removed = 0
        for table in reversed(Base.metadata.sorted_tables):
            if table.name == "audit_events":  # the audit trail is append-only by design
                continue
            conditions = [table.c[column].in_(values) for column, values in keys.items() if column in table.c and values]
            if own.get(table.name):
                conditions.append(table.c.id.in_(own[table.name]))
            if conditions:
                removed += db.execute(delete(table).where(or_(*conditions))).rowcount
        for name in ("checkpoints", "checkpoint_writes", "checkpoint_blobs"):
            db.execute(text(f"DELETE FROM {name} WHERE thread_id = ANY(:runs)"), {"runs": runs})
        for org in orgs:
            shutil.rmtree(get_settings().document_storage_path / org, ignore_errors=True)
    print(f"removed {removed} sample rows from {len(orgs)} organisation(s)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=["setup", "evaluate", "remove"])
    parser.add_argument("--deadline-minutes", type=float, default=12, help="minutes from now until the sample tender's submission deadline")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    runtime.checkpointer()
    {"setup": lambda: setup(args.deadline_minutes), "evaluate": evaluate, "remove": remove}[args.stage]()
