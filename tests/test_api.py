"""Tests for the FastAPI service skeleton: the job model, health check and error format (P4-01)."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from earth_agent.agent.service import AgentRunner, TurnResult, TurnStatus  # noqa: E402
from earth_agent.api.app import create_app  # noqa: E402
from earth_agent.api.jobs import InMemoryJobStore, Job, JobStatus  # noqa: E402
from earth_agent.api.settings import ApiSettings  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

SURAT = "How much rain fell in Surat district during the 2023 monsoon?"
AURANGABAD = "What was the rainfall in Aurangabad during the 2023 monsoon?"
OUT_OF_SCOPE = "What is the air quality in Delhi today?"


class ScriptedRunner:
    """A stand-in for :class:`AgentRunner` that reports the same steps the real
    graph does and returns a fixed result - for testing the job model alone."""

    def __init__(self, result: TurnResult | None = None, *, error: Exception | None = None):
        self.result = result or TurnResult(
            status=TurnStatus.ANSWERED,
            answer={"prose": "Total rainfall was 1 mm.", "facts": {"value": 1.0}},
        )
        self.error = error
        self.calls: list[tuple] = []
        self.gate: threading.Event | None = None

    def ask(self, question, *, thread_id, today, on_step):
        self.calls.append(("ask", question, thread_id, today))
        return self._run(on_step)

    def resume(self, thread_id, choice, *, on_step):
        self.calls.append(("resume", thread_id, choice))
        return self._run(on_step)

    def _run(self, on_step):
        on_step("decide", "running")
        if self.gate is not None:
            self.gate.wait(timeout=5)
        if self.error is not None:
            raise self.error
        on_step("decide", "done")
        if self.result.status in (TurnStatus.ANSWERED, TurnStatus.CANNOT_ANSWER):
            on_step("compose", "running")
            on_step("compose", "done")
        return self.result


#: For tests about the job model itself, not P4-03's limits (tests/test_limits.py).
_NO_LIMITS = {"submits_per_minute": 10_000, "free_answers_per_month": 10_000}


def _client(mode: str = "inline", runner=None, *, signed_in: bool = True, **settings) -> TestClient:
    """A client on a fresh in-memory database, signed in as a new user by default -
    every job belongs to an account since P4-02."""
    settings.setdefault("database_url", "sqlite://")
    app = create_app(
        ApiSettings(job_execution=mode, environment="test", **settings),
        runner_factory=(lambda: runner) if runner is not None else None,
    )
    client = TestClient(app, raise_server_exceptions=False)
    if signed_in:
        response = client.post(
            "/api/auth/signup",
            json={"email": "tester@example.org", "password": "a long enough passphrase"},
        )
        assert response.status_code == 201, response.text
    return client


def _wait(client: TestClient, job: dict, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while job["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, job
        time.sleep(0.02)
        job = client.get(f"/api/jobs/{job['id']}").json()
    return job


def _ask(client: TestClient, question: str) -> dict:
    response = client.post("/api/jobs", json={"question": question})
    assert response.status_code == 202, response.text
    return _wait(client, response.json())


# --- health -------------------------------------------------------------------------------


class TestHealth:
    def test_health_reports_ok_version_and_mode(self) -> None:
        with _client() as client:
            body = client.get("/api/health").json()
        assert body["status"] == "ok"
        assert body["version"]
        assert body["job_execution"] == "inline"
        assert isinstance(body["store_present"], bool)

    def test_building_the_app_and_serving_health_never_loads_langgraph_or_the_engine(self) -> None:
        """The cold-start promise (and ADR 0010's layering, from the API's side):
        a health check must not pay for LangGraph, DuckDB or the engine. Run in
        a fresh interpreter - this suite has already imported all three."""
        script = (
            "import sys\n"
            "from fastapi.testclient import TestClient\n"
            "from earth_agent.api.app import create_app\n"
            "with TestClient(create_app()) as c:\n"
            "    assert c.get('/api/health').status_code == 200\n"
            "heavy = {'langgraph', 'langchain_core', 'duckdb', 'pyarrow', 'numpy'}\n"
            "print(','.join(sorted(heavy & {m.split('.')[0] for m in sys.modules})))\n"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-c", script],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "", result.stdout


# --- the error format ---------------------------------------------------------------------


class TestErrorFormat:
    def _assert_error(self, response, status: int, code: str) -> dict:
        assert response.status_code == status, response.text
        error = response.json()["error"]
        assert error["code"] == code
        assert error["message"]
        assert error["request_id"] == response.headers["X-Request-ID"]
        return error

    def test_unknown_route_uses_the_error_format(self) -> None:
        with _client() as client:
            self._assert_error(client.get("/api/nothing-here"), 404, "not_found")

    def test_wrong_method_uses_the_error_format(self) -> None:
        with _client() as client:
            self._assert_error(client.delete("/api/jobs"), 405, "method_not_allowed")

    def test_missing_question_is_invalid_request_with_location(self) -> None:
        with _client(runner=ScriptedRunner()) as client:
            error = self._assert_error(client.post("/api/jobs", json={}), 422, "invalid_request")
        assert any(item["loc"][-1] == "question" for item in error["detail"])

    def test_unknown_fields_are_rejected_not_ignored(self) -> None:
        with _client(runner=ScriptedRunner()) as client:
            response = client.post("/api/jobs", json={"question": SURAT, "today": "2030-01-01"})
        self._assert_error(response, 422, "invalid_request")

    def test_blank_question_is_rejected(self) -> None:
        with _client(runner=ScriptedRunner()) as client:
            self._assert_error(
                client.post("/api/jobs", json={"question": "   \n "}), 422, "question_empty"
            )

    def test_overlong_question_is_rejected_with_the_limit_named(self) -> None:
        with _client(runner=ScriptedRunner(), question_max_chars=40) as client:
            error = self._assert_error(
                client.post("/api/jobs", json={"question": "x" * 41}), 422, "question_too_long"
            )
        assert "40" in error["message"]

    @pytest.mark.parametrize("bad", ["rain\x00fall", "rain\x1bfall", "rain\x85fall"])
    def test_control_characters_are_rejected(self, bad: str) -> None:
        with _client(runner=ScriptedRunner()) as client:
            response = client.post("/api/jobs", json={"question": f"{bad} in Surat in 2023"})
        self._assert_error(response, 422, "question_invalid_characters")

    def test_an_unexpected_route_fault_is_internal_error_without_leaking_its_text(self) -> None:
        app = create_app(
            ApiSettings(job_execution="inline", environment="test", database_url="sqlite://")
        )

        @app.get("/api/boom")
        def _boom():
            raise RuntimeError("secret C:/internal/path and a password=hunter2")

        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/boom")
        self._assert_error(response, 500, "internal_error")
        assert "hunter2" not in response.text
        assert "internal/path" not in response.text

    def test_unknown_job_is_job_not_found(self) -> None:
        with _client() as client:
            self._assert_error(client.get("/api/jobs/does-not-exist"), 404, "job_not_found")


# --- the job model, against a scripted runner ---------------------------------------------


class TestJobModel:
    def test_inline_submit_returns_the_finished_job_with_location(self) -> None:
        runner = ScriptedRunner()
        with _client("inline", runner) as client:
            response = client.post("/api/jobs", json={"question": f"  {SURAT}  "})
        assert response.status_code == 202
        job = response.json()
        assert response.headers["Location"].endswith(f"/api/jobs/{job['id']}")
        assert job["status"] == "done"
        assert job["question"] == SURAT  # stripped
        assert job["result"]["status"] == "answered"
        assert job["poll_after_ms"] is None
        # "rewrite" (ADR 0037) runs only for a question the rules could not read,
        # "report" (ADR 0038) only with a local report model configured.
        assert [(s["name"], s["state"]) for s in job["steps"]] == [
            ("decide", "done"),
            ("rewrite", "skipped"),
            ("compose", "done"),
            ("report", "skipped"),
        ]
        assert all((s["duration_ms"] is None) == (s["state"] == "skipped") for s in job["steps"])

    def test_thread_mode_returns_before_the_answer_and_polling_shows_progress(self) -> None:
        runner = ScriptedRunner()
        runner.gate = threading.Event()
        with _client("thread", runner) as client:
            first = client.post("/api/jobs", json={"question": SURAT}).json()
            assert first["status"] in ("queued", "running")
            assert first["poll_after_ms"] > 0
            # While the runner is held, a poll sees the real in-progress step.
            deadline = time.monotonic() + 5
            while True:
                polled = client.get(f"/api/jobs/{first['id']}").json()
                if polled["steps"][0]["state"] == "running":
                    break
                assert time.monotonic() < deadline
                time.sleep(0.01)
            assert polled["status"] == "running"
            assert polled["steps"][1]["state"] == "pending"
            runner.gate.set()
            final = _wait(client, polled)
        assert final["status"] == "done"
        assert final["result"]["status"] == "answered"

    def test_today_is_the_server_utc_date_and_the_job_id_is_the_thread_id(self) -> None:
        runner = ScriptedRunner()
        with _client("inline", runner) as client:
            job = client.post("/api/jobs", json={"question": SURAT}).json()
        kind, question, thread_id, today = runner.calls[0]
        assert (kind, question, thread_id) == ("ask", SURAT, job["id"])
        assert today == dt.datetime.now(dt.UTC).date()
        assert job["today"] == today.isoformat()

    def test_job_ids_are_unguessable_and_unique(self) -> None:
        with _client("inline", ScriptedRunner(), **_NO_LIMITS) as client:
            ids = {
                client.post("/api/jobs", json={"question": SURAT}).json()["id"] for _ in range(50)
            }
        assert len(ids) == 50
        assert all(len(job_id) >= 20 for job_id in ids)

    def test_a_refusal_is_a_finished_job_not_a_failed_one(self) -> None:
        refusal = TurnResult(
            status=TurnStatus.REFUSED,
            reason_code="variable_out_of_scope",
            message="no",
            suggested_alternative="ask about rainfall",
        )
        with _client("inline", ScriptedRunner(refusal)) as client:
            job = client.post("/api/jobs", json={"question": OUT_OF_SCOPE}).json()
        assert job["status"] == "done"
        assert job["error"] is None
        assert job["result"]["status"] == "refused"
        assert job["result"]["suggested_alternative"] == "ask about rainfall"
        assert [s["state"] for s in job["steps"]] == ["done", "skipped", "skipped", "skipped"]

    def test_a_runner_fault_fails_the_job_without_leaking_the_exception(self) -> None:
        runner = ScriptedRunner(error=RuntimeError("db password=hunter2"))
        with _client("inline", runner) as client:
            response = client.post("/api/jobs", json={"question": SURAT})
        job = response.json()
        assert response.status_code == 202
        assert job["status"] == "failed"
        assert job["result"] is None
        assert job["error"]["code"] == "internal_error"
        assert "hunter2" not in response.text
        # The step that was running when it failed is not reported as done.
        assert job["steps"][0]["state"] == "running"
        assert job["steps"][0]["finished_at"] is None

    def test_concurrent_jobs_in_thread_mode_do_not_interfere(self) -> None:
        runner = ScriptedRunner()
        with _client("thread", runner, job_workers=4, **_NO_LIMITS) as client:
            submitted = [
                client.post("/api/jobs", json={"question": f"{SURAT} #{i}"}).json()
                for i in range(12)
            ]
            finished = [_wait(client, job) for job in submitted]
        assert {job["id"] for job in finished} == {job["id"] for job in submitted}
        assert all(job["status"] == "done" for job in finished)
        assert sorted(job["question"] for job in finished) == sorted(
            f"{SURAT} #{i}" for i in range(12)
        )


class TestClarifyEndpointContract:
    def test_clarify_on_a_job_that_is_not_paused_is_a_conflict(self) -> None:
        with _client("inline", ScriptedRunner()) as client:
            job = client.post("/api/jobs", json={"question": SURAT}).json()
            response = client.post(f"/api/jobs/{job['id']}/clarify", json={"choice": 0})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "job_not_awaiting_clarification"

    def test_clarify_on_an_unknown_job_is_not_found(self) -> None:
        with _client("inline", ScriptedRunner()) as client:
            response = client.post("/api/jobs/nope/clarify", json={"choice": 0})
        assert response.status_code == 404

    @pytest.mark.parametrize("choice", [True, "1", 1.5, None])
    def test_a_non_integer_choice_is_rejected_before_reaching_the_graph(self, choice) -> None:
        paused = TurnResult(
            status=TurnStatus.NEEDS_CLARIFICATION,
            clarification={"question": "which?", "options": [{"index": 0}, {"index": 1}]},
        )
        runner = ScriptedRunner(paused)
        with _client("inline", runner) as client:
            job = client.post("/api/jobs", json={"question": AURANGABAD}).json()
            response = client.post(f"/api/jobs/{job['id']}/clarify", json={"choice": choice})
        assert response.status_code == 422
        assert [call[0] for call in runner.calls] == ["ask"]


# --- the in-memory store ------------------------------------------------------------------


class TestInMemoryJobStore:
    def _job(self, job_id: str, status: JobStatus, minute: int) -> Job:
        moment = dt.datetime(2026, 12, 18, 0, minute, tzinfo=dt.UTC)
        return Job(job_id, "q", dt.date(2026, 12, 18), status, moment, moment)

    def test_bounded_and_never_evicts_an_active_job(self) -> None:
        store = InMemoryJobStore(max_jobs=10)
        store.create(self._job("running", JobStatus.RUNNING, 0))
        for minute in range(1, 16):
            store.create(self._job(f"done-{minute}", JobStatus.DONE, minute))
        assert store.get("running") is not None
        assert store.get("done-1") is None  # oldest at-rest job went first
        assert store.get("done-15") is not None

    def test_reads_are_snapshots_not_live_references(self) -> None:
        store = InMemoryJobStore()
        store.create(self._job("a", JobStatus.QUEUED, 0))
        snapshot = store.get("a")
        assert snapshot is not None
        snapshot.status = JobStatus.FAILED
        assert store.get("a").status is JobStatus.QUEUED

    def test_a_failing_update_leaves_the_job_unchanged(self) -> None:
        store = InMemoryJobStore()
        store.create(self._job("a", JobStatus.QUEUED, 0))

        def _broken(job: Job) -> None:
            job.status = JobStatus.DONE
            raise ValueError("abort")

        with pytest.raises(ValueError):
            store.update("a", _broken)
        assert store.get("a").status is JobStatus.QUEUED


# --- against the real graph ---------------------------------------------------------------


class TestRealGraphWithoutTheStore:
    """Refusals and clarification pauses are decided before any data is read,
    so these run everywhere, CI included."""

    def test_out_of_scope_variable_is_refused_with_an_alternative(self) -> None:
        with _client("inline") as client:
            job = _ask(client, OUT_OF_SCOPE)
        assert job["status"] == "done"
        assert job["result"]["status"] == "refused"
        assert job["result"]["reason_code"] == "variable_out_of_scope"
        assert job["result"]["suggested_alternative"]
        assert job["result"]["answer"] is None

    def test_an_ambiguous_district_pauses_with_the_real_candidates(self) -> None:
        with _client("inline") as client:
            job = _ask(client, AURANGABAD)
        assert job["status"] == "needs_clarification"
        clarification = job["result"]["clarification"]
        labels = [option["label"] for option in clarification["options"]]
        assert any("Bihar" in label for label in labels)
        assert any("Maharashtra" in label for label in labels)
        assert [s["state"] for s in job["steps"]] == ["waiting", "skipped", "skipped", "skipped"]
        assert job["poll_after_ms"] is None

    def test_resuming_with_an_option_never_offered_refuses_and_never_guesses(self) -> None:
        with _client("inline") as client:
            job = _ask(client, AURANGABAD)
            resumed = client.post(f"/api/jobs/{job['id']}/clarify", json={"choice": 99})
            assert resumed.status_code == 202
            final = _wait(client, resumed.json())
        assert final["status"] == "done"
        assert final["turns"] == 2
        assert final["result"]["status"] == "refused"
        assert final["result"]["reason_code"] == "clarification_invalid_choice"
        assert final["result"]["answer"] is None


@pytest.mark.store
class TestRealGraphWithTheStore:
    def test_an_answer_through_the_api_is_exactly_what_compose_produced(self) -> None:
        """ADR 0010 from the API's side: the HTTP layer adds no numeric path.
        Every number, sentence and chart point a client receives is the one
        compose() produced (and the number guard passed), byte for byte."""
        from earth_agent.agent.compose import compose
        from earth_agent.agent.refuse import decide

        with _client("inline") as client:
            job = _ask(client, SURAT)
        answer = job["result"]["answer"]
        direct = compose(decide(SURAT, today=dt.date.fromisoformat(job["today"])))

        assert job["result"]["status"] == "answered"
        assert answer["prose"] == direct.prose
        assert answer["facts"] == direct.facts
        assert answer["facts"]["value"] == 1333.26  # G01's independently verified value
        assert answer["caveats"] == list(direct.caveats)
        assert answer["limitation_texts"] == list(direct.limitation_texts)
        assert answer["chart_data"] == [
            {"date": point.date.isoformat(), "value": point.value} for point in direct.chart_data
        ]
        assert answer["map_data"] == direct.map_data
        assert answer["provenance"]["doi"] == direct.provenance.doi
        assert answer["provenance"]["citable"] == direct.provenance.citable
        assert answer["provenance"]["bibtex"] == direct.provenance.bibtex

    def test_every_rainfall_answer_states_the_utc_day(self) -> None:
        with _client("inline") as client:
            job = _ask(client, SURAT)
        assert any("UTC day" in text for text in job["result"]["answer"]["limitation_texts"])

    def test_the_whole_job_is_plain_json(self) -> None:
        with _client("inline") as client:
            job = _ask(client, SURAT)
        assert json.loads(json.dumps(job, allow_nan=False)) == job

    def test_a_clarification_resumes_on_the_same_thread_to_a_real_answer(self) -> None:
        with _client("thread") as client:
            job = _ask(client, AURANGABAD)
            index = next(
                option["index"]
                for option in job["result"]["clarification"]["options"]
                if "Maharashtra" in option["label"]
            )
            resumed = client.post(f"/api/jobs/{job['id']}/clarify", json={"choice": index})
            final = _wait(client, resumed.json())
            again = client.post(f"/api/jobs/{job['id']}/clarify", json={"choice": index})
        assert final["status"] == "done"
        assert final["result"]["status"] == "answered"
        assert "Maharashtra" in final["result"]["answer"]["prose"]
        assert [s["state"] for s in final["steps"]] == ["done", "skipped", "done", "skipped"]
        assert again.status_code == 409


class TestCannotAnswerIsDistinctFromRefused:
    def test_a_withheld_number_reports_cannot_answer(self, monkeypatch) -> None:
        """compose() withholding a number (here forced) relabels the graph's
        outcome "refuse" (ADR 0029); the runner must still tell it apart from a
        refusal decided before any data was read, as the CLI's exit codes do."""
        from langgraph.checkpoint.memory import InMemorySaver

        import earth_agent.agent.orchestrate as orchestrate
        from earth_agent.agent.compose import Answer
        from earth_agent.agent.refuse import Decision, Outcome

        monkeypatch.setattr(
            orchestrate,
            "decide",
            lambda question, today=None: Decision(
                Outcome.ALLOW, spec=_a_real_spec(), caveat_codes=()
            ),
        )
        monkeypatch.setattr(
            orchestrate,
            "compose",
            lambda decision: Answer(
                ok=False, reason_code="baseline_incomplete", message="not backfilled yet"
            ),
        )
        result = AgentRunner(InMemorySaver()).ask(
            SURAT, thread_id="withheld", today=dt.date(2026, 12, 17)
        )
        assert result.status is TurnStatus.CANNOT_ANSWER
        assert result.reason_code == "baseline_incomplete"
        assert result.answer is None


def _a_real_spec():
    from earth_agent.agent.refuse import Outcome, decide

    decision = decide(SURAT, today=dt.date(2026, 12, 17))
    assert decision.outcome is Outcome.ALLOW
    return decision.spec


class TestCheckpointerUrls:
    def test_an_unknown_scheme_is_refused_not_guessed(self) -> None:
        from earth_agent.agent.service import open_checkpointer

        with (
            pytest.raises(ValueError, match="unsupported checkpoint url"),
            open_checkpointer("mysql://x"),
        ):
            pass

    def test_a_postgres_url_builds_a_checked_pool_and_sets_up_the_tables(self, monkeypatch) -> None:
        """No Postgres in CI: the pool and saver are replaced, and the test checks
        what open_checkpointer asks of them - a connection check (Neon drops
        idle connections), no prepared statements (PgBouncer), setup() once,
        and the pool closed on exit."""
        import langgraph.checkpoint.postgres as pg
        import psycopg_pool

        from earth_agent.agent.service import open_checkpointer

        seen: dict = {}

        class FakePool:
            check_connection = staticmethod(lambda conn: None)

            def __init__(self, conninfo, **kwargs):
                seen["conninfo"], seen["kwargs"] = conninfo, kwargs

            def close(self):
                seen["closed"] = True

        class FakeSaver:
            def __init__(self, pool):
                seen["pool"] = pool

            def setup(self):
                seen["setup"] = seen.get("setup", 0) + 1

        monkeypatch.setattr(psycopg_pool, "ConnectionPool", FakePool)
        monkeypatch.setattr(pg, "PostgresSaver", FakeSaver)
        with open_checkpointer("postgres://u:p@host/db?sslmode=require") as saver:
            assert isinstance(saver, FakeSaver)
        assert seen["conninfo"] == "postgresql://u:p@host/db?sslmode=require"
        assert seen["kwargs"]["kwargs"]["prepare_threshold"] is None
        assert seen["kwargs"]["kwargs"]["autocommit"] is True
        assert seen["kwargs"]["check"] is FakePool.check_connection
        assert seen["setup"] == 1
        assert seen["closed"] is True
