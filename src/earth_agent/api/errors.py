"""One error format for every failure the API can return (task P4-01).

Every non-2xx response has the same body, whatever raised it::

    {"error": {"code": "job_not_found", "message": "...", "request_id": "...", "detail": ...}}

* ``code`` is stable and machine-readable - a client branches on it, never on
  the wording of ``message``, which is free to improve.
* ``message`` is written for a person.
* ``request_id`` matches the ``X-Request-ID`` response header, so a user
  reporting a problem can quote one string that finds the server log line.
* ``detail`` is optional structured context (e.g. which request field failed
  validation). It never carries a stack trace or an exception's repr: an
  unexpected server fault is logged in full and reported to the client only as
  ``internal_error``, because exception text can leak paths, SQL or data.

A refusal is **not** an error. "That question cannot be answered, and here is
why" is a successful response carrying the refusal (HTTP 200/202 with a
``refused`` result); only failures of the request itself use this format.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

__all__ = ["REQUEST_ID_HEADER", "ApiError", "error_response", "install_error_handling"]

log = logging.getLogger("earth_agent.api")

REQUEST_ID_HEADER = "X-Request-ID"

_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    429: "rate_limited",
}


class ApiError(Exception):
    """A request failure with a stable ``code``, raised anywhere in a route."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        detail: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.detail = detail
        self.headers = headers or {}


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or uuid.uuid4().hex


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    *,
    detail: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    body: dict[str, Any] = {"code": code, "message": message, "request_id": request_id}
    if detail is not None:
        body["detail"] = detail
    return JSONResponse(
        {"error": body},
        status_code=status_code,
        headers={**(headers or {}), REQUEST_ID_HEADER: request_id},
    )


def _validation_detail(error: RequestValidationError) -> list[dict[str, Any]]:
    # Location and message only: pydantic's raw error also echoes the
    # offending input back, which for a free-text field can be large and is
    # the client's own data anyway.
    return [
        {"loc": [str(part) for part in item.get("loc", ())], "message": item.get("msg", "")}
        for item in error.errors()
    ]


def install_error_handling(app: FastAPI) -> None:
    """Request ids on every response, and the one error format on every failure."""

    @app.middleware("http")
    async def _assign_request_id(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request.state.request_id
        return response

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, error: ApiError) -> JSONResponse:
        return error_response(
            request,
            error.status_code,
            error.code,
            error.message,
            detail=error.detail,
            headers=error.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_CODES.get(error.status_code, "http_error")
        message = error.detail if isinstance(error.detail, str) else code.replace("_", " ")
        return error_response(
            request, error.status_code, code, message, headers=dict(error.headers or {})
        )

    @app.exception_handler(RequestValidationError)
    async def _invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        return error_response(
            request,
            422,
            "invalid_request",
            "the request body or parameters were not valid",
            detail=_validation_detail(error),
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, error: Exception) -> JSONResponse:
        request_id = _request_id(request)
        log.exception(
            "unhandled error serving %s %s [%s]", request.method, request.url.path, request_id
        )
        return error_response(
            request,
            500,
            "internal_error",
            "the server hit an unexpected fault; it has been logged under this request id",
        )
