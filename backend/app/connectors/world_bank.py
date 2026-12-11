"""World Bank procurement notices, read from the Bank's public notices API.

Invitations and requests for bids under Bank-financed projects are published as structured records with the
full notice text. The text is the bidding notice issued by the implementing agency; the bidding documents
themselves are obtained from that agency, as the notice explains.
"""
from __future__ import annotations

import html
import io
import logging
import re
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pymupdf

from app.connectors.base import FetchedNotice, NoticeDocument, TenderNotice

log = logging.getLogger("tenderos.discovery")
API_URL = "https://search.worldbank.org/api/v2/procnotices"
NOTICE_URL = "https://projects.worldbank.org/en/projects-operations/procurement-detail/{id}"
# Named as the PPRA portal names them, so one procurement type is one group whatever the source.
_GROUPS = {"GO": "Goods", "CW": "Works", "CS": "Consultancy Services", "NC": "Non-consultancy Services"}
_TAGS = re.compile(r"<[^>]+>")


def _date(value: str | None, time: str | None = None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if time and re.fullmatch(r"\d{1,2}:\d{2}", time.strip()):
            hour, minute = map(int, time.strip().split(":"))
            parsed = parsed.replace(hour=hour % 24, minute=minute)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return None


def render_notice_pdf(title: str, body_html: str) -> bytes:
    """Lay the notice text out as PDF pages so it can be cited by page like any other document. The wording
    is the source's; only the layout is ours."""
    story = pymupdf.Story(html=f"<h2>{html.escape(title)}</h2>{body_html}",
                          user_css="body{font-family:sans-serif;font-size:10pt;line-height:1.35} h2{font-size:13pt}")
    stream = io.BytesIO()
    buffer = pymupdf.DocumentWriter(stream)
    page_box = pymupdf.paper_rect("a4")
    content = page_box + (50, 50, -50, -50)
    more = True
    while more:
        device = buffer.begin_page(page_box)
        more, _ = story.place(content)
        story.draw(device)
        buffer.end_page()
    buffer.close()
    return stream.getvalue()


class WorldBankConnector:
    key = "worldbank"
    name = "World Bank procurement notices"

    def __init__(self, countries: list[str] | None = None) -> None:
        self.countries = countries or []

    def fetch_new(self, client: httpx.Client, known: set[str], limit: int) -> Iterator[FetchedNotice]:
        params = {"format": "json", "rows": 60, "srt": "submission_date", "order": "desc",
                  "notice_type_exact": "Invitation for Bids^Request for Bids", "notice_lang_name_exact": "English"}
        if self.countries:
            params["project_ctry_name_exact"] = "^".join(self.countries)
        response = client.get(API_URL, params=params)
        response.raise_for_status()
        now, produced = datetime.now(UTC), 0
        for row in response.json().get("procnotices", []):
            ref = f"WB:{row.get('id')}"
            deadline = _date(row.get("submission_deadline_date"), row.get("submission_deadline_time"))
            if produced >= limit or not row.get("id") or ref in known or not deadline or deadline <= now:
                continue
            title = (row.get("bid_description") or row.get("project_name") or "").strip()
            body = row.get("notice_text") or ""
            notice = TenderNotice(
                source_name=self.name, source_ref=ref, source_url=NOTICE_URL.format(id=row["id"]), retrieved_at=now,
                title=title[:400], reference_number=(row.get("bid_reference_no") or row["id"])[:120],
                buyer_name=(row.get("contact_organization") or row.get("project_name") or "")[:300],
                category=_GROUPS.get(row.get("procurement_group", ""), ""),
                location=(row.get("project_ctry_name") or "")[:120],
                procedure=(row.get("procurement_method_name") or "")[:120],
                description=(f"Project: {row.get('project_name', '')}. " if row.get("project_name") else "")
                + re.sub(r"\s+", " ", html.unescape(_TAGS.sub(" ", body)))[:1400],
                published_date=_date(row.get("submission_date")), deadline=deadline,
                warnings=["Estimated value is not published in the notice.",
                          "This is the bidding notice. The full bidding documents are issued by the implementing agency."],
            )
            files: list[tuple[NoticeDocument, bytes]] = []
            if len(body) > 200:
                try:
                    document = NoticeDocument(kind="tender_notice", url=notice.source_url, filename=f"notice-{row['id']}.pdf")
                    files.append((document, render_notice_pdf(title, body)))
                    notice.documents.append(document)
                except Exception as exc:  # malformed markup in one notice must not stop the run
                    log.warning("World Bank notice %s could not be laid out: %s", row["id"], exc)
                    notice.warnings.append("The notice text could not be laid out for page citation.")
            produced += 1
            yield FetchedNotice(notice, files)
