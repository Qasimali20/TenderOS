"""Schema-validated model output with a bounded repair loop.

The endpoint is asked for guided JSON, but the result is still treated as untrusted: it must parse and
validate against the Pydantic model before anything downstream sees it.
"""
from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.client import CallMeta, LLMClient, get_llm

T = TypeVar("T", bound=BaseModel)
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


class StructuredOutputError(RuntimeError):
    pass


def parse_model(model_cls: type[T], raw: str) -> T:
    text = _FENCE.sub("", raw.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise StructuredOutputError("model output contains no JSON object")
    try:
        return model_cls.model_validate(json.loads(text[start:end + 1]))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise StructuredOutputError(str(exc)[:400]) from exc


def generate(
    model_cls: type[T],
    *,
    system: str,
    user: str,
    prompt_version: str,
    tier: str = "default",
    max_tokens: int = 2000,
    max_repairs: int = 1,
    llm: LLMClient | None = None,
) -> tuple[T, CallMeta]:
    llm = llm or get_llm()
    schema = model_cls.model_json_schema()
    prompt = user
    repairs = 0
    while True:
        raw, meta = llm.chat(system=system, user=prompt, json_schema=schema, tier=tier,
                             max_tokens=max_tokens, prompt_version=prompt_version)
        try:
            parsed = parse_model(model_cls, raw)
            meta.retries += repairs
            return parsed, meta
        except StructuredOutputError as exc:
            if repairs >= max_repairs:
                raise
            repairs += 1
            prompt = (f"{user}\n\nYour previous answer was rejected by the schema validator: {exc}\n"
                      "Return one JSON object that satisfies the schema exactly.")
