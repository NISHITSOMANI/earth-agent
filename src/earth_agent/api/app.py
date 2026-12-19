"""The FastAPI application (task P4-01).

Build it with :func:`create_app`; nothing is constructed at import time, so
importing this module costs no agent, engine or LangGraph imports - the graph
is built on the first submitted job, not on the first health check. Run
locally with::

    uvicorn --factory earth_agent.api.app:create_app --reload

Routes, all under ``/api`` so the web app and the API can share one origin:

* ``GET  /api/health`` - liveness, cheap by design (see :func:`health`).
* ``POST /api/jobs`` - submit a question; returns the job (202).
* ``GET  /api/jobs/{id}`` - poll a job.
* ``POST /api/jobs/{id}/clarify`` - answer a pending clarification (202).

Errors use one format everywhere (:mod:`earth_agent.api.errors`). A refusal is
not an error: it is a finished job whose result says ``refused``.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import re
import threading
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy.exc import IntegrityError

from earth_agent import __version__
from earth_agent.agent.service import (
    AgentRunner,
    default_reporter,
    default_rewriter,
    freshness_summary,
    open_checkpointer,
    store_present,
)
from earth_agent.api import answers, auth, explore
from earth_agent.api.auth import CurrentUser, User
from earth_agent.api.db import Database
from earth_agent.api.errors import ApiError, install_error_handling
from earth_agent.api.jobs import Job, JobConflict, JobService, RunnerLike
from earth_agent.api.limits import check_capacity, check_quota, check_submit_rate
from earth_agent.api.security import install_request_guards
from earth_agent.api.settings import ApiSettings
from earth_agent.api.storage import SqlJobStore, answer_id_for, record_answer

__all__ = ["create_app"]

#: C0/C1 control characters other than ordinary whitespace. A question is
#: typed text; anything here is either a paste accident or an attempt to smuggle
#: invisible characters into a string that may later be echoed or logged.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: A hard ceiling here; the configured (smaller) limit is checked in the
    #: route, so it can be changed without changing the schema.
    question: str = Field(min_length=1, max_length=5000)
    #: Idempotency key (P4-12). A client retrying a submit whose response it
    #: never saw - a cold start, a gateway timeout - sends the same key, and
    #: gets the job the first attempt created instead of a second one that
    #: would cost a second answer from the quota.
    client_request_id: str | None = Field(default=None, min_length=8, max_length=64)


class ClarifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Strict: JSON ``true`` must not arrive as ``1``. The graph rejects a bool
    #: too (ADR 0029), but a malformed request should fail as one, here.
    choice: StrictInt


class _LazyRunner:
    """Builds the agent runner - and with it LangGraph and the engine - on first
    use, once, under a lock. Health checks never pay for it."""

    def __init__(
        self,
        checkpoint_url: str,
        factory: Callable[[], RunnerLike] | None,
        stack: contextlib.ExitStack,
    ) -> None:
        self._checkpoint_url = checkpoint_url
        self._factory = factory
        self._stack = stack
        self._runner: RunnerLike | None = None
        self._lock = threading.Lock()

    def __call__(self) -> RunnerLike:
        with self._lock:
            if self._runner is None:
                if self._factory is not None:
                    self._runner = self._factory()
                else:
                    saver = self._stack.enter_context(open_checkpointer(self._checkpoint_url))
                    self._runner = AgentRunner(
                        saver, rewriter=default_rewriter(), reporter=default_reporter()
                    )
            return self._runner


def _jobs(request: Request) -> JobService:
    return request.app.state.jobs


def _job_json(job: Job) -> dict[str, Any]:
    # answer_id: where this turn is stored, for history and sharing (P4-04, P4-11).
    return {**job.to_json(), "answer_id": answer_id_for(job)}


def _job_or_404(request: Request, job_id: str, user: User):
    job = _jobs(request).get(job_id)
    # Someone else's job is "not found", never "forbidden": a different answer
    # would confirm that the id exists.
    if job is None or job.owner_id != user.id:
        raise ApiError(404, "job_not_found", "no job with this id exists (or it has expired)")
    return job


router = APIRouter()


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    """Liveness. Deliberately cheap: no database, no graph, no store read beyond
    a file-existence check - a status page or a cold-start probe must get an
    answer even when everything heavier is still loading."""
    settings: ApiSettings = request.app.state.settings
    started_at: dt.datetime = request.app.state.started_at
    return {
        "status": "ok",
        "service": "earth-agent",
        "version": __version__,
        "environment": settings.environment,
        "job_execution": settings.job_execution,
        "started_at": started_at.isoformat().replace("+00:00", "Z"),
        "uptime_s": round((dt.datetime.now(dt.UTC) - started_at).total_seconds(), 3),
        "store_present": store_present(),
    }


@router.get("/status")
def status(request: Request) -> dict[str, Any]:
    """The public status page's data (P4-12): liveness plus how current the data
    is, as the freshness monitor last recorded it. Still cheap - two small JSON
    files - and never touches the database, so it answers while that sleeps."""
    return {**health(request), "data": freshness_summary()}


def _accepted(request: Request, job) -> JSONResponse:
    return JSONResponse(
        _job_json(job),
        status_code=202,
        headers={"Location": str(request.url_for("get_job", job_id=job.id))},
    )


@router.post("/jobs", status_code=202)
def submit_job(request: Request, body: AskRequest, user: CurrentUser) -> JSONResponse:
    settings: ApiSettings = request.app.state.settings
    question = body.question.strip()
    if not question:
        raise ApiError(422, "question_empty", "the question is empty")
    if len(question) > settings.question_max_chars:
        raise ApiError(
            422,
            "question_too_long",
            f"questions are limited to {settings.question_max_chars} characters; "
            "ask about one place, one variable and one period at a time",
        )
    if _CONTROL_CHARS.search(question):
        raise ApiError(
            422, "question_invalid_characters", "the question contains control characters"
        )
    if body.client_request_id is not None:
        earlier = _jobs(request).find_submission(user.id, body.client_request_id)
        if earlier is not None:
            if earlier.question != question:
                raise ApiError(
                    409,
                    "client_request_id_reused",
                    "this request id was already used for a different question",
                )
            return _accepted(request, earlier)
    db = request.app.state.db
    # Cheapest and most global first: a service at capacity says so before
    # anyone is told they have personally hit a limit.
    check_capacity(db, settings)
    check_submit_rate(db, settings, user.id)
    check_quota(db, settings, user.id)
    try:
        job = _jobs(request).submit(
            question, owner_id=user.id, client_request_id=body.client_request_id
        )
    except IntegrityError:
        # Two copies of one retried submit raced; the other one won.
        earlier = _jobs(request).find_submission(user.id, body.client_request_id or "")
        if earlier is None:
            raise
        return _accepted(request, earlier)
    return _accepted(request, job)


@router.get("/jobs/{job_id}", name="get_job")
def get_job(request: Request, job_id: str, user: CurrentUser) -> dict[str, Any]:
    return _job_json(_job_or_404(request, job_id, user))


@router.post("/jobs/{job_id}/clarify", status_code=202)
def clarify_job(
    request: Request, job_id: str, body: ClarifyRequest, user: CurrentUser
) -> JSONResponse:
    _job_or_404(request, job_id, user)
    # Resuming can produce an answer, so it is subject to the quota too.
    check_quota(request.app.state.db, request.app.state.settings, user.id)
    try:
        job = _jobs(request).clarify(job_id, body.choice)
    except KeyError:
        raise ApiError(
            404, "job_not_found", "no job with this id exists (or it has expired)"
        ) from None
    except JobConflict as conflict:
        raise ApiError(409, "job_not_awaiting_clarification", str(conflict)) from None
    return _accepted(request, job)


def create_app(
    settings: ApiSettings | None = None,
    *,
    runner_factory: Callable[[], RunnerLike] | None = None,
) -> FastAPI:
    """Build the application.

    ``runner_factory`` replaces the real agent runner (tests use a scripted
    one); by default the runner is built lazily from ``settings.checkpoint_url``.
    """
    settings = settings or ApiSettings()
    stack = contextlib.ExitStack()
    executor = (
        ThreadPoolExecutor(max_workers=settings.job_workers, thread_name_prefix="earth-agent-job")
        if settings.job_execution == "thread"
        else None
    )
    db = Database(settings.database_url)
    jobs = JobService(
        SqlJobStore(db),
        _LazyRunner(settings.checkpoint_url, runner_factory, stack),
        executor=executor,
        on_turn_finished=lambda job: record_answer(db, job),
    )

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if executor is not None:
                executor.shutdown(wait=False, cancel_futures=True)
            stack.close()

    app = FastAPI(
        title="earth-agent API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.jobs = jobs
    app.state.db = db
    app.state.started_at = dt.datetime.now(dt.UTC)

    # Guards first, so the request-id middleware (added second) is outermost and
    # every response - a guard's rejection included - carries a request id.
    install_request_guards(app, settings)
    install_error_handling(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        allow_credentials=True,
        expose_headers=["X-Request-ID", "Location"],
    )
    app.include_router(router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(answers.router, prefix="/api")
    app.include_router(explore.router, prefix="/api")
    return app
