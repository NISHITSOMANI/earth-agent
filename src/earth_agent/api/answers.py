"""Answer history, notebooks and sharing (tasks P4-04, P4-09, P4-11).

* ``GET /api/answers`` - the signed-in user's answers, newest first (summaries).
* ``GET /api/answers/{id}`` - one stored answer in full: inputs, outputs,
  versions and timings, exactly as recorded when it was produced.

A stored answer is a record, not a recomputation: it shows what was answered
at the time, from the data as it stood then, with the versions that produced
it. Re-running it against today's store is the notebook's job (P4-09).
"""

from __future__ import annotations

import datetime as dt
import secrets
from typing import Any

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import select, update

from earth_agent.agent.service import ReproductionMismatch, export_reproduction
from earth_agent.api.auth import CurrentUser, User
from earth_agent.api.db import Database, answers, audit
from earth_agent.api.errors import ApiError
from earth_agent.api.limits import client_key, count_events, note_event
from earth_agent.api.storage import answer_summary, stored_answer_json

__all__ = ["owned_answer_row", "router"]

router = APIRouter()


def _db(request: Request) -> Database:
    return request.app.state.db


def owned_answer_row(request: Request, answer_id: str, user: User) -> Any:
    """The stored answer, if it belongs to ``user``; otherwise a 404 (never a 403)."""
    with _db(request).begin() as connection:
        row = connection.execute(
            select(answers).where(answers.c.id == answer_id, answers.c.owner_id == user.id)
        ).first()
    if row is None:
        raise ApiError(404, "answer_not_found", "no stored answer with this id")
    return row


@router.get("/answers")
def list_answers(
    request: Request, user: CurrentUser, limit: int = Query(default=50, ge=1, le=200)
) -> dict[str, Any]:
    with _db(request).begin() as connection:
        rows = connection.execute(
            select(answers)
            .where(answers.c.owner_id == user.id)
            .order_by(answers.c.created_at.desc(), answers.c.id.desc())
            .limit(limit)
        ).all()
    return {"answers": [answer_summary(row) for row in rows]}


@router.get("/answers/{answer_id}")
def get_answer(request: Request, answer_id: str, user: CurrentUser) -> dict[str, Any]:
    return stored_answer_json(owned_answer_row(request, answer_id, user))


_MEDIA = {"ipynb": "application/x-ipynb+json", "py": "text/x-python; charset=utf-8"}


def notebook_response(row: Any, fmt: str, stem: str) -> Response:
    """The reproduction notebook/script for a stored answer row (P4-09), or an error."""
    if fmt not in _MEDIA:
        raise ApiError(404, "not_found", "notebooks are available as .ipynb or .py")
    result = row.result or {}
    if row.status != "answered" or not result.get("answer") or not result.get("spec"):
        raise ApiError(404, "no_notebook", "only an answered question has a number to reproduce")
    try:
        text = export_reproduction(result["spec"], result["answer"], fmt)
    except ReproductionMismatch as mismatch:
        raise ApiError(
            409,
            "notebook_stale",
            f"{mismatch}. The answer shown is still the record of what was said.",
        ) from None
    return Response(
        text,
        media_type=_MEDIA[fmt],
        headers={"Content-Disposition": f'attachment; filename="{stem}.{fmt}"'},
    )


@router.get("/answers/{answer_id}/notebook.{fmt}")
def answer_notebook(request: Request, answer_id: str, fmt: str, user: CurrentUser) -> Response:
    row = owned_answer_row(request, answer_id, user)
    return notebook_response(row, fmt, f"earth-agent-{row.id}")


# --- sharing (P4-11) ---------------------------------------------------------------
#
# Sharing is opt-in, per answer, by its owner. A shared answer gets a random
# slug unrelated to its id, so a share link reveals nothing about the account
# or the job, and unsharing makes the old link stop working. A public reader
# sees what the owner saw - the question, the answer, its provenance - and
# never who asked: no owner, job id or email is in the public payload.


def _public_json(row: Any) -> dict[str, Any]:
    return {
        "question": row.question,
        "today": row.today,
        "status": row.status,
        "result": row.result,
        "versions": row.versions,
        "created_at": row.created_at.isoformat().replace("+00:00", "Z"),
        "share_slug": row.share_slug,
    }


@router.post("/answers/{answer_id}/share")
def share_answer(request: Request, answer_id: str, user: CurrentUser) -> dict[str, Any]:
    row = owned_answer_row(request, answer_id, user)
    if row.status != "answered":
        raise ApiError(409, "not_shareable", "only an answered question can be shared")
    slug = row.share_slug
    if slug is None:
        slug = secrets.token_urlsafe(12)
        with _db(request).begin() as connection:
            connection.execute(
                update(answers).where(answers.c.id == row.id).values(share_slug=slug)
            )
            audit(connection, "answer.shared", user_id=user.id, subject_id=row.id)
    return {"share_slug": slug, "url": f"/a/{slug}"}


@router.delete("/answers/{answer_id}/share", status_code=204)
def unshare_answer(request: Request, answer_id: str, user: CurrentUser) -> Response:
    row = owned_answer_row(request, answer_id, user)
    if row.share_slug is not None:
        with _db(request).begin() as connection:
            connection.execute(
                update(answers).where(answers.c.id == row.id).values(share_slug=None)
            )
            audit(connection, "answer.unshared", user_id=user.id, subject_id=row.id)
    return Response(status_code=204)


def _shared_row(request: Request, slug: str) -> Any:
    with _db(request).begin() as connection:
        row = connection.execute(select(answers).where(answers.c.share_slug == slug)).first()
    if row is None:
        raise ApiError(
            404,
            "shared_answer_not_found",
            "this link does not point to a shared answer (it may have been unshared)",
        )
    return row


@router.get("/shared/{slug}")
def shared_answer(request: Request, slug: str) -> dict[str, Any]:
    """Public and read-only: no session needed."""
    return _public_json(_shared_row(request, slug))


@router.get("/shared/{slug}/notebook.{fmt}")
def shared_notebook(request: Request, slug: str, fmt: str) -> Response:
    """Public, so rate-limited per client: each call re-runs a computation."""
    row = _shared_row(request, slug)
    settings = request.app.state.settings
    key = f"shared_notebook:{client_key(request, settings)}"
    if (
        count_events(_db(request), key, dt.timedelta(hours=1))
        >= settings.shared_notebooks_per_client_per_hour
    ):
        raise ApiError(
            429,
            "rate_limited",
            "too many notebook downloads from this connection; please try again later",
            headers={"Retry-After": "3600"},
        )
    note_event(_db(request), key)
    return notebook_response(row, fmt, f"earth-agent-shared-{slug}")
