"""Answer history: every stored answer, for the account that asked it (task P4-04).

* ``GET /api/answers`` - the signed-in user's answers, newest first (summaries).
* ``GET /api/answers/{id}`` - one stored answer in full: inputs, outputs,
  versions and timings, exactly as recorded when it was produced.

A stored answer is a record, not a recomputation: it shows what was answered
at the time, from the data as it stood then, with the versions that produced
it. Re-running it against today's store is the notebook's job (P4-09).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import select

from earth_agent.agent.service import ReproductionMismatch, export_reproduction
from earth_agent.api.auth import CurrentUser, User
from earth_agent.api.db import Database, answers
from earth_agent.api.errors import ApiError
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
