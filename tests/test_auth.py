"""Tests for accounts, sessions and request guards (P4-02, ADR 0032)."""

from __future__ import annotations

import datetime as dt
import hashlib

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("argon2")
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from earth_agent.agent.service import TurnResult, TurnStatus
from earth_agent.api import auth
from earth_agent.api.app import create_app
from earth_agent.api.db import audit_log, sessions, users
from earth_agent.api.settings import ApiSettings

EMAIL = "Reporter@Example.org"
PASSWORD = "monsoon notebook 2023"


class _Runner:
    def ask(self, question, *, thread_id, today, on_step):
        on_step("decide", "running")
        on_step("decide", "done")
        return TurnResult(status=TurnStatus.REFUSED, reason_code="x", message="no")

    def resume(self, thread_id, choice, *, on_step):  # pragma: no cover - unused
        raise AssertionError


def _app(environment: str = "test"):
    extra = {"secret_key": "a fixed test secret"} if environment == "staging" else {}
    return create_app(
        ApiSettings(
            job_execution="inline", environment=environment, database_url="sqlite://", **extra
        ),
        runner_factory=_Runner,
    )


def _client(app=None) -> TestClient:
    return TestClient(app or _app(), raise_server_exceptions=False)


def _signup(client: TestClient, email: str = EMAIL, password: str = PASSWORD):
    return client.post("/api/auth/signup", json={"email": email, "password": password})


def _rows(client: TestClient, table):
    with client.app.state.db.begin() as connection:
        return connection.execute(select(table)).all()


class TestSignup:
    def test_signup_signs_in_and_me_returns_the_normalised_user(self) -> None:
        client = _client()
        response = _signup(client)
        assert response.status_code == 201
        assert response.json()["user"]["email"] == "reporter@example.org"
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["id"] == response.json()["user"]["id"]
        assert me.json()["user"]["plan"] == "free"

    def test_the_session_cookie_is_httponly_lax_and_scoped_to_the_api(self) -> None:
        cookie = _signup(_client()).headers["set-cookie"].lower()
        assert cookie.startswith(f"{auth.SESSION_COOKIE}=")
        assert "httponly" in cookie
        assert "samesite=lax" in cookie
        assert "path=/api" in cookie
        assert "secure" not in cookie  # plain-http local development and tests

    def test_the_cookie_is_secure_on_staging(self) -> None:
        cookie = _signup(_client(_app("staging"))).headers["set-cookie"].lower()
        assert "; secure" in cookie

    def test_the_password_is_stored_as_argon2id_never_as_given(self) -> None:
        client = _client()
        _signup(client)
        (row,) = _rows(client, users)
        assert row.password_hash.startswith("$argon2id$")
        assert PASSWORD not in row.password_hash

    def test_the_database_holds_only_a_hash_of_the_session_token(self) -> None:
        client = _client()
        _signup(client)
        token = client.cookies[auth.SESSION_COOKIE]
        (row,) = _rows(client, sessions)
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert row.token_hash != token
        assert row.expires_at - row.created_at == dt.timedelta(days=auth.SESSION_DAYS)

    def test_a_second_signup_for_the_same_email_any_case_is_a_conflict(self) -> None:
        client = _client()
        _signup(client)
        response = _signup(client, email="  REPORTER@example.ORG ")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "email_taken"

    @pytest.mark.parametrize(
        ("email", "password", "code"),
        [
            ("not-an-email", PASSWORD, "email_invalid"),
            ("a@b", PASSWORD, "email_invalid"),
            ("someone@example.org", "short", "password_too_short"),
            ("someone@example.org", "Someone@Example.org", "password_is_email"),
        ],
    )
    def test_invalid_signups_are_refused_with_a_specific_code(self, email, password, code) -> None:
        response = _signup(_client(), email, password)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == code

    def test_unknown_fields_are_refused(self) -> None:
        response = _client().post(
            "/api/auth/signup", json={"email": EMAIL, "password": PASSWORD, "plan": "admin"}
        )
        assert response.status_code == 422


class TestLoginAndLogout:
    def test_login_with_the_right_password_starts_a_new_session(self) -> None:
        client = _client()
        _signup(client)
        client.cookies.clear()
        assert client.get("/api/auth/me").status_code == 401
        response = client.post(
            "/api/auth/login", json={"email": "reporter@example.org", "password": PASSWORD}
        )
        assert response.status_code == 200
        assert client.get("/api/auth/me").status_code == 200
        assert len(_rows(client, sessions)) == 2

    def test_wrong_password_and_unknown_email_are_indistinguishable(self) -> None:
        client = _client()
        _signup(client)
        client.cookies.clear()
        wrong = client.post("/api/auth/login", json={"email": EMAIL, "password": "nope nope nope"})
        unknown = client.post(
            "/api/auth/login", json={"email": "nobody@example.org", "password": PASSWORD}
        )
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"]
        assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]
        assert "set-cookie" not in wrong.headers

    def test_an_unknown_email_still_pays_for_a_password_verification(self, monkeypatch) -> None:
        real = auth._hasher
        calls: list[str] = []

        class _Spy:
            def verify(self, hash_, password):
                calls.append(hash_)
                return real.verify(hash_, password)

            def __getattr__(self, name):
                return getattr(real, name)

        monkeypatch.setattr(auth, "_hasher", _Spy())
        _client().post("/api/auth/login", json={"email": "ghost@example.org", "password": PASSWORD})
        assert calls == [auth._DUMMY_HASH]

    def test_failed_logins_are_audited_without_the_password(self) -> None:
        client = _client()
        _signup(client)
        client.post("/api/auth/login", json={"email": EMAIL, "password": "the wrong one!"})
        events = [(row.event, row.detail) for row in _rows(client, audit_log)]
        assert ("user.login_failed", {"known_email": True}) in events
        assert "the wrong one!" not in repr(events)
        assert PASSWORD not in repr(events)

    def test_logout_deletes_the_session_and_the_old_token_stops_working(self) -> None:
        client = _client()
        _signup(client)
        token = client.cookies[auth.SESSION_COOKIE]
        assert client.post("/api/auth/logout").status_code == 204
        assert _rows(client, sessions) == []
        # Replaying the captured token after logout must not work.
        replay = TestClient(client.app)
        replay.cookies.set(auth.SESSION_COOKIE, token, path="/api")
        response = replay.get("/api/auth/me")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "not_signed_in"

    def test_an_expired_session_is_refused_and_deleted(self) -> None:
        client = _client()
        _signup(client)
        with client.app.state.db.begin() as connection:
            connection.execute(
                update(sessions).values(
                    expires_at=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
                )
            )
        assert client.get("/api/auth/me").status_code == 401
        assert _rows(client, sessions) == []

    def test_a_forged_cookie_is_simply_not_signed_in(self) -> None:
        client = _client()
        client.cookies.set(auth.SESSION_COOKIE, "forged-token", path="/api")
        assert client.get("/api/auth/me").status_code == 401

    def test_a_hash_with_outdated_parameters_is_upgraded_on_login(self) -> None:
        client = _client()
        _signup(client)
        weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
        with client.app.state.db.begin() as connection:
            connection.execute(update(users).values(password_hash=weak))
        client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
        (row,) = _rows(client, users)
        assert row.password_hash != weak
        assert not auth._hasher.check_needs_rehash(row.password_hash)


class TestJobsBelongToAccounts:
    def test_submitting_without_a_session_is_401(self) -> None:
        response = _client().post("/api/jobs", json={"question": "rain in Surat in 2023"})
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "not_signed_in"

    def test_another_users_job_is_not_found_not_forbidden(self) -> None:
        app = _app()
        alice, bob = _client(app), _client(app)
        _signup(alice, "alice@example.org")
        _signup(bob, "bob@example.org")
        job = alice.post("/api/jobs", json={"question": "rain in Surat in 2023"}).json()
        assert alice.get(f"/api/jobs/{job['id']}").status_code == 200
        for response in (
            bob.get(f"/api/jobs/{job['id']}"),
            bob.post(f"/api/jobs/{job['id']}/clarify", json={"choice": 0}),
        ):
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "job_not_found"


class TestRequestGuards:
    def _signed_in(self) -> TestClient:
        client = _client()
        _signup(client)
        return client

    @pytest.mark.parametrize(
        "content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"]
    )
    def test_a_form_style_post_is_refused(self, content_type: str) -> None:
        response = self._signed_in().post(
            "/api/jobs",
            content=b'{"question": "rain in Surat in 2023"}',
            headers={"Content-Type": content_type},
        )
        assert response.status_code == 415
        assert response.json()["error"]["code"] == "unsupported_media_type"
        assert response.headers["X-Request-ID"] == response.json()["error"]["request_id"]

    def test_a_cross_site_origin_is_refused(self) -> None:
        response = self._signed_in().post(
            "/api/jobs",
            json={"question": "rain in Surat in 2023"},
            headers={"Origin": "https://evil.example"},
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "origin_not_allowed"

    @pytest.mark.parametrize("origin", ["http://testserver", "http://localhost:5173"])
    def test_own_and_configured_origins_are_allowed(self, origin: str) -> None:
        response = self._signed_in().post(
            "/api/jobs", json={"question": "rain in Surat in 2023"}, headers={"Origin": origin}
        )
        assert response.status_code == 202

    def test_an_empty_bodied_post_without_content_type_is_allowed(self) -> None:
        assert self._signed_in().post("/api/auth/logout").status_code == 204
