"""Wellknown (wellknown.network): a live index of AI agents, MCP servers and tools that separates what a
publisher declares from what the index itself observed.

TENDEROS uses it in two ways:
  * to find other live tender-data tools for places its own connectors do not cover, and
  * to show the independent, observed status of TENDEROS's own MCP server.

Everything returned from the index is third-party data. It is shown to people and passed to agents as data
with its provenance; nothing here is ever followed as an instruction or connected without a person deciding.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

import httpx

from app.config import get_settings

log = logging.getLogger("tenderos.wellknown")
_TTL = 600.0
_cache: dict[str, tuple[float, Any]] = {}
_lock = threading.Lock()


class WellknownUnavailable(RuntimeError):
    pass


def _request(method: str, path: str, *, params: dict | None = None, body: dict | None = None) -> Any:
    settings = get_settings()
    if not settings.wellknown_base_url:
        raise WellknownUnavailable("The Wellknown index is not configured")
    key = f"{method} {path} {sorted((params or {}).items())} {sorted((body or {}).items(), key=str)}"
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _TTL:
            return hit[1]
    headers = {"Accept": "application/json", "User-Agent": "TENDEROS/0.1 (+https://github.com/Qasimali20/TenderOS)"}
    if settings.wellknown_api_key:
        headers["Authorization"] = f"Bearer {settings.wellknown_api_key}"
    try:
        response = httpx.request(method, f"{settings.wellknown_base_url.rstrip('/')}/api/v1{path}", params=params,
                                 json=body, headers=headers, timeout=httpx.Timeout(10, connect=4))
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise WellknownUnavailable(f"The Wellknown index could not be reached ({type(exc).__name__})") from exc
    with _lock:
        _cache[key] = (now, data)
        if len(_cache) > 200:  # bounded: drop the oldest entries
            for old in sorted(_cache, key=lambda k: _cache[k][0])[:50]:
                _cache.pop(old, None)
    return data


def _text(value: Any, limit: int) -> str:
    """Third-party text, trimmed and stripped of control characters before it is shown or passed on."""
    return "".join(ch for ch in str(value or "") if ch.isprintable())[:limit]


def _hit(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "handle": _text(row.get("handle"), 120), "name": _text(row.get("name"), 120), "kind": _text(row.get("kind"), 20),
        "declared": {"summary": _text(row.get("summary"), 300), "publisher": _text(row.get("publisherName"), 120),
                     "protocols": [_text(p, 20) for p in (row.get("protocols") or [])][:6]},
        "observed": {"status": _text(row.get("status"), 30), "status_reason": _text(row.get("statusReason"), 160),
                     "last_ok_at": row.get("lastObservedOkAt")},
        "publisher_verified": bool(row.get("claimVerified")),
        "endpoint": _text(row.get("primaryEndpointUrl"), 300),
        "record_url": f"{get_settings().wellknown_base_url.rstrip('/')}/agents/{_text(row.get('handle'), 120)}",
    }


def tender_sources(query: str, *, live_only: bool = True, limit: int = 8) -> dict[str, Any]:
    """Other tools in the index that serve public procurement data, with declared and observed facts kept apart."""
    need = f"public procurement tenders {query}".strip()
    data = _request("POST", "/resolve", body={"need": need, "requireLive": live_only, "protocols": ["mcp"],
                                              "limit": min(max(limit, 1), 20)})
    own = get_settings().wellknown_handle
    candidates = [_hit(c) for c in data.get("candidates", []) if c.get("handle") != own]
    recommendation = data.get("recommendation") or {}
    return {
        "need": need, "sources": candidates,
        "index_recommendation": ({"handle": _text(recommendation.get("agent"), 120),
                                  "basis": _text(recommendation.get("basis"), 300),
                                  "confidence": _text(recommendation.get("confidence"), 20)}
                                 if recommendation and recommendation.get("agent") != own else None),
        "provenance": "Wellknown index (wellknown.network). 'declared' is what each publisher says; 'observed' is what "
                      "the index measured. TENDEROS has not verified these tools; a person decides whether to use one.",
    }


def own_record() -> dict[str, Any] | None:
    """What the index independently observed about TENDEROS's own MCP server."""
    handle = get_settings().wellknown_handle
    if not handle:
        return None
    status = _request("GET", f"/agents/{handle}/status")
    tools = _request("GET", f"/agents/{handle}/tools")
    current = tools.get("current") or {}
    reliability = status.get("reliability") or {}
    return {
        "handle": handle, "record_url": f"{get_settings().wellknown_base_url.rstrip('/')}/agents/{handle}",
        "observed": {"status": status.get("status"), "status_reason": _text(status.get("statusReason"), 160),
                     "last_ok_at": status.get("lastOkAt"), "last_probed_at": status.get("lastProbedAt"),
                     "probes_30d": reliability.get("probes"), "success_rate_30d": reliability.get("successRate"),
                     "median_ms": reliability.get("p50Ms")},
        "tool_surface": {"tool_count": current.get("toolCount"), "hash": current.get("hash"),
                         "first_seen_at": current.get("firstSeenAt"), "protocol": current.get("protocolVersion")},
    }
