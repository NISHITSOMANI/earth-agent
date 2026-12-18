"""The asynchronous job model (task P4-01).

A question is submitted as a *job*, not answered inside a long-held request:
free-tier hosts cap request duration and sleep when idle (ADR 0008), and a
client deserves to see what is happening rather than a spinner. So:

1. ``POST /api/jobs`` creates a job and returns it at once (``queued``), with
   its id. Nothing about the answer is known yet.
2. The job runs the question through the agent layer
   (:class:`~earth_agent.agent.service.AgentRunner`), and every graph node
   reports itself as ``running`` then ``done`` on the job's ``steps``.
3. ``GET /api/jobs/{id}`` returns the job as it stands - the client polls
   until ``status`` is no longer ``queued``/``running``.
4. If the question named an ambiguous place, the job stops at
   ``needs_clarification`` with the real candidate list; ``POST
   /api/jobs/{id}/clarify`` resumes the *same* paused graph thread with the
   chosen option, exactly as the P3-09 interrupt was designed to be resumed.

A refused question is a *finished* job (``done``) whose result says
``refused`` - refusing is the product working. ``failed`` is reserved for a
server-side fault, and never carries a partial answer.

Storage is behind :class:`JobStore` so that P4-04 can put jobs in Postgres
without touching anything here; :class:`InMemoryJobStore` is the P4-01 store,
bounded so a long-lived process cannot grow without limit.
"""

from __future__ import annotations

import copy
import datetime as dt
import logging
import secrets
import threading
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from earth_agent.agent.service import STEPS, TurnResult, TurnStatus

__all__ = [
    "InMemoryJobStore",
    "Job",
    "JobConflict",
    "JobService",
    "JobStatus",
    "JobStore",
    "StepRecord",
    "job_from_document",
    "job_to_document",
]

log = logging.getLogger("earth_agent.api.jobs")

#: How long a client should wait before polling an unfinished job again.
POLL_AFTER_MS = 400


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    NEEDS_CLARIFICATION = "needs_clarification"
    DONE = "done"
    FAILED = "failed"


#: States in which nothing is executing, so the job may be evicted or resumed.
_AT_REST = {JobStatus.NEEDS_CLARIFICATION, JobStatus.DONE, JobStatus.FAILED}


class JobConflict(Exception):
    """The job is not in a state that allows the requested action."""


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _iso(moment: dt.datetime | None) -> str | None:
    return moment.isoformat().replace("+00:00", "Z") if moment is not None else None


@dataclass
class StepRecord:
    """One graph node's progress on one turn of a job."""

    name: str
    label: str
    state: str = "pending"  # pending | running | waiting | done | skipped
    started_at: dt.datetime | None = None
    finished_at: dt.datetime | None = None

    def to_json(self) -> dict[str, Any]:
        duration_ms = (
            round((self.finished_at - self.started_at).total_seconds() * 1000)
            if self.started_at is not None and self.finished_at is not None
            else None
        )
        return {
            "name": self.name,
            "label": self.label,
            "state": self.state,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
            "duration_ms": duration_ms,
        }


def _fresh_steps() -> list[StepRecord]:
    return [StepRecord(step.name, step.label) for step in STEPS]


@dataclass
class Job:
    id: str
    question: str
    #: The date relative phrases ("last monsoon", "yesterday") were anchored
    #: to: the server's UTC date when the job was submitted, since every
    #: product's day is a UTC day (IMERG's own convention).
    today: dt.date
    status: JobStatus
    created_at: dt.datetime
    updated_at: dt.datetime
    steps: list[StepRecord] = field(default_factory=_fresh_steps)
    #: :meth:`TurnResult.to_json` of the latest turn, once it has finished.
    result: dict[str, Any] | None = None
    #: ``{"code", "message"}`` when ``status`` is ``failed``.
    error: dict[str, str] | None = None
    #: 1 for the first turn; +1 for each clarification resumed.
    turns: int = 1
    #: The account that submitted it (P4-02). Not part of :meth:`to_json`: a
    #: client only ever sees its own jobs, so the field would say nothing.
    owner_id: str | None = None
    #: Idempotency key from the client, if it sent one (P4-12).
    client_request_id: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status.value,
            "question": self.question,
            "today": self.today.isoformat(),
            "turns": self.turns,
            "steps": [step.to_json() for step in self.steps],
            "result": self.result,
            "error": self.error,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
            "poll_after_ms": None if self.status in _AT_REST else POLL_AFTER_MS,
        }


def _parse(moment: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(moment) if moment is not None else None


def job_to_document(job: Job) -> dict[str, Any]:
    """The job as storable JSON - everything, including the owner, lossless."""
    return {
        "id": job.id,
        "question": job.question,
        "today": job.today.isoformat(),
        "status": job.status.value,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
        "steps": [
            {
                "name": step.name,
                "label": step.label,
                "state": step.state,
                "started_at": step.started_at.isoformat() if step.started_at else None,
                "finished_at": step.finished_at.isoformat() if step.finished_at else None,
            }
            for step in job.steps
        ],
        "result": job.result,
        "error": job.error,
        "turns": job.turns,
        "owner_id": job.owner_id,
        "client_request_id": job.client_request_id,
    }


def job_from_document(document: dict[str, Any]) -> Job:
    return Job(
        id=document["id"],
        question=document["question"],
        today=dt.date.fromisoformat(document["today"]),
        status=JobStatus(document["status"]),
        created_at=dt.datetime.fromisoformat(document["created_at"]),
        updated_at=dt.datetime.fromisoformat(document["updated_at"]),
        steps=[
            StepRecord(
                name=step["name"],
                label=step["label"],
                state=step["state"],
                started_at=_parse(step["started_at"]),
                finished_at=_parse(step["finished_at"]),
            )
            for step in document["steps"]
        ],
        result=document["result"],
        error=document["error"],
        turns=document["turns"],
        owner_id=document["owner_id"],
        client_request_id=document.get("client_request_id"),
    )


class JobStore(Protocol):
    """Where jobs live. Every read returns a snapshot the caller may not mutate
    into the store; every write goes through :meth:`update`, atomically."""

    def create(self, job: Job) -> None: ...

    def get(self, job_id: str) -> Job | None: ...

    def find_submission(self, owner_id: str, client_request_id: str) -> Job | None:
        """The job ``owner_id`` already submitted under ``client_request_id``, if any."""
        ...

    def update(self, job_id: str, mutate: Callable[[Job], None]) -> Job:
        """Apply ``mutate`` to the stored job atomically and return the result.

        If ``mutate`` raises, the stored job is unchanged and the exception
        propagates. Raises :class:`KeyError` for an unknown id.
        """
        ...


class InMemoryJobStore:
    """A bounded, thread-safe, process-local :class:`JobStore`."""

    def __init__(self, max_jobs: int = 1000) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._max_jobs = max_jobs

    def create(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.id] = copy.deepcopy(job)
            self._evict()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return copy.deepcopy(job) if job is not None else None

    def find_submission(self, owner_id: str, client_request_id: str) -> Job | None:
        with self._lock:
            for job in self._jobs.values():
                if job.owner_id == owner_id and job.client_request_id == client_request_id:
                    return copy.deepcopy(job)
            return None

    def update(self, job_id: str, mutate: Callable[[Job], None]) -> Job:
        with self._lock:
            working = copy.deepcopy(self._jobs[job_id])
            mutate(working)
            working.updated_at = _utcnow()
            self._jobs[job_id] = working
            return copy.deepcopy(working)

    def _evict(self) -> None:
        # Oldest at-rest jobs first; a queued or running job is never dropped
        # from under the worker that is about to write its result.
        excess = len(self._jobs) - self._max_jobs
        if excess <= 0:
            return
        at_rest = sorted(
            (job for job in self._jobs.values() if job.status in _AT_REST),
            key=lambda job: job.updated_at,
        )
        for job in at_rest[:excess]:
            del self._jobs[job.id]


class RunnerLike(Protocol):
    def ask(self, question: str, *, thread_id: str, today: dt.date, on_step: Any) -> TurnResult: ...

    def resume(self, thread_id: str, choice: int, *, on_step: Any) -> TurnResult: ...


Work = Callable[[RunnerLike, Callable[[str, str], None]], TurnResult]


class JobService:
    """Submits, runs, resumes and reports jobs.

    ``executor=None`` runs each job inside the call that submits it (the
    serverless ``inline`` mode); otherwise jobs run on ``executor``'s threads
    and the submitting call returns immediately.
    """

    def __init__(
        self,
        store: JobStore,
        runner: Callable[[], RunnerLike],
        *,
        executor: Executor | None,
        today: Callable[[], dt.date] = lambda: _utcnow().date(),
        on_turn_finished: Callable[[Job], None] | None = None,
    ) -> None:
        self._store = store
        self._runner = runner
        self._executor = executor
        self._today = today
        #: Called with the job after every turn ends, failed turns included -
        #: P4-04 records the answer and the audit event here.
        self._on_turn_finished = on_turn_finished

    def get(self, job_id: str) -> Job | None:
        return self._store.get(job_id)

    def find_submission(self, owner_id: str, client_request_id: str) -> Job | None:
        return self._store.find_submission(owner_id, client_request_id)

    def submit(
        self, question: str, *, owner_id: str | None = None, client_request_id: str | None = None
    ) -> Job:
        now = _utcnow()
        job = Job(
            id=secrets.token_urlsafe(16),
            question=question,
            today=self._today(),
            status=JobStatus.QUEUED,
            created_at=now,
            updated_at=now,
            owner_id=owner_id,
            client_request_id=client_request_id,
        )
        self._store.create(job)
        today = job.today
        self._dispatch(
            job.id,
            lambda runner, on_step: runner.ask(
                question, thread_id=job.id, today=today, on_step=on_step
            ),
        )
        return self._snapshot(job.id)

    def clarify(self, job_id: str, choice: int) -> Job:
        """Resume a job paused at ``needs_clarification`` with option ``choice``.

        Raises :class:`KeyError` for an unknown job and :class:`JobConflict`
        for one that is not waiting on a clarification - including a second
        resume of a job already resumed, which LangGraph itself would treat as
        a silent no-op (ADR 0029); here it is a clear conflict instead.
        """

        def _reopen(job: Job) -> None:
            if job.status is not JobStatus.NEEDS_CLARIFICATION:
                raise JobConflict(f"job is {job.status.value}, not waiting on a clarification")
            job.status = JobStatus.QUEUED
            job.turns += 1
            job.steps = _fresh_steps()

        self._store.update(job_id, _reopen)
        self._dispatch(
            job_id, lambda runner, on_step: runner.resume(job_id, choice, on_step=on_step)
        )
        return self._snapshot(job_id)

    # --- execution ---------------------------------------------------------------

    def _snapshot(self, job_id: str) -> Job:
        job = self._store.get(job_id)
        assert job is not None
        return job

    def _dispatch(self, job_id: str, work: Work) -> None:
        if self._executor is None:
            self._execute(job_id, work)
        else:
            self._executor.submit(self._execute, job_id, work)

    def _execute(self, job_id: str, work: Work) -> None:
        def _start(job: Job) -> None:
            job.status = JobStatus.RUNNING

        self._store.update(job_id, _start)

        def on_step(name: str, state: str) -> None:
            moment = _utcnow()

            def _mark(job: Job) -> None:
                for step in job.steps:
                    if step.name == name:
                        step.state = state
                        if state == "running":
                            step.started_at = moment
                        elif state == "done":
                            step.finished_at = moment

            self._store.update(job_id, _mark)

        try:
            result = work(self._runner(), on_step)
        except Exception:
            log.exception("job %s failed", job_id)

            def _fail(job: Job) -> None:
                job.status = JobStatus.FAILED
                job.result = None
                job.error = {
                    "code": "internal_error",
                    "message": (
                        "the question could not be processed because of a server-side fault, "
                        "not because of the question; it has been logged under this job id"
                    ),
                }
                _close_steps(job)

            self._finished(self._store.update(job_id, _fail))
            return

        def _finish(job: Job) -> None:
            job.result = result.to_json()
            job.error = None
            job.status = (
                JobStatus.NEEDS_CLARIFICATION
                if result.status is TurnStatus.NEEDS_CLARIFICATION
                else JobStatus.DONE
            )
            _close_steps(job)

        self._finished(self._store.update(job_id, _finish))

    def _finished(self, job: Job) -> None:
        if self._on_turn_finished is None:
            return
        try:
            self._on_turn_finished(job)
        except Exception:
            # The user still gets their answer; a failure to *record* it is an
            # operational fault for the logs, not a reason to withhold it.
            log.exception("recording job %s turn %s failed", job.id, job.turns)


def _close_steps(job: Job) -> None:
    """A step the turn never reached is ``skipped``, not left ``pending`` forever -
    e.g. ``compose`` after a refusal, or after a clarification pause. A step
    still ``running`` when the turn ended (a fault mid-step) stays ``running``
    with no finish time, which is what actually happened."""
    for step in job.steps:
        if step.state == "pending":
            step.state = "skipped"
