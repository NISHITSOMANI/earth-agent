"""Tests for the reproduction-notebook download (P4-09, ADR 0021, ADR 0033)."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from earth_agent.agent.service import TurnResult, TurnStatus
from earth_agent.api.app import create_app
from earth_agent.api.db import answers
from earth_agent.api.settings import ApiSettings

SURAT = "How much rain fell in Surat district during the 2023 monsoon?"


class _Refusing:
    def ask(self, question, *, thread_id, today, on_step):
        on_step("decide", "running")
        on_step("decide", "done")
        return TurnResult(
            status=TurnStatus.REFUSED, reason_code="variable_out_of_scope", message="no"
        )


def _client(runner_factory=None, email="owner@example.org", app=None) -> TestClient:
    app = app or create_app(
        ApiSettings(job_execution="inline", environment="test", database_url="sqlite://"),
        runner_factory=runner_factory,
    )
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(
        "/api/auth/signup", json={"email": email, "password": "a long enough passphrase"}
    )
    assert response.status_code == 201
    return client


class TestWithoutTheStore:
    def test_a_refusal_has_no_notebook(self) -> None:
        client = _client(_Refusing)
        job = client.post("/api/jobs", json={"question": "air quality?"}).json()
        response = client.get(f"/api/answers/{job['answer_id']}/notebook.ipynb")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "no_notebook"

    def test_an_unknown_format_is_not_found(self) -> None:
        client = _client(_Refusing)
        job = client.post("/api/jobs", json={"question": "air quality?"}).json()
        assert client.get(f"/api/answers/{job['answer_id']}/notebook.exe").status_code == 404

    def test_someone_elses_answer_has_no_notebook_for_you(self) -> None:
        owner = _client(_Refusing)
        job = owner.post("/api/jobs", json={"question": "air quality?"}).json()
        other = _client(email="other@example.org", app=owner.app)
        response = other.get(f"/api/answers/{job['answer_id']}/notebook.py")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "answer_not_found"


@pytest.mark.store
class TestWithTheStore:
    def _answered(self):
        client = _client()
        job = client.post("/api/jobs", json={"question": SURAT}).json()
        assert job["result"]["status"] == "answered"
        return client, job

    def test_the_notebook_reproduces_the_answer_that_was_given(self) -> None:
        client, job = self._answered()
        response = client.get(f"/api/answers/{job['answer_id']}/notebook.ipynb")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ipynb+json")
        assert "attachment" in response.headers["content-disposition"]
        notebook = json.loads(response.text)
        assert notebook["nbformat"] == 4
        source = "".join("".join(cell["source"]) for cell in notebook["cells"])
        # The embedded original value is the one the user was shown.
        assert "1333.26" in source
        assert "analyse(" in source

    def test_the_script_is_the_same_computation(self) -> None:
        client, job = self._answered()
        response = client.get(f"/api/answers/{job['answer_id']}/notebook.py")
        assert response.status_code == 200
        assert "analyse(" in response.text
        assert "1333.26" in response.text

    def test_a_changed_store_gets_a_409_not_a_notebook_for_a_different_computation(self) -> None:
        client, job = self._answered()
        db = client.app.state.db
        with db.begin() as connection:
            row = connection.execute(select(answers).where(answers.c.id == job["answer_id"])).one()
            result = dict(row.result)
            answer = dict(result["answer"])
            # Simulate a rebuilt store: the stored record no longer matches today's data.
            answer["chart_data"] = [
                {**answer["chart_data"][0], "value": 999.0},
                *answer["chart_data"][1:],
            ]
            result["answer"] = answer
            connection.execute(
                update(answers).where(answers.c.id == job["answer_id"]).values(result=result)
            )
        response = client.get(f"/api/answers/{job['answer_id']}/notebook.ipynb")
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "notebook_stale"
        assert "record of what was said" in error["message"]
