"""Tests for cold-start handling on the server side: the status page and
idempotent retried submissions (P4-12)."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from earth_agent.agent.service import TurnResult, TurnStatus, freshness_summary
from earth_agent.api.app import create_app
from earth_agent.api.settings import ApiSettings


class Runner:
    def __init__(self):
        self.asks = 0

    def ask(self, question, *, thread_id, today, on_step):
        self.asks += 1
        on_step("decide", "running")
        on_step("decide", "done")
        return TurnResult(status=TurnStatus.ANSWERED, answer={"prose": "1 mm.", "facts": {}})


def _client(runner=None) -> TestClient:
    app = create_app(
        ApiSettings(job_execution="inline", environment="test", database_url="sqlite://"),
        runner_factory=(lambda: runner) if runner else None,
    )
    client = TestClient(app, raise_server_exceptions=False)
    client.post(
        "/api/auth/signup", json={"email": "u@example.org", "password": "a long enough passphrase"}
    )
    return client


class TestStatusPage:
    def test_status_reports_liveness_and_every_served_products_freshness(self) -> None:
        body = _client().get("/api/status").json()
        assert body["status"] == "ok"
        assert {entry["product"] for entry in body["data"]} == {"GPM_3IMERGDL", "M2SDNXSLV"}
        for entry in body["data"]:
            assert entry["status"] in {"current", "complete", "lagging", "stale", "unknown"}
            assert "missing_days" not in entry  # a count is enough for a status page

    def test_a_product_with_no_report_is_unknown_never_silently_fine(
        self, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.setenv("EARTH_AGENT_DATA_DIR", str(tmp_path))
        from earth_agent.config import get_settings

        get_settings.cache_clear()
        try:
            summary = freshness_summary()
        finally:
            get_settings.cache_clear()
        assert [entry["status"] for entry in summary] == ["unknown", "unknown"]

    def test_status_needs_no_session_and_no_database(self) -> None:
        app = create_app(
            ApiSettings(environment="test", database_url="postgresql://nobody@127.0.0.1:1/none")
        )
        # The database URL points nowhere; the status page must still answer.
        assert TestClient(app).get("/api/status").status_code == 200


class TestIdempotentSubmission:
    def test_a_retried_submit_returns_the_same_job_and_costs_one_answer(self) -> None:
        runner = Runner()
        client = _client(runner)
        body = {"question": "rain in Surat in 2023?", "client_request_id": "c1b2c3d4-retry-key"}
        first = client.post("/api/jobs", json=body).json()
        second = client.post("/api/jobs", json=body)
        assert second.status_code == 202
        assert second.json()["id"] == first["id"]
        assert runner.asks == 1
        assert client.get("/api/auth/me").json()["quota"]["used"] == 1

    def test_a_reused_key_for_a_different_question_is_a_conflict(self) -> None:
        client = _client(Runner())
        client.post("/api/jobs", json={"question": "first?", "client_request_id": "same-key-123"})
        response = client.post(
            "/api/jobs", json={"question": "second?", "client_request_id": "same-key-123"}
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "client_request_id_reused"

    def test_keys_are_per_account(self) -> None:
        runner = Runner()
        alice = _client(runner)
        bob = TestClient(alice.app)
        bob.post(
            "/api/auth/signup",
            json={"email": "bob@example.org", "password": "a long enough passphrase"},
        )
        body = {"question": "rain?", "client_request_id": "shared-key-999"}
        assert (
            alice.post("/api/jobs", json=body).json()["id"]
            != bob.post("/api/jobs", json=body).json()["id"]
        )
