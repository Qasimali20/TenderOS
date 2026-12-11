"""Tenders Electronic Daily (TED), the EU's public procurement journal, read from its public search API.

Contract notices are published as structured records with an official PDF rendering in each EU language;
the English PDF is stored as the notice document.
"""
from __future__ import annotations

import html
import logging
import time
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx

from app.connectors.base import FetchedNotice, NoticeDocument, TenderNotice
from app.connectors.world_bank import render_notice_pdf

log = logging.getLogger("tenderos.discovery")
API_URL = "https://api.ted.europa.eu/v3/notices/search"
NOTICE_URL = "https://ted.europa.eu/en/notice/-/detail/{number}"
FIELDS = ["publication-number", "notice-title", "buyer-name", "buyer-country", "deadline-receipt-tender-date-lot",
          "classification-cpv", "contract-nature", "procedure-type", "publication-date", "description-lot",
          "estimated-value-lot", "links"]
_NATURE = {"services": "Services", "supplies": "Goods", "works": "Works"}
COUNTRIES = {
    "AUT": "Austria", "BEL": "Belgium", "BGR": "Bulgaria", "HRV": "Croatia", "CYP": "Cyprus", "CZE": "Czechia",
    "DNK": "Denmark", "EST": "Estonia", "FIN": "Finland", "FRA": "France", "DEU": "Germany", "GRC": "Greece",
    "HUN": "Hungary", "IRL": "Ireland", "ITA": "Italy", "LVA": "Latvia", "LTU": "Lithuania", "LUX": "Luxembourg",
    "MLT": "Malta", "NLD": "Netherlands", "POL": "Poland", "PRT": "Portugal", "ROU": "Romania", "SVK": "Slovakia",
    "SVN": "Slovenia", "ESP": "Spain", "SWE": "Sweden", "NOR": "Norway", "ISL": "Iceland", "CHE": "Switzerland",
    "GBR": "United Kingdom", "LIE": "Liechtenstein",
}


def _text(value) -> str:
    """TED text fields are language maps ({"eng": ["..."]}); prefer English, else the first language given."""
    if isinstance(value, dict):
        value = value.get("eng") or next(iter(value.values()), "")
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "").strip()


def _date(value) -> datetime | None:
    if isinstance(value, list):
        value = min(value) if value else None
    if not value:
        return None
    try:
        day, _, offset = str(value).partition("+")
        parsed = datetime.fromisoformat(day[:10] + "T23:59:00" + ("+" + offset if offset else "+00:00"))
        return parsed.astimezone(UTC)
    except ValueError:
        return None


class TEDConnector:
    key = "ted"
    name = "TED (EU public procurement)"

    def __init__(self, countries: list[str] | None = None) -> None:
        self.countries = [c.upper() for c in countries or []]

    def fetch_new(self, client: httpx.Client, known: set[str], limit: int) -> Iterator[FetchedNotice]:
        today = datetime.now(UTC).strftime("%Y%m%d")
        query = f"notice-type = cn-standard AND deadline-receipt-tender-date-lot > {today}"
        if self.countries:
            query += " AND buyer-country IN (" + " ".join(self.countries) + ")"
        response = client.post(API_URL, json={"query": query + " SORT BY publication-date DESC", "fields": FIELDS,
                                              "limit": 40, "page": 1})
        response.raise_for_status()
        now, produced, pdf_reachable = datetime.now(UTC), 0, True
        for row in response.json().get("notices", []):
            number = row.get("publication-number")
            ref = f"TED:{number}"
            deadline = _date(row.get("deadline-receipt-tender-date-lot"))
            pdf_url = ((row.get("links") or {}).get("pdf") or {}).get("ENG")
            title = _text(row.get("notice-title"))
            if produced >= limit or not number or ref in known or not deadline or deadline <= now or not title:
                continue
            country = COUNTRIES.get(_text(row.get("buyer-country")), _text(row.get("buyer-country")))
            value = row.get("estimated-value-lot")
            value = value[0] if isinstance(value, list) and value else value
            notice = TenderNotice(
                source_name=self.name, source_ref=ref, source_url=NOTICE_URL.format(number=number), retrieved_at=now,
                title=title[:400], reference_number=number[:120], buyer_name=_text(row.get("buyer-name"))[:300],
                category=_NATURE.get(_text(row.get("contract-nature")), _text(row.get("contract-nature")).title())[:120],
                location=country[:120], procedure=_text(row.get("procedure-type")).replace("-", " ").title()[:120],
                description=_text(row.get("description-lot"))[:1500], published_date=_date(row.get("publication-date")),
                deadline=deadline, estimated_value=None,
                warnings=[] if value else ["Estimated value is not published in the notice."],
            )
            if isinstance(value, (int, float, str)) and str(value).replace(".", "", 1).isdigit():
                notice.warnings.append(f"Estimated value {float(value):,.0f} is stated in the notice's own currency, not PKR.")
            files: list[tuple[NoticeDocument, bytes]] = []
            if pdf_url and pdf_reachable:
                try:
                    pdf = client.get(pdf_url, timeout=30)
                    pdf.raise_for_status()
                    time.sleep(1.0)
                    if pdf.content.startswith(b"%PDF-"):
                        document = NoticeDocument(kind="tender_notice", url=pdf_url, filename=f"ted-{number}.pdf")
                        files.append((document, pdf.content))
                except httpx.HTTPError as exc:
                    # The journal's document host refuses some networks; stop asking for the rest of this run.
                    log.warning("TED notice %s: PDF not retrieved (%s)", number, type(exc).__name__)
                    pdf_reachable = False
            if not files and len(notice.description) >= 200:
                # Fall back to the notice's own published description, laid out for page citation.
                body = f"<p><b>Buyer:</b> {html.escape(notice.buyer_name)} ({html.escape(country)})</p><p>{html.escape(notice.description)}</p>"
                document = NoticeDocument(kind="tender_notice", url=notice.source_url, filename=f"ted-{number}-summary.pdf")
                files.append((document, render_notice_pdf(title, body)))
                notice.warnings.append("Only the notice summary could be read from TED. Open the source notice for the full text.")
            elif not files:
                notice.warnings.append("The notice document could not be retrieved from TED. Open the source notice to read it.")
            notice.documents.extend(doc for doc, _ in files)
            produced += 1
            yield FetchedNotice(notice, files)
