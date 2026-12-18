"""Tests for shareable answer links (P4-11)."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from earth_agent.agent.service import TurnResult, TurnStatus
from earth_agent.api.app import create_app
from earth_agent.api.settings import ApiSettings

ANSWERED = TurnResult(
    status=TurnStatus.ANSWERED,
    answer={"prose": "Total rainfall was 1 mm.", "facts": {"value": 1.0}, "provenance": None},
    spec={"variable": "precipitation"},
)
REFUSED = TurnResult(status=TurnStatus.REFUSED, reason_code="future_date", message="no")


class Runner:
    def __init__(self, result=ANSWERED):
        self.result = result

    def ask(self, question, *, thread_id, today, on_step):
        on_step("decide", "running")
        on_step("decide", "done")
        return self.result


def _app(result=ANSWERED, **settings):
    return create_app(
        ApiSettings(
            job_execution="inline", environment="test", database_url="sqlite://", **settings
        ),
        runner_factory=lambda: Runner(result),
    )


def _owner(app, email="owner@example.org") -> TestClient:
    client = TestClient(app, raise_server_exceptions=False)
    assert (
        client.post(
            "/api/auth/signup", json={"email": email, "password": "a long enough passphrase"}
        ).status_code
        == 201
    )
    return client


def _shared(app):
    owner = _owner(app)
    job = owner.post("/api/jobs", json={"question": "Rain in Surat in 2023?"}).json()
    share = owner.post(f"/api/answers/{job['answer_id']}/share")
    assert share.status_code == 200
    return owner, job, share.json()


class TestSharing:
    def test_a_shared_answer_opens_read_only_for_anyone_without_a_session(self) -> None:
        app = _app()
        _, job, share = _shared(app)
        assert share["url"] == f"/a/{share['share_slug']}"
        public = TestClient(app).get(f"/api/shared/{share['share_slug']}")
        assert public.status_code == 200
        body = public.json()
        assert body["question"] == "Rain in Surat in 2023?"
        assert body["result"] == job["result"]  # the full answer, provenance included

    def test_the_public_payload_never_names_the_asker_or_the_job(self) -> None:
        app = _app()
        owner, job, share = _shared(app)
        body = TestClient(app).get(f"/api/shared/{share['share_slug']}").text
        me = owner.get("/api/auth/me").json()["user"]
        for private in (me["id"], me["email"], job["id"], job["answer_id"]):
            assert private not in body

    def test_the_slug_is_random_and_unrelated_to_the_answer_id(self) -> None:
        app = _app()
        _, job, share = _shared(app)
        assert len(share["share_slug"]) >= 16
        assert job["id"] not in share["share_slug"]

    def test_sharing_twice_keeps_the_same_link(self) -> None:
        app = _app()
        owner, job, share = _shared(app)
        again = owner.post(f"/api/answers/{job['answer_id']}/share").json()
        assert again["share_slug"] == share["share_slug"]

    def test_unsharing_makes_the_old_link_stop_working(self) -> None:
        app = _app()
        owner, job, share = _shared(app)
        assert owner.delete(f"/api/answers/{job['answer_id']}/share").status_code == 204
        response = TestClient(app).get(f"/api/shared/{share['share_slug']}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "shared_answer_not_found"

    def test_only_the_owner_can_share(self) -> None:
        app = _app()
        owner = _owner(app)
        job = owner.post("/api/jobs", json={"question": "q"}).json()
        stranger = _owner(app, "stranger@example.org")
        assert stranger.post(f"/api/answers/{job['answer_id']}/share").status_code == 404
        assert TestClient(app).post(f"/api/answers/{job['answer_id']}/share").status_code == 401

    def test_a_refusal_is_not_shareable(self) -> None:
        app = _app(REFUSED)
        owner = _owner(app)
        job = owner.post("/api/jobs", json={"question": "q"}).json()
        response = owner.post(f"/api/answers/{job['answer_id']}/share")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "not_shareable"

    def test_the_history_marks_shared_answers(self) -> None:
        app = _app()
        owner, _job, _ = _shared(app)
        assert owner.get("/api/answers").json()["answers"][0]["shared"] is True

    def test_the_public_notebook_is_rate_limited_per_client(self) -> None:
        app = _app(shared_notebooks_per_client_per_hour=2)
        _, _, share = _shared(app)
        public = TestClient(app)
        codes = [
            public.get(f"/api/shared/{share['share_slug']}/notebook.py").status_code
            for _ in range(3)
        ]
        # The scripted answer has no real spec to re-run, so the first two are
        # refused on their merits; the third never gets that far.
        assert codes[2] == 429
