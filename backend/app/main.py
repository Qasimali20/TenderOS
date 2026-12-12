from __future__ import annotations

import hmac
import logging
import re
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app.agents import runtime
from app.api import (
    amendments,
    analytics,
    audit,
    auth,
    demo,
    discovery,
    documents,
    evaluations,
    mcp,
    suppliers,
    system,
    tenders,
    workflows,
)
from app.config import REPO_DIR, get_settings
from app.llm.client import ModelUnavailable
from app.services import discovery_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # request lines would put endpoint addresses in the logs
log = logging.getLogger("tenderos")


class _RedactTokens(logging.Filter):
    """Images and event streams carry the session token in the query string; never write it to a log."""

    _token = re.compile(r"(access_token=)[^&\s\"]+")

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.args = tuple(self._token.sub(r"\1[redacted]", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactTokens())
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if settings.secret_key == "change-me" and settings.app_env == "production":
        raise RuntimeError("SECRET_KEY must be set in production")
    runtime.checkpointer()  # create the LangGraph checkpoint tables before the first workflow
    if settings.app_env != "test":
        runtime.recover_interrupted()  # continue runs that a previous process left unfinished
    log.info("TENDEROS started (env=%s, inference_mode=%s)", settings.app_env, settings.inference_mode)
    stop = threading.Event()
    if settings.ppra_sync_interval_minutes > 0 and settings.app_env != "test":
        threading.Thread(target=discovery_service.run_scheduler, args=(stop,), daemon=True,
                         name="public-notice-sync").start()
    yield
    stop.set()


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request.state.request_id = request_id = uuid.uuid4().hex[:12]
        try:
            response = await call_next(request)
        except Exception:
            # Never leak a stack trace to a client: log it under a reference the user can quote to support.
            log.exception("unhandled error %s on %s %s", request_id, request.method, request.url.path)
            response = JSONResponse(status_code=500, content={
                "detail": f"Something went wrong on our side. Nothing was changed. Reference: {request_id}"})
        response.headers.setdefault("X-Request-ID", request_id)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response


class ProxyOnly(BaseHTTPMiddleware):
    """For the instance that sits behind the public reverse proxy: refuse anything that did not come through
    it. The tunnel address is then useless on its own, so it does not matter if it is ever discovered."""

    async def dispatch(self, request: Request, call_next):
        supplied = request.headers.get("x-proxy-secret", "")
        if not hmac.compare_digest(supplied.encode(), settings.proxy_shared_secret.encode()):
            return JSONResponse(status_code=403, content={"detail": "Forbidden"})
        # Only the proxy can set this header, and only requests that proved the secret get here, so it is
        # the visitor's real address. Without it every visitor would share one sign-in throttle.
        visitor = request.headers.get("x-client-ip", "").strip()
        if visitor and len(visitor) <= 45:
            request.scope["client"] = (visitor, 0)
        return await call_next(request)


docs = settings.app_env != "production"
app = FastAPI(title="TENDEROS API", version="0.1.0", lifespan=lifespan,
              docs_url="/api/docs" if docs else None, redoc_url=None,
              openapi_url="/api/openapi.json" if docs else None)
app.add_middleware(SecurityHeaders)
if settings.proxy_shared_secret:
    app.add_middleware(ProxyOnly)  # added last, so it runs first
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
                   expose_headers=["Content-Disposition"])


@app.exception_handler(ModelUnavailable)
async def model_unavailable(_: Request, exc: ModelUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": f"Model inference unavailable: {exc}"})


for module in (system, auth, analytics, tenders, documents, discovery, suppliers, evaluations, amendments, workflows, audit,
               mcp, demo):
    app.include_router(module.router, prefix="/api")

# Built frontend (production / Docker). In development Vite serves the UI and proxies /api here.
_dist = settings.frontend_dist or (REPO_DIR / "frontend" / "dist")
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        candidate = (_dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(_dist.resolve()):
            return FileResponse(candidate)
        return FileResponse(_dist / "index.html")
