"""ONE school ERP; single-origin app with local SQLite and persistent PostgreSQL on Vercel."""
from __future__ import annotations
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .core.store import init_store, Conflict, NotFound, StoreUnavailable, is_vercel
from .core.auth import bootstrap_admin, check_action
from .core.plans import quota_store
from .routers import identity, academics, exams, operations, communications, chat, billing

LOG = logging.getLogger("one")
WEB = Path(__file__).resolve().parents[2] / "web"
MAX_BODY = 2 * 1024 * 1024

def create_app(store=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application):
        yield

    app = FastAPI(
        title="ONE School Operations", version="1.3.1",
        description="Role-scoped school operations for approved institutions.",
        docs_url="/docs" if os.getenv("ONE_DEV_DOCS") == "1" else None,
        redoc_url=None, openapi_url="/openapi.json" if os.getenv("ONE_DEV_DOCS") == "1" else None,
        lifespan=lifespan,
    )
    # Importing this module (including Vercel's build-time ASGI inspection)
    # must never contact a database. Initialize exactly once per runtime
    # after the first data request or readiness probe. The public landing
    # page and liveness remain available without storage.
    app.state.store = store
    app.state.store_initialized = False
    app.state.store_retry_after = 0.0
    initialization_lock = threading.Lock()

    def initialize_runtime():
        if app.state.store_initialized:
            return
        with initialization_lock:
            if app.state.store_initialized:
                return
            if time.monotonic() < app.state.store_retry_after:
                raise StoreUnavailable("storage temporarily unavailable")
            candidate = store
            try:
                if candidate is None:
                    candidate = init_store()
                candidate = quota_store(candidate)
                bootstrap_admin(candidate)
                app.state.store = candidate
                app.state.store_initialized = True
            except Exception as exc:
                # Do not expose credentials, database URLs or provider errors.
                LOG.warning("School data store initialization failed (%s)", type(exc).__name__)
                if candidate is not None and store is None:
                    try:
                        candidate.close()
                    except Exception:
                        pass
                app.state.store_retry_after = time.monotonic() + 5
                raise StoreUnavailable("storage temporarily unavailable") from None

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, exc):
        # Never echo rejected request bodies, passwords or personal records.
        details = [{"loc": list(e.get("loc", ())), "msg": "Invalid value", "type": e.get("type", "validation_error")} for e in exc.errors()]
        return JSONResponse({"detail": details}, status_code=422)

    @app.exception_handler(NotFound)
    async def not_found(_request, _exc):
        return JSONResponse({"detail": "Record not found"}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(_request, _exc):
        return JSONResponse({"detail": "Record changed or already exists. Refresh and retry."}, status_code=409)

    @app.exception_handler(StoreUnavailable)
    async def unavailable(_request, _exc):
        LOG.warning("School data store unavailable")
        return JSONResponse({"detail": "Service temporarily unavailable"}, status_code=503)

    def secure_headers(response, request):
        path = request.url.path
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        if is_vercel() or request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if path.startswith("/api/") or path.startswith("/health/") or path == "/" or path.endswith(".html"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def security(request: Request, call_next):
        path = request.url.path
        def fail(message, status):
            return secure_headers(JSONResponse({"detail": message}, status), request)
        if path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            # Only the exact payment-provider webhook authenticates the raw
            # body with its separate HMAC secret instead of browser CSRF.
            if path != "/api/billing/webhook":
                try:
                    check_action(request)
                except HTTPException as exc:
                    return fail(exc.detail, exc.status_code)
            claimed = request.headers.get("content-length")
            if claimed:
                try:
                    if not 0 <= int(claimed) <= MAX_BODY:
                        return fail("Request too large", 413)
                except ValueError:
                    return fail("Invalid content length", 400)
            body = await request.body()
            if len(body) > MAX_BODY:
                return fail("Request too large", 413)
        # Synchronous SQL and password hashing must not block ASGI's event
        # loop; the per-app lock also serializes concurrent first requests.
        if (path.startswith("/api/") or path == "/health/ready") and request.method != "OPTIONS":
            try:
                await run_in_threadpool(initialize_runtime)
            except StoreUnavailable:
                return fail("Service temporarily unavailable", 503)
        response = await call_next(request)
        return secure_headers(response, request)

    @app.get("/health/live", include_in_schema=False)
    def health():
        return {"status": "ok", "service": "ONE", "version": "1.3.1"}

    @app.get("/health/ready", include_in_schema=False)
    def ready(request: Request):
        request.app.state.store.get("platform", "health", "probe")
        return {"status": "ready"}

    for module in (identity, academics, exams, operations, communications, chat, billing):
        app.include_router(module.router)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "index.html")

    @app.get("/student", include_in_schema=False)
    def student_portal():
        return RedirectResponse("/student.html")

    @app.get("/student/login", include_in_schema=False)
    def student_login():
        return RedirectResponse("/student-login.html")

    @app.get("/portal/{role}", include_in_schema=False)
    def role_page(role: str):
        if role not in ("platform_admin","principal","class_teacher","subject_teacher","librarian","fees_officer","student","parent"):
            raise HTTPException(404, "Unknown portal")
        return RedirectResponse("/student.html" if role == "student" else "/portal.html?role=" + role + "#dashboard")

    @app.get("/api/{missing:path}", include_in_schema=False)
    def unknown_api(missing: str):
        raise HTTPException(404, "Unknown API endpoint")

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app

app = create_app()
