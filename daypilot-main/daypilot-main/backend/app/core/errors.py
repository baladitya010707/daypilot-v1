"""Standardized API error types and FastAPI exception handlers."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

ErrorCode = Literal[
    "UNAUTHENTICATED",
    "FORBIDDEN",
    "NOT_FOUND",
    "VALIDATION_ERROR",
    "CONFLICT",
    "RATE_LIMITED",
    "PROVIDER_UNAVAILABLE",
    "DATABASE_UNAVAILABLE",
    "INTERNAL_ERROR",
]


class ApiError(Exception):
    """Domain/API exception that serializes to the shared PRD error envelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: ErrorCode,
        message: str,
        details: list[dict[str, str]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_payload(
    code: ErrorCode,
    message: str,
    details: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"code": code, "message": message}
    if details:
        body["details"] = details
    return {"error": body}


def _format_validation_errors(exc: RequestValidationError) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for err in exc.errors():
        loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path")]
        field = ".".join(loc) if loc else "request"
        msg = str(err.get("msg", "Invalid value."))
        # Strip Pydantic's "Value error, " prefix for cleaner user-facing messages
        if msg.startswith("Value error, "):
            msg = msg[len("Value error, "):]
        items.append({"field": field, "message": msg})
    return items


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers matching PRD Section 8."""

    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.code, exc.message, exc.details),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        details = _format_validation_errors(exc)
        first_message = details[0]["message"] if details else "Invalid request payload."
        return JSONResponse(
            status_code=422,
            content=error_payload("VALIDATION_ERROR", first_message, details),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code_map: dict[int, ErrorCode] = {
            401: "UNAUTHENTICATED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "CONFLICT",
            422: "VALIDATION_ERROR",
            429: "RATE_LIMITED",
            503: "DATABASE_UNAVAILABLE",
        }
        code = code_map.get(exc.status_code, "INTERNAL_ERROR")
        message = str(exc.detail) if isinstance(exc.detail, str) else "Request failed."
        if exc.status_code >= 500:
            message = "An unexpected server error occurred."
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code, message),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=error_payload("INTERNAL_ERROR", "An unexpected server error occurred."),
        )


def sanitize_error_message(raw: str, max_length: int = 240) -> str:
    """Strip newlines, potential bearer tokens/keys, and cap length."""
    cleaned = " ".join(str(raw).split())
    lowered = cleaned.lower()
    for sensitive in ("bearer ", "apikey", "service_role", "eyj", "aiza"):
        if sensitive in lowered:
            return "External service error (details redacted)."
    if len(cleaned) > max_length:
        return cleaned[: max_length - 3] + "..."
    return cleaned or "Unexpected error."
