"""Pakistan PPRA e-Publish & Monitoring System (EPMS) public tender notices.

Only publicly listed notice pages and their attached public documents are read. This module parses a
notice page; fetching is done by app.services.discovery_service, one request at a time.
"""
from __future__ import annotations

import base64
import html as html_lib
import re
from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import parse_qs, urljoin, urlparse

from app.connectors.base import NoticeDocument, TenderNotice
from app.services.text_utils import parse_dates

BASE_URL = "https://epms.ppra.gov.pk"
DETAIL_URL = BASE_URL + "/public/tenders/tender-details/{ref}"
LISTING_URL = BASE_URL + "/public/tenders/active-tenders"
_TAGS = re.compile(r"<script.*?</script>|<style.*?</style>|<!--.*?-->|<[^>]+>", re.S)
_PDF_LINK = re.compile(r'href="(/pdf\?file=[^"]+)"[^>]*>(.*?)</a>', re.S)


def _between(text: str, start: str, *ends: str) -> str:
    i = text.find(start)
    if i == -1:
        return ""
    i += len(start)
    stops = [j for j in (text.find(e, i) for e in ends) if j != -1]
    return text[i:min(stops) if stops else i + 200].strip(" :")


def _money(value: str) -> float | None:
    m = re.search(r"[\d,]+(?:\.\d+)?", value)
    try:
        return float(m.group().replace(",", "")) if m else None
    except ValueError:
        return None


class PPRAConnector:
    name = "PPRA EPMS (Pakistan)"

    def parse_notice(self, html: str, *, source_url: str, retrieved_at: datetime) -> TenderNotice:
        body = html[html.find("<body"):]
        text = re.sub(r"\s+", " ", html_lib.unescape(_TAGS.sub(" ", body)))
        start = text.find("Tender No:")
        title = text[:start].rsplit("Firms", 1)[-1].strip() if start != -1 else ""
        text = text[start:]
        warnings: list[str] = []

        ref_match = re.match(r"Tender No:\s*(\S+)", text)
        ref = ref_match.group(1) if ref_match else ""
        organization = _between(text, "Organization Name:", "Office Name:")
        office = _between(text, "Office Name:", "Office Address:")
        advertised = parse_dates(_between(text, "Advertisement Date", "Closing Date"))
        closing = parse_dates(_between(text, "Closing Date & Time", "Opening Time").replace(" at ", " "))
        if not closing:
            warnings.append("Closing date could not be parsed from the notice.")
        estimated = _between(text, "Estimated Cost", "Bid Security")
        # Classification fields follow the "Procurement Category" label; an office address earlier on the page
        # can contain the word "Sector", so they are read from that label onwards.
        info = text[max(text.find("Procurement Category"), 0):]
        security = _between(text, "Bid Security", "Tender Document Cost", "Bid Validity")
        notice = TenderNotice(
            source_name=self.name, source_ref=ref, source_url=source_url, retrieved_at=retrieved_at,
            title=title or _between(text, "Description", "Important Dates")[:200],
            reference_number=_between(text, "Tender Inquiry No", "Procurement Category") or ref,
            buyer_name=f"{office}, {organization}" if office and office not in organization else organization,
            category=" / ".join(x for x in (_between(info, "Procurement Category", "Procurement Procedure"),
                                             _between(info, "Sector", "Tender Nature"))
                                if x and len(x) <= 60)[:120],
            location=_between(text, "City:", "Contact Person:", "Tender Information").strip(" .,").title()[:120],
            procedure=_between(info, "Procurement Procedure", "Sector")[:120],
            description=_between(text, "Description", "Important Dates")[:1500],
            published_date=advertised[0] if advertised else None,
            deadline=closing[0] if closing else None,
            estimated_value=_money(estimated) if re.search(r"\d", estimated) else None,
            # A security given as a percentage of the bid (or as zero) is not an amount in rupees; the figure
            # is then left to the analysis of the bidding document.
            bid_security=amount if (amount := _money(security)) and amount >= 100 and "%" not in security[:40] else None,
            warnings=warnings,
        )
        if notice.estimated_value is None:
            notice.warnings.append("Estimated value is not published in the notice.")
        for href, label in _PDF_LINK.findall(body):
            label_text = _TAGS.sub(" ", label).strip().lower()
            kind = "tender_document" if "tender document" in label_text else "tender_notice"
            token = parse_qs(urlparse(href).query).get("file", [""])[0]
            try:
                filename = PurePosixPath(base64.b64decode(token).decode()).name
            except (ValueError, UnicodeDecodeError):
                filename = f"{ref}-{kind}.pdf"
            notice.documents.append(NoticeDocument(kind=kind, url=urljoin(BASE_URL, href), filename=filename))
        if not any(d.kind == "tender_document" for d in notice.documents):
            notice.warnings.append("No bidding document is attached to this notice.")
        if "Corrigendum" in text:
            notice.warnings.append("The portal shows a corrigendum for this tender; the cached document is the "
                                   "version available at retrieval time.")
        return notice
