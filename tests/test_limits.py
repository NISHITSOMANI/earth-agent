"""Tests for quotas, rate limits and the global ceiling (P4-03, ADR 0034).

The plan's acceptance criterion is the first test: the 21st answer in a month
is blocked, with a clear message.
"""

from __future__ import annotations

import datetime as dt
import threading

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import insert, select

from earth_agent.agent.service import TurnResult, TurnStatus
from earth_agent.api import limits
from earth_agent.api.app import create_app
from earth_agent.api.db import audit_log, rate_events
from earth_agent.api.settings import ApiSettings

PASSWORD = "a long enough passphrase"

ANSWERED = TurnResult(
    status=TurnStatus.ANSWERED, answer={"prose": "1 mm.", "facts": {"value": 1.0}}
)
REFUSED = TurnResult(status=TurnStatus.REFUSED, reason_code="variable_out_of_scope", message="no")
WITHHELD = TurnResult(status=TurnStatus.CANNOT_ANSWER, reason_code="baseline_incomplete")
PAUSED = TurnResult(
    status=TurnStatus.NEEDS_CLARIFICATION,
    clarification={"question": "which?", "options": [{"index": 0}, {"index": 1}]},
)


class Runner:
    def __init__(self, result: TurnResult = ANSWERED):
        self.result = result
        self.asks = 0
        self.gate: threading.Event | None = None

    def ask(self, question, *, thread_id, today, on_step):
        self.asks += 1
        on_step("decide", "running")
        if self.gate is not None:
            self.gate.wait(timeout=5)
        on_step("decide", "done")
        return self.result

    def resume(self, thread_id, choice, *, on_step):
        return ANSWERED


def _app(runner: Runner, mode: str = "inline", **settings):
    settings.setdefault("submits_per_minute", 1000)
    settings.setdefault("submits_per_day", 1000)
    return create_app(
        ApiSettings(job_execution=mode, environment="test", database_url="sqlite://", **settings),
        runner_factory=lambda: runner,
    )


def _signed_in(app, email: str = "user@example.org") -> TestClient:
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post("/api/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return client


def _ask(client: TestClient, question: str = "rain in Surat in 2023?"):
    return client.post("/api/jobs", json={"question": question})


def _events(app) -> list[str]:
    with app.state.db.begin() as connection:
        return [row.event for row in connection.execute(select(audit_log)).all()]


class TestMonthlyQuota:
    def test_the_21st_answer_in_a_month_is_blocked_with_a_clear_message(self) -> None:
        runner = Runner()
        app = _app(runner)
        client = _signed_in(app)
        for n in range(20):
            response = _ask(client, f"question {n}")
            assert response.status_code == 202, (n, response.text)
            assert response.json()["result"]["status"] == "answered"

        blocked = _ask(client, "question 21")

        assert blocked.status_code == 429
        error = blocked.json()["error"]
        assert error["code"] == "quota_exceeded"
        message = error["message"]
        assert "20 answers" in message
        assert "resets on" in message
        assert "Refusals and clarifying questions never count" in message
        assert error["detail"]["remaining"] == 0
        assert int(blocked.headers["Retry-After"]) > 0
        assert runner.asks == 20  # the 21st never reached the agent
        assert "quota.blocked" in _events(app)

    def test_me_reports_the_quota(self) -> None:
        app = _app(Runner())
        client = _signed_in(app)
        _ask(client)
        quota = client.get("/api/auth/me").json()["quota"]
        assert quota["limit"] == 20
        assert quota["used"] == 1
        assert quota["remaining"] == 19
        _start, end = limits.month_window(dt.datetime.now(dt.UTC))
        assert quota["resets_at"] == end.isoformat().replace("+00:00", "Z")

    @pytest.mark.parametrize("result", [REFUSED, WITHHELD, PAUSED], ids=lambda r: r.status.value)
    def test_turns_that_give_no_number_never_count(self, result: TurnResult) -> None:
        app = _app(Runner(result), free_answers_per_month=2)
        client = _signed_in(app)
        for n in range(5):
            assert _ask(client, f"q{n}").status_code == 202
        assert client.get("/api/auth/me").json()["quota"]["used"] == 0

    def test_jobs_still_in_flight_count_so_parallel_submissions_cannot_overshoot(self) -> None:
        runner = Runner()
        runner.gate = threading.Event()
        app = _app(runner, mode="thread", free_answers_per_month=2)
        client = _signed_in(app)
        try:
            assert _ask(client, "a").status_code == 202
            assert _ask(client, "b").status_code == 202
            third = _ask(client, "c")
            assert third.status_code == 429
            assert third.json()["error"]["code"] == "quota_exceeded"
        finally:
            runner.gate.set()

    def test_resuming_a_clarification_is_subject_to_the_quota(self) -> None:
        app = _app(Runner(PAUSED), free_answers_per_month=1)
        client = _signed_in(app)
        paused = _ask(client, "rain in Aurangabad?").json()
        # Use up the allowance with a resumed answer on another job...
        other = _ask(client, "rain in Aurangabad again?").json()
        assert (
            client.post(f"/api/jobs/{other['id']}/clarify", json={"choice": 0}).status_code == 202
        )
        # ...so this resume would be the second answer of the month.
        response = client.post(f"/api/jobs/{paused['id']}/clarify", json={"choice": 0})
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "quota_exceeded"

    def test_the_allowance_resets_with_the_utc_month(self, monkeypatch) -> None:
        app = _app(Runner(), free_answers_per_month=1)
        client = _signed_in(app)
        assert _ask(client).status_code == 202
        assert _ask(client).status_code == 429
        _, next_month = limits.month_window(dt.datetime.now(dt.UTC))
        monkeypatch.setattr(limits, "_now", lambda: next_month + dt.timedelta(hours=1))
        assert client.get("/api/auth/me").json()["quota"]["used"] == 0

    def test_month_window_handles_december(self) -> None:
        start, end = limits.month_window(dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.UTC))
        assert start == dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
        assert end == dt.datetime(2027, 1, 1, tzinfo=dt.UTC)


class TestUnlimitedAnswers:
    """ADR 0044: by the owner's decision every user may ask as many questions as
    they like. tests/conftest.py pins a cap of 20 so the quota tests above keep
    testing the cap; these pass 0, the product's default, explicitly."""

    def test_the_product_default_is_unlimited(self, monkeypatch) -> None:
        monkeypatch.delenv("EARTH_AGENT_API_FREE_ANSWERS_PER_MONTH", raising=False)
        assert ApiSettings(_env_file=None).free_answers_per_month == 0

    def test_with_no_cap_a_user_is_never_stopped_by_a_quota(self) -> None:
        runner = Runner()
        app = _app(runner, free_answers_per_month=0)
        client = _signed_in(app)
        for n in range(25):
            assert _ask(client, f"q{n}").status_code == 202
        assert runner.asks == 25
        assert "quota.blocked" not in _events(app)

    def test_me_says_unlimited_instead_of_a_count(self) -> None:
        app = _app(Runner(), free_answers_per_month=0)
        client = _signed_in(app)
        _ask(client)
        quota = client.get("/api/auth/me").json()["quota"]
        assert quota["unlimited"] is True
        assert quota["limit"] is None and quota["remaining"] is None
        assert quota["used"] == 1

    def test_a_cap_still_works_when_one_is_set(self) -> None:
        app = _app(Runner(), free_answers_per_month=1)
        client = _signed_in(app)
        assert _ask(client).status_code == 202
        assert _ask(client).status_code == 429
        assert client.get("/api/auth/me").json()["quota"]["unlimited"] is False


class TestRateLimits:
    def test_too_many_submissions_in_a_minute_are_rate_limited(self) -> None:
        app = _app(Runner(REFUSED), submits_per_minute=3)
        client = _signed_in(app)
        for n in range(3):
            assert _ask(client, f"q{n}").status_code == 202
        limited = _ask(client, "q4")
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert limited.headers["Retry-After"] == "60"
        assert "rate.limited" in _events(app)

    def test_repeated_failed_logins_lock_the_email_even_with_the_right_password(self) -> None:
        app = _app(Runner(), login_failures_per_email=3)
        _signed_in(app, "victim@example.org")
        attacker = TestClient(app)
        for _ in range(3):
            wrong = attacker.post(
                "/api/auth/login", json={"email": "victim@example.org", "password": "guess guess!"}
            )
            assert wrong.status_code == 401
        right = attacker.post(
            "/api/auth/login", json={"email": "victim@example.org", "password": PASSWORD}
        )
        assert right.status_code == 429
        assert right.json()["error"]["code"] == "rate_limited"

    def test_failed_logins_from_one_client_are_limited_across_emails(self) -> None:
        app = _app(Runner(), login_failures_per_client=2)
        client = TestClient(app)
        for n in range(2):
            client.post(
                "/api/auth/login", json={"email": f"x{n}@example.org", "password": "nope nope"}
            )
        response = client.post(
            "/api/auth/login", json={"email": "fresh@example.org", "password": "nope nope"}
        )
        assert response.status_code == 429

    def test_signups_from_one_client_are_limited(self) -> None:
        app = _app(Runner(), signups_per_client_per_hour=2)
        client = TestClient(app)
        codes = [
            client.post(
                "/api/auth/signup", json={"email": f"u{n}@example.org", "password": PASSWORD}
            ).status_code
            for n in range(3)
        ]
        assert codes == [201, 201, 429]

    def test_no_raw_address_or_email_is_ever_stored_in_a_rate_key(self) -> None:
        app = _app(Runner())
        client = TestClient(app)
        client.post("/api/auth/login", json={"email": "who@example.org", "password": "nope nope"})
        with app.state.db.begin() as connection:
            keys = [row.key for row in connection.execute(select(rate_events)).all()]
        assert keys
        assert not any("who@example.org" in key or "testclient" in key for key in keys)

    def test_proxy_headers_are_only_trusted_when_configured(self) -> None:
        class _Req:
            def __init__(self, headers):
                self.headers = headers
                self.client = type("C", (), {"host": "10.0.0.1"})()

        forged = _Req({"x-real-ip": "1.2.3.4"})
        untrusting = ApiSettings(secret_key="k", trust_proxy_headers=False)
        trusting = ApiSettings(secret_key="k", trust_proxy_headers=True)
        direct = _Req({})
        assert limits.client_key(forged, untrusting) == limits.client_key(direct, untrusting)
        assert limits.client_key(forged, trusting) != limits.client_key(direct, trusting)

    def test_old_rate_events_are_pruned(self) -> None:
        app = _app(Runner())
        db = app.state.db
        with db.begin() as connection:
            connection.execute(
                insert(rate_events).values(
                    key="old", at=dt.datetime.now(dt.UTC) - dt.timedelta(days=2)
                )
            )
        limits.note_event(db, "new")
        with db.begin() as connection:
            keys = {row.key for row in connection.execute(select(rate_events)).all()}
        assert keys == {"new"}


class TestGlobalCeiling:
    def test_the_daily_job_ceiling_declines_new_work_for_everyone(self) -> None:
        app = _app(Runner(REFUSED), global_jobs_per_day=2)
        alice = _signed_in(app, "alice@example.org")
        bob = _signed_in(app, "bob@example.org")
        assert _ask(alice).status_code == 202
        assert _ask(alice).status_code == 202
        response = _ask(bob)
        assert response.status_code == 503
        error = response.json()["error"]
        assert error["code"] == "at_capacity"
        assert "Nothing is wrong with your account" in error["message"]
        assert response.headers["Retry-After"] == "3600"
        assert "capacity.reached" in _events(app)

    def test_the_monthly_job_ceiling_applies_too(self) -> None:
        app = _app(Runner(REFUSED), global_jobs_per_month=1)
        client = _signed_in(app)
        assert _ask(client).status_code == 202
        assert _ask(client).status_code == 503

    def test_the_account_ceiling_closes_signups(self) -> None:
        app = _app(Runner(), max_accounts=1)
        _signed_in(app, "first@example.org")
        response = TestClient(app).post(
            "/api/auth/signup", json={"email": "second@example.org", "password": PASSWORD}
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "at_capacity"


class TestDeployedSecret:
    def test_staging_refuses_to_start_without_an_explicit_secret(self) -> None:
        with pytest.raises(ValidationError, match="SECRET_KEY must be set"):
            ApiSettings(environment="staging")

    def test_a_secret_from_the_environment_counts_as_explicit(self, monkeypatch) -> None:
        monkeypatch.setenv("EARTH_AGENT_API_SECRET_KEY", "from-the-host")
        settings = ApiSettings(environment="staging")
        assert settings.secret_key.get_secret_value() == "from-the-host"
