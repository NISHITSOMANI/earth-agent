"""Request guards that apply to every state-changing request (P4-02, ADR 0032).

The session cookie is ``SameSite=Lax``, which already keeps it off cross-site
``POST``\\s in current browsers. These two checks are a second layer, cheap
and independent of browser behaviour:

* **Content type.** A cross-site HTML form can only send
  ``application/x-www-form-urlencoded``, ``multipart/form-data`` or
  ``text/plain`` - never ``application/json`` - and cannot omit the header.
  So a state-changing request may carry no ``Content-Type`` (an empty-bodied
  ``fetch``) or JSON, and nothing else.
* **Origin.** Browsers send ``Origin`` on every cross-origin ``POST``. When it
  is present it must be the API's own origin or one explicitly configured
  (the local Vite dev server). Requests with no ``Origin`` at all are not
  browser cross-site requests and are let through (curl, server-to-server).
"""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import FastAPI, Request

from earth_agent.api.errors import error_response
from earth_agent.api.settings import ApiSettings

__all__ = ["install_request_guards"]

_UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _own_host(request: Request) -> str | None:
    # Behind a proxy (Vercel), the public host arrives as X-Forwarded-Host.
    return request.headers.get("x-forwarded-host") or request.headers.get("host")


def install_request_guards(app: FastAPI, settings: ApiSettings) -> None:
    allowed_origins = {origin.rstrip("/") for origin in settings.cors_origins}

    @app.middleware("http")
    async def _guard(request: Request, call_next):
        if request.method in _UNSAFE:
            content_type = request.headers.get("content-type")
            if content_type is not None:
                media_type = content_type.split(";", 1)[0].strip().lower()
                if media_type != "application/json":
                    return error_response(
                        request,
                        415,
                        "unsupported_media_type",
                        "send the request body as JSON (Content-Type: application/json)",
                    )
            origin = request.headers.get("origin")
            if origin is not None:
                origin = origin.rstrip("/")
                if origin not in allowed_origins and urlsplit(origin).netloc != _own_host(request):
                    return error_response(
                        request,
                        403,
                        "origin_not_allowed",
                        "this request came from a site that is not allowed to call the API",
                    )
        return await call_next(request)
