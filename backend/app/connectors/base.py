from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import httpx


@dataclass(slots=True)
class NoticeDocument:
    kind: str            # tender_document | tender_notice
    url: str
    filename: str


@dataclass(slots=True)
class TenderNotice:
    """Normalized tender notice, independent of the portal it came from."""

    source_name: str
    source_ref: str
    source_url: str
    retrieved_at: datetime
    title: str
    reference_number: str
    buyer_name: str
    category: str = ""
    location: str = ""
    procedure: str = ""
    description: str = ""
    published_date: datetime | None = None
    deadline: datetime | None = None
    estimated_value: float | None = None
    bid_security: float | None = None
    documents: list[NoticeDocument] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class FetchedNotice:
    """A notice together with the bytes of its documents, ready to be stored."""

    notice: TenderNotice
    files: list[tuple[NoticeDocument, bytes]] = field(default_factory=list)


class Connector(Protocol):
    name: str

    def parse_notice(self, html: str, *, source_url: str, retrieved_at: datetime) -> TenderNotice: ...


class SourceConnector(Protocol):
    """A public procurement source that can be polled for notices that are not stored yet."""

    key: str             # short identifier used in configuration and as the source_ref prefix
    name: str            # shown to users as the source of a notice

    def fetch_new(self, client: httpx.Client, known: set[str], limit: int) -> Iterator[FetchedNotice]:
        """Yield up to `limit` open notices whose source_ref is not in `known`, newest first."""
        ...
