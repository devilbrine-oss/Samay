"""ErrorResponse envelope + exception handlers (batch B5). No stack traces leak."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)

try:  # contract envelope if B0 defines it; otherwise this additive definition
    from app.schemas import ErrorResponse
except ImportError:
    class ErrorResponse(BaseModel):
        code: str
        message: str
        details: dict | None = None


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status_code, self.code, self.message, self.details = status_code, code, message, details


def _body(code: str, message: str, details: dict | None = None) -> dict:
    return ErrorResponse(code=code, message=message, details=details).model_dump()


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message, exc.details))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content=_body("INVALID_REQUEST", "request validation failed",
                                                           {"errors": exc.errors()}))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        logger.exception("unhandled API error")
        return JSONResponse(status_code=500, content=_body("INTERNAL_ERROR", "internal server error"))
