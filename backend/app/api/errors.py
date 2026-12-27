"""RFC 9457 problem responses and their central exception mapping (ARCHITECTURE 3.8).

Bodies never contain input values, exception messages or stack traces.
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import ClientDisconnect

from app.core.context import get_request_id
from app.core.errors import AppError
from app.database.silence import CommitUnknownError

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_BASE = "https://eshop-ai.local/problems/"
INTERNAL_ERROR_DETAIL = "An unexpected error occurred. Quote the correlation ID when reporting it."
UNAVAILABLE_DETAIL = "The service is temporarily unavailable. Please try again shortly."
UNCONFIRMED_DETAIL = (
    "The service did not confirm the change. It may have been saved: check before you try again."
)
RETRY_AFTER_SECONDS = "5"
# Connection failures, timeouts and pool exhaustion of PostgreSQL and Redis.
DEPENDENCY_ERRORS: tuple[type[Exception], ...] = (
    OperationalError,
    PoolTimeoutError,
    RedisConnectionError,
    RedisTimeoutError,
)


def problem_type(code: str) -> str:
    return PROBLEM_TYPE_BASE + code.replace("_", "-")


def problem_response(
    *,
    status: int,
    title: str,
    code: str,
    detail: str | None = None,
    type_uri: str | None = None,
    errors: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build an `application/problem+json` response carrying the correlation ID."""
    body: dict[str, Any] = {
        "type": type_uri or problem_type(code),
        "title": title,
        "status": status,
        "detail": detail or title,
        "code": code,
        "correlation_id": get_request_id(),
    }
    if errors is not None:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=headers)


def internal_error_response() -> JSONResponse:
    return problem_response(
        status=500,
        title="Internal Server Error",
        code="internal_error",
        detail=INTERNAL_ERROR_DETAIL,
    )


def _http_error(_: Request, exc: Exception) -> JSONResponse:
    error = cast(StarletteHTTPException, exc)
    try:
        phrase = HTTPStatus(error.status_code).phrase
    except ValueError:
        phrase = "Error"
    return problem_response(
        status=error.status_code,
        title=phrase,
        code=phrase.lower().replace(" ", "_").replace("'", ""),
        type_uri="about:blank",
        headers=dict(error.headers) if error.headers else None,
    )


def _location(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out


def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    error = cast(RequestValidationError, exc)
    errors = [{"field": _location(e["loc"]), "code": str(e["type"])} for e in error.errors()]
    return problem_response(
        status=422,
        title="Validation Error",
        code="validation_error",
        detail="The request is invalid. See errors for the affected fields.",
        errors=errors,
    )


def _app_error(_: Request, exc: Exception) -> JSONResponse:
    error = cast(AppError, exc)
    return problem_response(
        status=error.status_code,
        title=error.title,
        code=error.code,
        detail=error.detail,
        headers=error.headers,
    )


def _dependency_unavailable(_: Request, exc: Exception) -> JSONResponse:
    """A data store is unreachable or too slow: retryable 503 without details."""
    unconfirmed = isinstance(getattr(exc, "orig", None), CommitUnknownError)
    logger.warning(
        "Dependency unavailable (%s)", "commit unconfirmed" if unconfirmed else type(exc).__name__
    )
    return problem_response(
        status=503,
        title="Service Unavailable",
        code="service_unavailable",
        detail=UNCONFIRMED_DETAIL if unconfirmed else UNAVAILABLE_DETAIL,
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


def _client_disconnected(_: Request, exc: Exception) -> JSONResponse:
    """The client (or the proxy cutting an upload off) left while the body was being read.

    Nobody receives this answer; it keeps the case out of the error log and the 500 count.
    """
    logger.info("Client disconnected while the request body was read")
    return problem_response(
        status=400,
        title="Bad Request",
        code="client_disconnected",
        detail="The request body was not received completely.",
    )


def register_error_handlers(app: FastAPI) -> None:
    """Map framework and application errors to problem responses.

    No `Exception` handler is registered on purpose: Starlette would route it
    to `ServerErrorMiddleware`, outside the request middleware. Unexpected
    errors are caught and logged by `RequestContextMiddleware` instead.
    """
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(ClientDisconnect, _client_disconnected)
    for error_type in DEPENDENCY_ERRORS:
        app.add_exception_handler(error_type, _dependency_unavailable)
