"""The web server: security headers, health checks, the API and the web app."""
import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__, alerts, bot, console, customers, discovery, operations, poller, servers, tokens
from .api import router
from .config import get_settings
from .db import get_engine

log = logging.getLogger("fleet")
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                               "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; "
                               "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
MAX_BODY = 64 * 1024


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    work = (poller.supervise, operations.supervise, alerts.supervise, alerts.supervise_ping,
            bot.supervise, discovery.supervise, discovery.supervise_checks) if get_settings().poll else ()
    tasks = [asyncio.create_task(f()) for f in work]
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(title="PatFixIt Fleet", version=__version__, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status)


def blocked(request: Request) -> JSONResponse | None:
    host = request.headers.get("host", "").lower()
    name = urlsplit(f"//{host}").hostname or ""
    if request.url.path in ("/healthz", "/readyz") and name in ("127.0.0.1", "localhost"):
        return None
    if name not in get_settings().allowed_hosts:  # stops DNS rebinding
        return error(421, "wrong_address", "This address is not set up for Fleet. If it is a name of your own, "
                     "run this on Fleet's server: sudo ./install.sh install --hostname THE-NAME")
    if request.method not in ("GET", "HEAD"):
        # Another website can't send this header or fake its origin.
        origin = request.headers.get("origin")
        by_token = request.headers.get("authorization", "").startswith("Bearer ")  # can't come from a cookie
        if (request.headers.get("x-fleet") != "1" and not by_token) or (origin and origin.lower() != f"https://{host}"):
            return error(403, "wrong_origin", "This request did not come from the Fleet page.")
        length = request.headers.get("content-length", "")
        if "transfer-encoding" in request.headers or (length and (not length.isdigit() or int(length) > MAX_BODY)):
            return error(413, "too_large", "This request is too large.")
    return None


@app.middleware("http")
async def protect(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    response: Response = blocked(request) or await call_next(request)
    for k, v in HEADERS.items():
        response.headers[k] = v
    # The names of these files change with their content. Everything else can be private.
    lasting = request.url.path.startswith("/assets/") and response.status_code in (200, 304)
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if lasting else "no-store"
    return response


@app.exception_handler(HTTPException)
async def on_problem(_: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        return JSONResponse(exc.detail, exc.status_code)
    return error(exc.status_code, "error", str(exc.detail))


@app.exception_handler(RequestValidationError)
async def on_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Names the field only. The default answer repeats the input, which can be a password."""
    first = exc.errors()[0]
    field = str(first["loc"][-1])
    text_ = "The password needs 12 to 128 characters." if field in ("password", "new") else f"Check the field: {field}."
    return error(422, "invalid", text_)


@app.exception_handler(Exception)
async def on_crash(request: Request, exc: Exception) -> JSONResponse:
    log.error("%s %s failed: %s", request.method, request.url.path, type(exc).__name__)
    return error(500, "internal", "Something went wrong on the server. Its log has the details.")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
def readyz() -> JSONResponse:
    try:
        with get_engine().connect() as c:
            c.execute(text("SELECT 1 FROM users LIMIT 1"))
    except Exception as exc:  # any database problem means: not ready
        log.warning("not ready: %s", type(exc).__name__)
        return JSONResponse({"status": "database not ready"}, 503)
    return JSONResponse({"status": "ready", "version": __version__})


class Pack:
    """Compresses the few answers that grow with the number of servers. Not all of them: an answer with a secret in it,
    such as the one after a login, must not be compressed together with text from outside."""
    PATHS = frozenset(f"/api/v1/{x}" for x in ("hosts", "running", "inventory", "integrations", "operations"))

    def __init__(self, app: ASGIApp) -> None:
        self.plain, self.packed = app, GZipMiddleware(app, minimum_size=2000, compresslevel=4)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        large = scope["type"] == "http" and scope["method"] == "GET" and (
            scope["path"] in self.PATHS or scope["path"].endswith(("/report", "/history")))
        await (self.packed if large else self.plain)(scope, receive, send)


app.add_middleware(Pack)
app.include_router(router)
app.include_router(servers.router)
app.include_router(customers.router)
app.include_router(operations.router)
app.include_router(console.router)
app.include_router(discovery.router)
app.include_router(tokens.router)
app.include_router(alerts.router)
app.include_router(servers.public)


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def no_such_api(rest: str) -> JSONResponse:
    return error(404, "not_found", "This API address doesn't exist.")


web = get_settings().web_dir
if web.is_dir():
    # Compressed only here: answers of the API hold secrets, and compressing those can give them away.
    app.mount("/assets", GZipMiddleware(StaticFiles(directory=web / "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> FileResponse:
        named = {"manifest.webmanifest", "icon.svg", "icon-180.png", "icon-512.png"}
        return FileResponse(web / path if path in named else web / "index.html")
