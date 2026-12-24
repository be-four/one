"""ONE school ERP; single-origin app with local SQLite and persistent AWS DynamoDB."""
from __future__ import annotations
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from .core.store import init_store, Conflict, NotFound, StoreUnavailable
from .core.auth import bootstrap_admin
from .routers import identity, academics, exams, operations, communications

LOG = logging.getLogger("one")
WEB = Path(__file__).resolve().parents[2] / "web"
MAX_BODY = 2 * 1024 * 1024

def _bootstrap_secret(store) -> None:
    """Generated first-login credential; fetched only by the application role."""
    arn = os.environ.get("ONE_ADMIN_SECRET_ARN")
    if arn and not os.environ.get("ONE_ADMIN_PASSWORD") and store.get("platform", "locks", "platform-admin") is None:
        import boto3
        response = boto3.client("secretsmanager").get_secret_value(SecretId=arn)
        os.environ["ONE_ADMIN_PASSWORD"] = response["SecretString"]

def create_app(store=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application):
        yield

    app = FastAPI(
        title="ONE School Operations", version="1.0.0",
        description="Role-scoped school operations for one approved institution.",
        docs_url="/docs" if os.getenv("ONE_DEV_DOCS") == "1" else None,
        redoc_url=None, openapi_url="/openapi.json" if os.getenv("ONE_DEV_DOCS") == "1" else None,
        lifespan=lifespan,
    )
    app.state.store = store or init_store()
    _bootstrap_secret(app.state.store)
    bootstrap_admin(app.state.store)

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

    @app.middleware("http")
    async def security(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("x-one-action") != "1":
                return JSONResponse({"detail": "Missing request protection header"}, 403)
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Cross-site request rejected"}, 403)
            origin = request.headers.get("origin")
            if origin:
                supplied = urlsplit(origin)
                request_host = request.headers.get("host", "").lower()
                if supplied.netloc.lower() != request_host or supplied.scheme not in ("http", "https"):
                    return JSONResponse({"detail": "Origin not permitted"}, 403)
            claimed = request.headers.get("content-length")
            if claimed:
                try:
                    if not 0 <= int(claimed) <= MAX_BODY:
                        return JSONResponse({"detail": "Request too large"}, 413)
                except ValueError:
                    return JSONResponse({"detail": "Invalid content length"}, 400)
            body = await request.body()
            if len(body) > MAX_BODY:
                return JSONResponse({"detail": "Request too large"}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        if os.environ.get("ONE_TABLE"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if path.startswith("/api/") or path == "/" or path.endswith(".html"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health/live", include_in_schema=False)
    def health():
        return {"status": "ok", "service": "ONE", "version": "1.0.0"}

    @app.get("/health/ready", include_in_schema=False)
    def ready(request: Request):
        request.app.state.store.get("platform", "health", "probe")
        return {"status": "ready"}

    for module in (identity, academics, exams, operations, communications):
        app.include_router(module.router)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "index.html")

    @app.get("/portal/{role}", include_in_schema=False)
    def role_page(role: str):
        if role not in ("platform_admin","principal","class_teacher","subject_teacher","librarian","fees_officer","student","parent"):
            raise HTTPException(404, "Unknown portal")
        return RedirectResponse("/portal.html?role=" + role + "#dashboard")

    @app.get("/api/{missing:path}", include_in_schema=False)
    def unknown_api(missing: str):
        raise HTTPException(404, "Unknown API endpoint")

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app

app = create_app()
try:
    from mangum import Mangum
    handler = Mangum(app, lifespan="off")
except ImportError:
    handler = None
