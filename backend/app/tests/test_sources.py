"""Public-source connectors and the dashboards' analytics, with the network replaced by canned responses."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx

from app.agents import tender_analysis
from app.connectors.ppra import PPRAConnector
from app.connectors.ted import TEDConnector
from app.connectors.world_bank import WorldBankConnector, render_notice_pdf
from app.db.models import Tender
from app.services import discovery_service, tender_service
from app.tests.conftest import pdf_bytes

FUTURE = (datetime.now(UTC) + timedelta(days=20)).strftime("%Y-%m-%dT00:00:00Z")
PAST = (datetime.now(UTC) - timedelta(days=2)).strftime("%Y-%m-%dT00:00:00Z")


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _wb_row(notice_id: str, deadline: str, **extra) -> dict:
    return {"id": notice_id, "bid_description": f"Supply of pumps {notice_id}", "bid_reference_no": f"REF-{notice_id}",
            "contact_organization": "Irrigation Department", "project_ctry_name": "Pakistan", "project_name": "Water Project",
            "procurement_group": "GO", "procurement_method_name": "Request for Bids", "submission_deadline_date": deadline,
            "submission_deadline_time": "14:30", "submission_date": PAST,
            "notice_text": "<p>Bidders shall provide a bid security.</p>" + "<p>Eligibility text.</p>" * 20, **extra}


def test_world_bank_connector_keeps_only_open_unknown_notices():
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params.get("project_ctry_name_exact"))
        return httpx.Response(200, json={"procnotices": [
            _wb_row("OP1", FUTURE), _wb_row("OP2", PAST), _wb_row("OP3", FUTURE), _wb_row("OP4", FUTURE)]})

    fetched = list(WorldBankConnector(["Pakistan"]).fetch_new(_client(handler), {"WB:OP3"}, limit=5))
    assert [f.notice.source_ref for f in fetched] == ["WB:OP1", "WB:OP4"]       # closed and already-known are skipped
    notice = fetched[0].notice
    assert (notice.category, notice.location, notice.reference_number) == ("Goods", "Pakistan", "REF-OP1")
    assert notice.deadline.hour == 14 and notice.deadline.minute == 30 and notice.estimated_value is None
    (document, data), = fetched[0].files
    assert document.kind == "tender_notice" and data.startswith(b"%PDF-")       # notice text laid out for page citation
    assert len(list(WorldBankConnector().fetch_new(_client(handler), set(), limit=1))) == 1
    assert seen == ["Pakistan", None]                                           # the country filter is sent only when configured


def test_notice_pdf_keeps_the_source_wording():
    import pymupdf

    with pymupdf.open(stream=render_notice_pdf("Title of notice", "<p>The bidder shall hold a valid licence.</p>"), filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
    assert "Title of notice" in text and "The bidder shall hold a valid licence." in text


def test_ted_connector_falls_back_to_the_summary_when_the_pdf_host_refuses():
    deadline = (datetime.now(UTC) + timedelta(days=30)).strftime("%Y-%m-%d+01:00")
    calls = {"pdf": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.ted.europa.eu":
            return httpx.Response(200, json={"notices": [
                {"publication-number": "1-2026", "notice-title": {"eng": ["Germany – Laptops"]}, "buyer-name": {"deu": ["Stadt Bonn"]},
                 "buyer-country": ["DEU"], "deadline-receipt-tender-date-lot": [deadline], "contract-nature": ["supplies"],
                 "procedure-type": "open", "description-lot": {"eng": ["Supply of laptops. " * 20]},
                 "links": {"pdf": {"ENG": "https://ted.europa.eu/en/notice/1-2026/pdf"}}},
                {"publication-number": "2-2026", "notice-title": {"eng": ["France – Cleaning"]}, "buyer-country": ["FRA"],
                 "deadline-receipt-tender-date-lot": [deadline], "links": {"pdf": {"ENG": "https://ted.europa.eu/en/notice/2-2026/pdf"}}}]})
        calls["pdf"] += 1
        raise httpx.ConnectError("refused")

    first, second = TEDConnector().fetch_new(_client(handler), set(), limit=5)
    assert calls["pdf"] == 1                                                     # stops asking after the first refusal
    assert (first.notice.location, first.notice.category, first.notice.buyer_name) == ("Germany", "Goods", "Stadt Bonn")
    assert first.files[0][0].filename.endswith("-summary.pdf") and any("summary" in w for w in first.notice.warnings)
    assert second.files == [] and any("could not be retrieved" in w for w in second.notice.warnings)


def test_ppra_parser_ignores_sector_in_the_address_and_percentage_securities():
    html = ("<body>Firms Supply of Desks Tender No: TS1 Organization Name: Works Dept Office Name: HQ Office Address: Sector E-8, "
            "Islamabad City: islamabad. Contact Person: A Tender Information Tender No / Reference No / Tender Inquiry No T-9 "
            "Procurement Category Goods Procurement Procedure Single Stage-One Envelope Sector Furniture Tender Nature National "
            "Description Desks Important Dates Advertisement Date 01-Dec-2026 Closing Date & Time 30-Dec-2026 at 11:00 AM Opening Time x "
            "Estimated Cost Bid Security 2 Tender Document Cost 0</body>")
    notice = PPRAConnector().parse_notice(html, source_url="https://example.test/1", retrieved_at=datetime.now(UTC))
    assert notice.category == "Goods / Furniture" and notice.procedure == "Single Stage-One Envelope"
    assert notice.location == "Islamabad" and notice.bid_security is None and notice.reference_number == "T-9"


def test_sync_isolates_a_failing_source_and_is_idempotent(db, monkeypatch):
    class Broken:
        key, name = "broken", "Broken source"

        def fetch_new(self, client, known, limit):
            raise httpx.ConnectError("down")
            yield  # pragma: no cover

    class Good:
        key, name = "good", "Good source"

        def fetch_new(self, client, known, limit):
            from app.connectors.base import FetchedNotice, NoticeDocument, TenderNotice
            if "GOOD:1" in known:
                return
            notice = TenderNotice(source_name=self.name, source_ref="GOOD:1", source_url="https://example.test/g", retrieved_at=datetime.now(UTC),
                                  title="Road works", reference_number="G-1", buyer_name="Roads Dept",
                                  deadline=datetime.now(UTC) + timedelta(days=5))
            doc = NoticeDocument(kind="tender_notice", url="https://example.test/g.pdf", filename="g.pdf")
            notice.documents.append(doc)
            yield FetchedNotice(notice, [(doc, pdf_bytes("Bidders must be registered."))])

    monkeypatch.setattr(discovery_service, "enabled_sources", lambda: [Broken(), Good()])
    first = discovery_service.sync(force=True)
    assert first["added"] == 1 and first["sources"]["broken"]["error"] and first["sources"]["good"]["added"] == 1
    tender = db.query(Tender).filter_by(source_ref="GOOD:1").one()
    assert tender.status == "published" and tender_service.is_public_source(tender)
    # A notice-only source is analysed from its notice; a bidding document, when present, takes precedence.
    assert {doc.classification for doc, _ in tender_analysis._tender_pages(db, tender)} == {"tender_notice"}
    assert discovery_service.sync(force=True)["added"] == 0


def test_analytics_respect_tenant_scope(client, world):
    supplier, officer, outsider = (world.headers(u) for u in (world.admin_a, world.officer, world.outsider))
    rows = client.get("/api/analytics/tenders", headers=supplier).json()
    assert [r["id"] for r in rows] == [world.tender.id] and {"source", "type", "sector", "deadline", "requirements"} <= rows[0].keys()
    assert client.get("/api/analytics/tenders", headers=outsider).json() == []          # another authority sees nothing of ours
    market = client.get("/api/analytics/market", headers=supplier).json()
    assert market["totals"]["tenders"] == 1 and len(market["closing_by_day"]) == 42 and len(market["closing_by_week"]) == 8
    assert [s["name"] for s in client.get("/api/analytics/funnel", headers=supplier).json()["stages"]][0] == "Open tenders"
    assert [s["name"] for s in client.get("/api/analytics/funnel", headers=officer).json()["stages"]][0] == "Tenders created"
    assert "tenders_by_status" in client.get("/api/analytics/workspace", headers=officer).json()
    assert "compliance_by_status" in client.get("/api/analytics/workspace", headers=supplier).json()
    assert client.get("/api/analytics/agents", headers=supplier).json()["totals"]["runs"] == 0
    assert client.get("/api/analytics/market").status_code == 401
