"""Small ASGI middlewares (batch E7): request-body cap.

A JSON or multipart body larger than the cap is refused before it is buffered, so
a hostile client cannot exhaust memory. The limit is generous for a 200 MB audio
upload streamed as multipart? No: uploads are streamed by Starlette, so the cap
applies to the declared ``Content-Length`` of all requests and is set above the
audio limit for the upload routes.
"""
from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

DEFAULT_MAX_BYTES = 256 * 1024 * 1024  # above the 200 MB audio cap


class BodySizeLimitMiddleware:
    """Reject a request whose declared ``Content-Length`` exceeds ``max_bytes``."""

    def __init__(self, app: ASGIApp, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self.app = app
        self.max_bytes = int(max_bytes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = {key.lower(): value for key, value in scope.get("headers", [])}
            raw = headers.get(b"content-length")
            if raw is not None:
                try:
                    declared = int(raw)
                except ValueError:
                    declared = None
                if declared is not None and declared > self.max_bytes:
                    response = JSONResponse(
                        status_code=413,
                        content={"error": {"code": "FILE_TOO_LARGE",
                                           "message": "request body is too large", "details": None}},
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def install_body_limit(app, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=max_bytes)
