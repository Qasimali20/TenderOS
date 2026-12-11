"""Small in-process sliding-window limiter for expensive endpoints (workflow launches, uploads).
A single-node MVP does not need Redis for this; swap the store if the API is ever scaled out."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, status

from app.config import get_settings
from app.core.auth import Principal, current_principal

_WINDOW = 60.0
_hits: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def expensive(principal: Principal = Depends(current_principal)) -> Principal:
    limit = get_settings().expensive_calls_per_minute
    now = time.monotonic()
    with _lock:
        window = _hits[principal.user_id]
        while window and now - window[0] > _WINDOW:
            window.popleft()
        if len(window) >= limit:
            retry = int(_WINDOW - (now - window[0])) + 1
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many processing requests",
                                headers={"Retry-After": str(retry)})
        window.append(now)
    return principal
