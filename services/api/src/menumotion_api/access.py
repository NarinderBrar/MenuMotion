"""Browser request boundary for the single-user loopback application."""

from starlette.datastructures import MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "localhost:8000", "127.0.0.1:8000"}
ALLOWED_ORIGINS = {
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
}
LOCAL_REQUEST_HEADER = "X-MenuMotion-Local-Request"
# Plain pages kept until front-end step 3 replaces intake; everything else is the React app.
LEGACY_PATHS = {"/intake.html", "/intake.js", "/studio.css"}
# Paths that never serve Studio HTML.
NON_STUDIO_PREFIXES = ("/v1/", "/internal/", "/health/", "/docs", "/redoc", "/openapi.json")
STUDIO_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; "
    "img-src 'self'; media-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
    "form-action 'self'"
)
# Every Studio route shares one document across client-side navigation. Keep the
# upload storage connection and isolated lab frame permission on that document.
LAB_ORIGIN = "http://127.0.0.1:8001"
APP_CSP = (
    STUDIO_CSP.replace("connect-src 'self';", "connect-src 'self' http://127.0.0.1:9000;")
    + f"; frame-src {LAB_ORIGIN}"
)
REVIEW_CSP = APP_CSP
# Published releases (/r/...): no scripts at all; the page styles itself inline.
RELEASE_CSP = (
    "default-src 'none'; media-src 'self'; style-src 'unsafe-inline'; img-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def studio_csp(path: str) -> str | None:
    """Content-Security-Policy for a Studio path, or None for API and docs paths."""
    if path == "/r" or path.startswith("/r/"):
        return RELEASE_CSP
    if path in LEGACY_PATHS:
        return STUDIO_CSP
    if path.startswith(NON_STUDIO_PREFIXES):
        return None
    return APP_CSP


class LocalAccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            # This app exposes HTTP/SSE only; no WebSocket policy or endpoints exist.
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        def values(name: bytes) -> list[str]:
            return [
                value.decode("latin1") for key, value in scope["headers"] if key.lower() == name
            ]

        hosts = values(b"host")
        origins = values(b"origin")
        sites = values(b"sec-fetch-site")
        error = None
        if len(hosts) != 1 or hosts[0].lower() not in ALLOWED_HOSTS:
            error = PlainTextResponse("Unexpected Host", status_code=400)
        elif origins and (len(origins) != 1 or origins[0] not in ALLOWED_ORIGINS):
            error = PlainTextResponse("Unexpected Origin", status_code=403)
        elif sites and (
            len(sites) != 1 or sites[0] not in {"same-origin", "same-site", "cross-site", "none"}
        ):
            error = PlainTextResponse("Unexpected fetch metadata", status_code=403)
        elif not origins and sites and sites[0] in {"same-site", "cross-site"}:
            error = PlainTextResponse("Cross-origin browser request refused", status_code=403)
        elif scope["method"] not in {"GET", "HEAD", "OPTIONS"} and values(
            b"x-menumotion-local-request"
        ) != ["1"]:
            error = PlainTextResponse("Local request header required", status_code=403)

        if error is None and (
            scope["path"] == "/workspace" or scope["path"].startswith("/workspace/")
        ):
            error = PlainTextResponse("Not Found", status_code=404)

        async def send_response(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                path = scope["path"]
                csp = studio_csp(path)
                if csp is not None:
                    headers["Content-Security-Policy"] = csp
                if csp is not None or path.startswith(("/v1/", "/internal/")):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        if error is not None:
            await error(scope, receive, send_response)
            return
        await self.app(scope, receive, send_response)
