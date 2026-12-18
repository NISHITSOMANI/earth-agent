"""Tests for durable jobs, stored answers, history and the audit log (P4-04)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from sqlalchemy import select

from earth_agent import __version__
from earth_agent.agent.service import TurnResult, TurnStatus
from earth_agent.api.app import create_app
from earth_agent.api.db import answers, audit_log
from earth_agent.api.jobs import Job, JobStatus, StepRecord, job_from_document, job_to_document
from earth_agent.api.settings import ApiSettings

PROVENANCE = {
    "short_name": "GPM_3IMERGDL",
    "collection_version": "07",
    "doi": "10.5067/GPM/IMERGDL/DAY/07",
    "run": "late",
    "version_tokens": ["V07B"],
    "data_cutoff": "2026-12-14",
    "boundary_vintage": "LGD 2024",
    "bibtex": "@misc{...}",
}

ANSWERED = TurnResult(
    status=TurnStatus.ANSWERED,
    answer={"prose": "Total rainfall was 1 mm.", "facts": {"value": 1.0}, "provenance": PROVENANCE},
    spec={"variable": "precipitation"},
)
REFUSED = TurnResult(
    status=TurnStatus.REFUSED,
    reason_code="variable_out_of_scope",
    message="air quality is not something this product measures",
    suggested_alternative="ask about rainfall",
)
PAUSED = TurnResult(
    status=TurnStatus.NEEDS_CLARIFICATION,
    reason_code="ambiguous_region",
    message="which Aurangabad?",
    clarification={"question": "which Aurangabad?", "options": [{"index": 0}, {"index": 1}]},
)


class Runner:
    """Scripted: the first ask() returns ``first``, any resume() returns ``ANSWERED``."""

    def __init__(self, first: TurnResult = ANSWERED, error: Exception | None = None):
        self.first = first
        self.error = error

    def _steps(self, on_step, compose: bool) -> None:
        on_step("decide", "running")
        on_step("decide", "done")
        if compose:
            on_step("compose", "running")
            on_step("compose", "done")

    def ask(self, question, *, thread_id, today, on_step):
        if self.error is not None:
            on_step("decide", "running")
            raise self.error
        self._steps(on_step, self.first.status is TurnStatus.ANSWERED)
        return self.first

    def resume(self, thread_id, choice, *, on_step):
        self._steps(on_step, True)
        return ANSWERED


def _app(runner: Runner, database_url: str = "sqlite://"):
    return create_app(
        ApiSettings(job_execution="inline", environment="test", database_url=database_url),
        runner_factory=lambda: runner,
    )


def _signed_in(app, email: str = "owner@example.org") -> TestClient:
    client = TestClient(app, raise_server_exceptions=False)
    assert (
        client.post(
            "/api/auth/signup", json={"email": email, "password": "a long enough passphrase"}
        ).status_code
        == 201
    )
    return client


def _rows(app, table):
    with app.state.db.begin() as connection:
        return connection.execute(
            select(table).order_by(table.c[table.primary_key.columns.keys()[0]])
        ).all()


class TestJobDocuments:
    def test_a_job_round_trips_through_its_stored_document(self) -> None:
        moment = dt.datetime(2026, 12, 18, 4, 0, 0, 123456, tzinfo=dt.UTC)
        job = Job(
            id="abc",
            question="rain?",
            today=dt.date(2026, 12, 18),
            status=JobStatus.NEEDS_CLARIFICATION,
            created_at=moment,
            updated_at=moment,
            steps=[
                StepRecord("decide", "Reading", "waiting", moment, None),
                StepRecord("compose", "Computing", "skipped"),
            ],
            result=PAUSED.to_json(),
            turns=1,
            owner_id="u1",
        )
        assert job_from_document(job_to_document(job)) == job


class TestAnswersAreRecorded:
    def test_an_answer_is_saved_with_inputs_outputs_versions_and_timings(self, monkeypatch) -> None:
        monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "deadbeef")
        app = _app(Runner())
        client = _signed_in(app)
        job = client.post("/api/jobs", json={"question": "Rain in Surat in 2023?"}).json()
        assert job["answer_id"] == f"{job['id']}.1"
        (row,) = _rows(app, answers)
        me = client.get("/api/auth/me").json()["user"]

        # inputs
        assert row.question == "Rain in Surat in 2023?"
        assert row.today == job["today"]
        assert row.owner_id == me["id"]
        # outputs - exactly what the client received
        assert row.status == "answered"
        assert row.result == job["result"]
        # versions - the code's and the data's
        assert row.versions["earth_agent"] == __version__
        assert row.versions["commit"] == "deadbeef"
        assert row.versions["dataset"]["doi"] == PROVENANCE["doi"]
        assert row.versions["dataset"]["version_tokens"] == ["V07B"]
        assert row.versions["dataset"]["data_cutoff"] == "2026-12-14"
        # timings
        assert set(row.timings["steps_ms"]) == {"decide", "rewrite", "compose", "report"}
        assert row.timings["steps_ms"]["rewrite"] is None  # skipped: no duration to report
        assert row.timings["steps_ms"]["report"] is None
        assert row.timings["total_ms"] is not None
        assert row.timings["queued_ms"] is not None

    def test_a_refusal_is_recorded_too_with_its_reason(self) -> None:
        app = _app(Runner(REFUSED))
        _signed_in(app).post("/api/jobs", json={"question": "air quality in Delhi?"})
        (row,) = _rows(app, answers)
        assert (row.status, row.reason_code) == ("refused", "variable_out_of_scope")
        assert "dataset" not in row.versions  # nothing was read, so no dataset to name

    def test_each_turn_of_a_clarified_job_is_its_own_record(self) -> None:
        app = _app(Runner(PAUSED))
        client = _signed_in(app)
        job = client.post("/api/jobs", json={"question": "rain in Aurangabad in 2023"}).json()
        resumed = client.post(f"/api/jobs/{job['id']}/clarify", json={"choice": 1}).json()
        rows = _rows(app, answers)
        assert [(r.id, r.turn, r.status) for r in rows] == [
            (f"{job['id']}.1", 1, "needs_clarification"),
            (f"{job['id']}.2", 2, "answered"),
        ]
        assert resumed["answer_id"] == f"{job['id']}.2"

    def test_a_failed_turn_stores_no_answer_but_is_audited(self) -> None:
        app = _app(Runner(error=RuntimeError("boom")))
        job = _signed_in(app).post("/api/jobs", json={"question": "rain?"}).json()
        assert job["status"] == "failed"
        assert job["answer_id"] is None
        assert _rows(app, answers) == []
        events = {(r.event, r.subject_id) for r in _rows(app, audit_log)}
        assert ("job.failed", f"{job['id']}.1") in events

    def test_the_audit_log_records_submission_and_completion(self) -> None:
        app = _app(Runner())
        job = _signed_in(app).post("/api/jobs", json={"question": "rain?"}).json()
        events = [r.event for r in _rows(app, audit_log)]
        assert events == ["user.signup", "job.submitted", "job.finished"]
        finished = _rows(app, audit_log)[-1]
        assert finished.subject_id == f"{job['id']}.1"
        assert finished.detail == {"status": "answered", "reason_code": ""}


class TestDurability:
    def test_a_job_submitted_through_one_process_is_readable_through_another(
        self, tmp_path: Path
    ) -> None:
        """The serverless case: submit and poll may land on different instances,
        which share nothing but the database."""
        url = f"sqlite:///{(tmp_path / 'api.sqlite3').as_posix()}"
        first = _signed_in(_app(Runner(), url))
        job = first.post("/api/jobs", json={"question": "rain?"}).json()

        second = TestClient(_app(Runner(), url))
        second.cookies.update(first.cookies)
        polled = second.get(f"/api/jobs/{job['id']}")
        assert polled.status_code == 200
        assert polled.json()["result"] == job["result"]
        assert second.get("/api/answers").json()["answers"][0]["id"] == job["answer_id"]


class TestHistory:
    def test_history_lists_only_my_answers_newest_first(self) -> None:
        app = _app(Runner())
        alice = _signed_in(app, "alice@example.org")
        bob = _signed_in(app, "bob@example.org")
        first = alice.post("/api/jobs", json={"question": "first"}).json()
        second = alice.post("/api/jobs", json={"question": "second"}).json()
        bob.post("/api/jobs", json={"question": "bob's"})

        history = alice.get("/api/answers").json()["answers"]
        assert [a["id"] for a in history] == [second["answer_id"], first["answer_id"]]
        assert history[0]["headline"] == "Total rainfall was 1 mm."
        assert history[0]["shared"] is False
        assert len(bob.get("/api/answers").json()["answers"]) == 1

    def test_a_stored_answer_is_returned_in_full_to_its_owner_only(self) -> None:
        app = _app(Runner())
        alice = _signed_in(app, "alice@example.org")
        bob = _signed_in(app, "bob@example.org")
        job = alice.post("/api/jobs", json={"question": "rain?"}).json()

        mine = alice.get(f"/api/answers/{job['answer_id']}").json()
        assert mine["result"] == job["result"]
        assert mine["versions"]["earth_agent"] == __version__
        assert "steps_ms" in mine["timings"]

        theirs = bob.get(f"/api/answers/{job['answer_id']}")
        assert theirs.status_code == 404
        assert theirs.json()["error"]["code"] == "answer_not_found"

    def test_history_requires_a_session(self) -> None:
        response = TestClient(_app(Runner())).get("/api/answers")
        assert response.status_code == 401
