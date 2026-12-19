"""Static lab origin (Task 4.7): serves the built lab bundle with the reviewed lab CSP.

Local stand-in for the dedicated lab domain (D10): a separate origin (port 8001),
no cookies, no credentials, no API routes and no network access for the lab page
(``connect-src 'none'``). The host workspace sends data by validated postMessage.
Policy follows spike S5, tightened from ``connect-src 'self'`` to ``'none'``.
"""

import os
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HOST_ORIGINS = ("http://127.0.0.1:8000", "http://localhost:8000")
ALLOWED_HOSTS = {"127.0.0.1:8001", "localhost:8001"}
LAB_CSP = "; ".join(
    [
        "default-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors " + " ".join(HOST_ORIGINS),
        "script-src 'self'",
        "worker-src 'self'",
        "style-src 'self'",
        "img-src 'self' data: blob:",
        "connect-src 'none'",
        "font-src 'self'",
        # Only the sandboxed generated-module page (generated.html) is framed.
        "frame-src 'self'",
    ]
)
GENERATED_CSP = "; ".join(
    [
        "default-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
        # Every ancestor must match: the lab page (self) and the Studio host above it.
        "frame-ancestors 'self' " + " ".join(HOST_ORIGINS),
        "script-src 'self' blob:",
        "worker-src 'none'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "connect-src 'none'",
    ]
)
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def headers_for(path: str) -> dict[str, str]:
    headers = dict(HEADERS)
    headers["Content-Security-Policy"] = GENERATED_CSP if path == "/generated.html" else LAB_CSP
    if path.startswith("/assets/"):
        # generated.html runs in an opaque sandbox (origin "null"), so its module
        # scripts load cross-origin. The bundle is public static code, never served
        # with cookies; anonymous reads are safe and required.
        headers["Access-Control-Allow-Origin"] = "*"
        headers["Cross-Origin-Resource-Policy"] = "cross-origin"
    return headers


class LabBoundary:
    """Only GET/HEAD for the lab hosts; every response carries the lab headers."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        host = dict(scope["headers"]).get(b"host", b"").decode("latin-1").lower()
        error = None
        if host not in ALLOWED_HOSTS:
            error = PlainTextResponse("Unexpected Host", status_code=400)
        elif scope["method"] not in {"GET", "HEAD"}:
            error = PlainTextResponse("Method not allowed", status_code=405)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"set-cookie"
                ]
                headers += [
                    (k.lower().encode(), v.encode()) for k, v in headers_for(scope["path"]).items()
                ]
                message["headers"] = headers
            await send(message)

        if error is not None:
            await error(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)


def lab_directory() -> Path:
    default = Path(__file__).resolve().parents[4] / "apps/studio/dist/lab"
    return Path(os.environ.get("MENUMOTION_LAB_DIST", str(default)))


def create_lab_app(directory: Path | None = None) -> ASGIApp:
    root = Starlette()
    root.mount("/", StaticFiles(directory=directory or lab_directory(), html=True), name="lab")
    return LabBoundary(root)


app = create_lab_app() if lab_directory().is_dir() else None
