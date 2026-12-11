"""One configurable OpenAI-compatible client for every local model endpoint.

Inference modes (INFERENCE_MODE):
  live     call the endpoint; raise if it is unavailable
  auto     call the endpoint; on failure replay a recorded response if one exists
  fixture  never call a model; replay recorded responses only

Every result carries `mode` ("live" or "fixture") so a replayed answer is never presented as live inference.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.config import FIXTURES_DIR, Settings, get_settings

log = logging.getLogger("tenderos.llm")
CACHE_DIR = FIXTURES_DIR / "llm_cache"


class ModelUnavailable(RuntimeError):
    """The endpoint could not be reached and no recorded fixture exists for this exact input."""


@dataclass(slots=True)
class CallMeta:
    model: str
    mode: str  # live | fixture
    latency_ms: int
    retries: int = 0
    prompt_version: str = ""
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Endpoint:
    base_url: str
    model: str

    @property
    def configured(self) -> bool:
        return bool(self.model) and not Settings.is_placeholder(self.base_url)


class LLMClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        s = self.settings
        self.chat_endpoint = Endpoint(s.llm_base_url, s.llm_model)
        reasoning = Endpoint(s.reasoning_base_url, s.reasoning_model)
        self.reasoning_endpoint = reasoning if reasoning.configured else self.chat_endpoint
        self.vision_endpoint = Endpoint(s.vision_base_url, s.vision_model)
        self.ocr_endpoint = Endpoint(s.ocr_base_url, s.ocr_model)
        self.embedding_endpoint = Endpoint(s.embedding_base_url, s.embedding_model)
        self.reranker_endpoint = Endpoint(s.reranker_base_url, s.reranker_model)
        self._http = httpx.Client(
            timeout=httpx.Timeout(s.llm_timeout_seconds, connect=5.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
            headers={"Authorization": f"Bearer {s.llm_api_key}"},
        )
        # Bound concurrent generations so a burst of workflows cannot swamp a shared GPU node.
        self._slots = threading.BoundedSemaphore(s.llm_concurrency)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ fixtures
    @staticmethod
    def _key(kind: str, model: str, payload: Any) -> str:
        blob = json.dumps([kind, model, payload], sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:40]

    @staticmethod
    def _cache_path(key: str) -> Path:
        return CACHE_DIR / f"{key}.json"

    def _replay(self, key: str) -> Any | None:
        path = self._cache_path(key)
        if not path.exists():
            return None
        return json.loads(path.read_text())["response"]

    def _record(self, key: str, kind: str, model: str, response: Any) -> None:
        if self.settings.app_env == "test":
            return
        path = self._cache_path(key)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"kind": kind, "model": model, "response": response}, ensure_ascii=False))
        tmp.replace(path)

    def _with_fallback(self, kind: str, endpoint: Endpoint, cache_payload: Any, call) -> tuple[Any, str, int]:
        """Run `call` against the endpoint according to the inference mode. Returns (response, mode, retries)."""
        mode = self.settings.inference_mode
        key = self._key(kind, endpoint.model, cache_payload)
        if mode == "fixture" or not endpoint.configured:
            replayed = self._replay(key)
            if replayed is None:
                raise ModelUnavailable(
                    f"{kind}: no recorded fixture for this input and live inference is "
                    f"{'disabled (INFERENCE_MODE=fixture)' if mode == 'fixture' else 'not configured'}"
                )
            return replayed, "fixture", 0
        last: Exception | None = None
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                with self._slots:
                    response = call()
                self._record(key, kind, endpoint.model, response)
                return response, "live", attempt
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last = exc
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                    break  # a 4xx will not get better with a retry
                time.sleep(min(2.0, 0.4 * (attempt + 1)))
        if mode == "auto":
            replayed = self._replay(key)
            if replayed is not None:
                log.warning("%s endpoint unavailable (%s); replaying recorded fixture", kind, last)
                return replayed, "fixture", self.settings.llm_max_retries
        raise ModelUnavailable(f"{kind} endpoint {endpoint.base_url} unavailable: {last}") from last

    # ------------------------------------------------------------------ chat
    def chat(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict | None = None,
        tier: str = "default",
        max_tokens: int = 2000,
        temperature: float = 0.0,
        prompt_version: str = "",
    ) -> tuple[str, CallMeta]:
        endpoint = self.reasoning_endpoint if tier == "reasoning" else self.chat_endpoint
        body: dict[str, Any] = {
            "model": endpoint.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "seed": 7,
        }
        if json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": json_schema, "strict": True},
            }
        if endpoint is not self.chat_endpoint:
            # The reasoning model supports a thinking phase; structured extraction does not need it.
            body["chat_template_kwargs"] = {"enable_thinking": False}

        def call() -> dict:
            resp = self._http.post(f"{endpoint.base_url.rstrip('/')}/chat/completions", json=body)
            resp.raise_for_status()
            data = resp.json()
            return {"content": data["choices"][0]["message"].get("content") or "", "usage": data.get("usage") or {}}

        started = time.perf_counter()
        cache_payload = [prompt_version, system, user, json_schema, max_tokens]
        response, mode, retries = self._with_fallback("chat", endpoint, cache_payload, call)
        meta = CallMeta(endpoint.model, mode, int((time.perf_counter() - started) * 1000), retries,
                        prompt_version, response.get("usage", {}))
        return response["content"], meta

    # ------------------------------------------------------------------ OCR
    def ocr_page(self, png: bytes) -> tuple[str, CallMeta]:
        endpoint = self.ocr_endpoint
        image = "data:image/png;base64," + base64.b64encode(png).decode()
        body = {
            "model": endpoint.model,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": image}},
                {"type": "text", "text": "OCR:"},
            ]}],
            "max_tokens": 4096,
            "temperature": 0.0,
        }

        def call() -> dict:
            resp = self._http.post(f"{endpoint.base_url.rstrip('/')}/chat/completions", json=body, timeout=180)
            resp.raise_for_status()
            return {"content": resp.json()["choices"][0]["message"].get("content") or ""}

        started = time.perf_counter()
        response, mode, retries = self._with_fallback("ocr", endpoint, hashlib.sha256(png).hexdigest(), call)
        return response["content"], CallMeta(endpoint.model, mode, int((time.perf_counter() - started) * 1000), retries)

    # ------------------------------------------------------------------ embeddings / rerank
    def embed(self, texts: list[str]) -> tuple[list[list[float]], CallMeta]:
        """Embeddings truncated to EMBEDDING_DIMENSIONS and re-normalised (the model is Matryoshka-trained;
        vLLM rejects the `dimensions` parameter, so truncation happens client-side)."""
        endpoint = self.embedding_endpoint
        dim = self.settings.embedding_dimensions
        if not endpoint.configured or self.settings.inference_mode == "fixture":
            raise ModelUnavailable("embedding endpoint not available in this mode")
        started = time.perf_counter()
        vectors: list[list[float]] = []
        try:
            for i in range(0, len(texts), 32):
                resp = self._http.post(f"{endpoint.base_url.rstrip('/')}/embeddings",
                                       json={"model": endpoint.model, "input": texts[i:i + 32]})
                resp.raise_for_status()
                for item in sorted(resp.json()["data"], key=lambda d: d["index"]):
                    vec = item["embedding"][:dim]
                    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
                    vectors.append([v / norm for v in vec])
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise ModelUnavailable(f"embedding endpoint unavailable: {exc}") from exc
        return vectors, CallMeta(endpoint.model, "live", int((time.perf_counter() - started) * 1000))

    def rerank(self, query: str, documents: list[str]) -> list[float] | None:
        """Relevance scores aligned with `documents`, or None when no reranker is configured/reachable."""
        endpoint = self.reranker_endpoint
        if not endpoint.configured or self.settings.inference_mode == "fixture" or not documents:
            return None
        try:
            resp = self._http.post(f"{endpoint.base_url.rstrip('/')}/rerank",
                                   json={"model": endpoint.model, "query": query, "documents": documents}, timeout=30)
            resp.raise_for_status()
            scores = [0.0] * len(documents)
            for item in resp.json()["results"]:
                scores[item["index"]] = float(item["relevance_score"])
            return scores
        except (httpx.TransportError, httpx.HTTPStatusError, KeyError) as exc:
            log.warning("reranker unavailable, continuing without it: %s", exc)
            return None

    # ------------------------------------------------------------------ health
    def health(self) -> dict[str, dict[str, Any]]:
        report: dict[str, dict[str, Any]] = {}
        endpoints = {
            "llm": self.chat_endpoint, "reasoning": self.reasoning_endpoint, "vision": self.vision_endpoint,
            "ocr": self.ocr_endpoint, "embedding": self.embedding_endpoint, "reranker": self.reranker_endpoint,
        }
        for name, ep in endpoints.items():
            if not ep.configured:
                report[name] = {"status": "not_configured", "model": ep.model or None}
                continue
            try:
                resp = self._http.get(f"{ep.base_url.rstrip('/')}/models", timeout=2.5)
                resp.raise_for_status()
                report[name] = {"status": "ok", "model": ep.model}
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                report[name] = {"status": "unreachable", "model": ep.model, "detail": type(exc).__name__}
        return report


_client: LLMClient | None = None
_client_lock = threading.Lock()


def get_llm() -> LLMClient:
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = LLMClient()
    return _client
