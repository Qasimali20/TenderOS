"""Supplier evidence library access and hybrid retrieval (keyword + dense, fused, optionally reranked).

A retrieval hit is only ever a *candidate*: it never proves compliance by itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DocumentChunk, DocumentPage, SupplierEvidence
from app.llm.client import ModelUnavailable, get_llm

_TOKEN = re.compile(r"[a-z0-9]+")
MAX_EVIDENCE_CHARS = 6000


@dataclass(slots=True)
class Hit:
    document_id: str
    page_number: int
    text: str
    score: float
    sources: list[str]


def list_evidence(db: Session, organization_id: str) -> list[SupplierEvidence]:
    return list(db.scalars(select(SupplierEvidence).where(
        SupplierEvidence.organization_id == organization_id).order_by(SupplierEvidence.evidence_type,
                                                                     SupplierEvidence.title)))


def evidence_page(evidence: SupplierEvidence) -> int:
    return int(evidence.attributes.get("page_start") or 1)


def evidence_text(db: Session, evidence: SupplierEvidence) -> str:
    """Text of the evidence. A multi-item document (one page per item) is narrowed to the item's own page."""
    stmt = select(DocumentPage).where(DocumentPage.document_id == evidence.document_id).order_by(
        DocumentPage.page_number)
    if evidence.attributes.get("page_start"):
        stmt = stmt.where(DocumentPage.page_number == evidence_page(evidence))
    text = "\n".join(p.text for p in db.scalars(stmt))
    return text[:MAX_EVIDENCE_CHARS]


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def hybrid_search(db: Session, organization_id: str, query: str, *, k: int = 5) -> tuple[list[Hit], list[str]]:
    """Top-k chunks of ONE organisation's documents. Returns (hits, notes about degraded stages)."""
    notes: list[str] = []
    chunks = list(db.scalars(select(DocumentChunk).where(DocumentChunk.organization_id == organization_id)))
    if not chunks:
        return [], notes
    ranks: dict[str, dict[str, int]] = {}
    bm25 = BM25Okapi([_tokens(c.text) for c in chunks])
    scores = bm25.get_scores(_tokens(query))
    for rank, index in enumerate(sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)[:20]):
        if scores[index] > 0:
            ranks.setdefault(chunks[index].id, {})["keyword"] = rank
    try:
        vector = get_llm().embed([query])[0][0]
        dense = db.scalars(select(DocumentChunk.id).where(
            DocumentChunk.organization_id == organization_id, DocumentChunk.embedding.is_not(None)
        ).order_by(DocumentChunk.embedding.cosine_distance(vector)).limit(20))
        for rank, chunk_id in enumerate(dense):
            ranks.setdefault(chunk_id, {})["dense"] = rank
    except ModelUnavailable:
        notes.append("dense retrieval unavailable; keyword retrieval only")
    by_id = {c.id: c for c in chunks}
    fused = sorted(ranks.items(), key=lambda kv: sum(1 / (60 + r) for r in kv[1].values()), reverse=True)[:max(k, 10)]
    hits = [Hit(by_id[cid].document_id, by_id[cid].page_number, by_id[cid].text,
                round(sum(1 / (60 + r) for r in sources.values()), 5), sorted(sources)) for cid, sources in fused]
    reranked = get_llm().rerank(query, [h.text for h in hits])
    if reranked is None:
        notes.append("reranker not configured; using fused keyword+dense order")
    else:
        for hit, score in zip(hits, reranked, strict=True):
            hit.score = round(score, 5)
            hit.sources.append("rerank")
        hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:k], notes
