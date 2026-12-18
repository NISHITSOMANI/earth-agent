"""Durable jobs, stored answers and the audit trail (task P4-04).

:class:`SqlJobStore` is the database-backed :class:`~earth_agent.api.jobs.JobStore`:
a serverless host may serve a job's submit, its polls and its clarification
from different processes, so the job has to live somewhere they all see.

:func:`record_answer` writes one ``answers`` row per finished turn of a job -
the plan's "every answer saved with inputs, outputs, versions and timings":

* **inputs** - the question as typed, the date relative terms were anchored
  to, and the account that asked;
* **outputs** - the whole :class:`~earth_agent.agent.service.TurnResult`
  (resolved spec, prose, facts, chart data, provenance, or the refusal and
  its alternative), exactly as the client received it;
* **versions** - this package's version and commit, and every dataset fact
  the answer rests on (short name, collection version, DOI, run, processing
  version tokens, data cut-off, boundary vintage);
* **timings** - each graph step's duration, the time queued, and the total.

A refusal is stored too. "What did we decline to answer, and why" is as much
part of the record as what we answered, and P4-03's quota needs to tell the
two apart.
"""

from __future__ import annotations

import datetime as dt
import os
import threading
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, insert, select, update

from earth_agent import __version__
from earth_agent.api.db import Database, answers, audit, jobs
from earth_agent.api.jobs import Job, job_from_document, job_to_document

__all__ = [
    "SqlJobStore",
    "answer_id_for",
    "answer_summary",
    "build_versions",
    "count_answers",
    "record_answer",
    "stored_answer_json",
]


class SqlJobStore:
    """A :class:`~earth_agent.api.jobs.JobStore` in the API database.

    :meth:`update` is a read-modify-write: on Postgres the read takes a row
    lock (``SELECT ... FOR UPDATE``), so two processes cannot interleave; on
    SQLite, which ignores row locks, a process-wide lock serialises it instead
    (SQLite is single-process here by construction).
    """

    def __init__(self, db: Database) -> None:
        self._db = db
        self._lock = threading.Lock()

    def create(self, job: Job) -> None:
        with self._db.begin() as connection:
            connection.execute(
                insert(jobs).values(
                    id=job.id,
                    owner_id=job.owner_id,
                    client_request_id=job.client_request_id,
                    status=job.status.value,
                    document=job_to_document(job),
                    created_at=job.created_at,
                    updated_at=job.updated_at,
                )
            )
            audit(connection, "job.submitted", user_id=job.owner_id, subject_id=job.id)

    def find_submission(self, owner_id: str, client_request_id: str) -> Job | None:
        with self._db.begin() as connection:
            row = connection.execute(
                select(jobs.c.document).where(
                    jobs.c.owner_id == owner_id, jobs.c.client_request_id == client_request_id
                )
            ).first()
        return job_from_document(row.document) if row is not None else None

    def get(self, job_id: str) -> Job | None:
        with self._db.begin() as connection:
            row = connection.execute(select(jobs.c.document).where(jobs.c.id == job_id)).first()
        return job_from_document(row.document) if row is not None else None

    def update(self, job_id: str, mutate: Callable[[Job], None]) -> Job:
        with self._lock, self._db.begin() as connection:
            row = connection.execute(
                select(jobs.c.document).where(jobs.c.id == job_id).with_for_update()
            ).first()
            if row is None:
                raise KeyError(job_id)
            job = job_from_document(row.document)
            mutate(job)
            job.updated_at = dt.datetime.now(dt.UTC)
            connection.execute(
                update(jobs)
                .where(jobs.c.id == job_id)
                .values(
                    status=job.status.value,
                    document=job_to_document(job),
                    updated_at=job.updated_at,
                )
            )
            return job


def _commit() -> str | None:
    # Set by Vercel on every deployment; settable by hand anywhere else.
    return os.environ.get("VERCEL_GIT_COMMIT_SHA") or os.environ.get("EARTH_AGENT_GIT_SHA")


def build_versions(result: dict[str, Any]) -> dict[str, Any]:
    """Every version an answer depends on: the code's, and the data's."""
    versions: dict[str, Any] = {"earth_agent": __version__, "commit": _commit()}
    answer = result.get("answer") or {}
    provenance = answer.get("provenance")
    if provenance:
        versions["dataset"] = {
            key: provenance.get(key)
            for key in (
                "short_name",
                "collection_version",
                "doi",
                "run",
                "version_tokens",
                "data_cutoff",
                "boundary_vintage",
            )
        }
    return versions


def _timings(job: Job) -> dict[str, Any]:
    steps = {step.name: step.to_json()["duration_ms"] for step in job.steps}
    finished = max(
        (step.finished_at for step in job.steps if step.finished_at is not None), default=None
    )
    started = min(
        (step.started_at for step in job.steps if step.started_at is not None), default=None
    )
    return {
        "steps_ms": steps,
        "queued_ms": (
            round((started - job.created_at).total_seconds() * 1000)
            if started is not None and job.turns == 1
            else None
        ),
        "total_ms": (
            round((finished - started).total_seconds() * 1000)
            if started is not None and finished is not None
            else None
        ),
    }


def record_answer(db: Database, job: Job) -> None:
    """Store the finished turn ``job`` just completed. Idempotent per (job, turn).

    A failed turn has no result to store - it is audited instead, so a fault
    is still on the record.
    """
    if job.result is None:
        with db.begin() as connection:
            audit(
                connection,
                "job.failed",
                user_id=job.owner_id,
                subject_id=f"{job.id}.{job.turns}",
                code=(job.error or {}).get("code", ""),
            )
        return
    answer_id = f"{job.id}.{job.turns}"
    with db.begin() as connection:
        exists = connection.execute(select(answers.c.id).where(answers.c.id == answer_id)).first()
        if exists is not None:
            return
        connection.execute(
            insert(answers).values(
                id=answer_id,
                job_id=job.id,
                turn=job.turns,
                owner_id=job.owner_id,
                status=job.result["status"],
                reason_code=job.result.get("reason_code") or "",
                question=job.question,
                today=job.today.isoformat(),
                result=job.result,
                versions=build_versions(job.result),
                timings=_timings(job),
                created_at=dt.datetime.now(dt.UTC),
            )
        )
        audit(
            connection,
            "job.finished",
            user_id=job.owner_id,
            subject_id=answer_id,
            status=job.result["status"],
            reason_code=job.result.get("reason_code") or "",
        )


def count_answers(
    db: Database, owner_id: str, since: dt.datetime, statuses: tuple[str, ...]
) -> int:
    with db.begin() as connection:
        return connection.execute(
            select(func.count())
            .select_from(answers)
            .where(
                answers.c.owner_id == owner_id,
                answers.c.created_at >= since,
                answers.c.status.in_(statuses),
            )
        ).scalar_one()


def answer_id_for(job: Job) -> str | None:
    """The stored answer a finished job's latest turn became, if any."""
    if job.result is None or job.status.value in ("queued", "running"):
        return None
    return f"{job.id}.{job.turns}"


def stored_answer_json(row: Any) -> dict[str, Any]:
    """A stored answer in full: inputs, outputs, versions and timings."""
    return {
        "id": row.id,
        "job_id": row.job_id,
        "turn": row.turn,
        "question": row.question,
        "today": row.today,
        "status": row.status,
        "reason_code": row.reason_code,
        "result": row.result,
        "versions": row.versions,
        "timings": row.timings,
        "created_at": row.created_at.isoformat().replace("+00:00", "Z"),
        "share_slug": row.share_slug,
    }


def answer_summary(row: Any) -> dict[str, Any]:
    """One history-list entry: enough to recognise an answer, not the whole payload."""
    result = row.result or {}
    answer = result.get("answer") or {}
    return {
        "id": row.id,
        "job_id": row.job_id,
        "question": row.question,
        "status": row.status,
        "reason_code": row.reason_code,
        "headline": answer.get("prose") or result.get("message") or "",
        "created_at": row.created_at.isoformat().replace("+00:00", "Z"),
        "shared": row.share_slug is not None,
    }
