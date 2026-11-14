"""API error envelope (batch E5-Q): ``{"error": {"code", "message", "details"}}``.

The envelope is **nested** so a client can distinguish transport errors from a body
it can parse. Nothing here ever returns a stack trace, an absolute path, a client
input echo or a token.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.science import ErrorBody, ErrorResponse

logger = logging.getLogger(__name__)

_HTTP_CODES = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 401: "UNAUTHORIZED", 403: "FORBIDDEN"}


class ApiError(Exception):
    """An error the API reports deliberately; ``status_code`` is the HTTP status."""

    def __init__(self, status_code: int, code: str, message: str,
                 details: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.status_code, self.code, self.message, self.details = status_code, code, message, details


def _body(code: str, message: str, details: Optional[dict[str, Any]] = None) -> dict:
    return ErrorResponse(error=ErrorBody(code=code, message=message, details=details)).model_dump()


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message, exc.details))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        # loc + msg only: never echo the submitted value back.
        errors = [
            {"loc": [str(part) for part in err.get("loc", ())], "msg": str(err.get("msg", "invalid"))}
            for err in exc.errors()
        ]
        return JSONResponse(status_code=422, content=_body("INVALID_REQUEST", "request validation failed",
                                                           {"errors": errors}))

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        code = _HTTP_CODES.get(exc.status_code, f"HTTP_{exc.status_code}")
        message = str(exc.detail) if exc.detail and exc.status_code < 500 else "request failed"
        return JSONResponse(status_code=exc.status_code, content=_body(code, message))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        logger.exception("unhandled API error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content=_body("INTERNAL_ERROR", "internal server error"))


def install_evidence_handler(app: FastAPI) -> None:
    """Register the evidence layer's typed error (import kept local: pandas-free import path)."""
    from app.evidence.validation import EvidenceError

    @app.exception_handler(EvidenceError)
    async def _evidence_error(request: Request, exc: EvidenceError):
        return JSONResponse(status_code=int(getattr(exc, "status_code", 400)),
                            content=_body(str(exc.code), str(exc.message)))
