"""Accounts and sessions: self-built email + password (task P4-02, ADR 0032).

* ``POST /api/auth/signup`` ``{email, password}`` -> 201, signed in.
* ``POST /api/auth/login``  ``{email, password}`` -> 200, signed in.
* ``POST /api/auth/logout`` -> 204, session deleted server-side.
* ``GET  /api/auth/me`` -> the signed-in user, or 401 ``not_signed_in``.

Passwords are hashed with argon2id. Sessions are server-side rows keyed by the
SHA-256 of a random token; only the browser holds the token, in an HttpOnly
cookie. See ADR 0032 for each choice and what it deliberately leaves out
(no password reset or email verification in v1).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import Annotated, Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError

from earth_agent.api.db import Database, audit, sessions, users
from earth_agent.api.errors import ApiError
from earth_agent.api.limits import check_login_allowed, check_signup_allowed, note_event, quota_for
from earth_agent.api.settings import ApiSettings

__all__ = ["SESSION_COOKIE", "CurrentUser", "User", "current_user", "optional_user", "router"]

SESSION_COOKIE = "ea_session"
SESSION_DAYS = 30
PASSWORD_MIN_CHARS = 10
PASSWORD_MAX_CHARS = 256

#: Deliberately loose: the only real test of an address is mail reaching it,
#: which v1 does not do (ADR 0032). This catches typos, not fraud.
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")

_hasher = PasswordHasher()
#: Verified against when the email is unknown, so a wrong email costs the same
#: argon2 work as a wrong password and response time does not reveal which.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


@dataclass(frozen=True, slots=True)
class User:
    id: str
    email: str
    plan: str
    created_at: dt.datetime

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "email": self.email,
            "plan": self.plan,
            "created_at": self.created_at.isoformat().replace("+00:00", "Z"),
        }


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_CHARS)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def normalise_email(raw: str) -> str:
    email = raw.strip().lower()
    if not _EMAIL.match(email):
        raise ApiError(422, "email_invalid", "that does not look like an email address")
    return email


def check_password_policy(password: str, email: str) -> None:
    """NIST SP 800-63B: a length floor and a few obvious refusals, no composition rules."""
    if len(password) < PASSWORD_MIN_CHARS:
        raise ApiError(
            422,
            "password_too_short",
            f"use a password of at least {PASSWORD_MIN_CHARS} characters; a short phrase works well",
        )
    if password.strip().lower() == email:
        raise ApiError(422, "password_is_email", "the password may not be your email address")


def _db(request: Request) -> Database:
    return request.app.state.db


def _settings(request: Request) -> ApiSettings:
    return request.app.state.settings


def _start_session(request: Request, response: Response, user_id: str) -> None:
    token = secrets.token_urlsafe(32)
    now = _now()
    with _db(request).begin() as connection:
        connection.execute(
            insert(sessions).values(
                token_hash=_token_hash(token),
                user_id=user_id,
                created_at=now,
                expires_at=now + dt.timedelta(days=SESSION_DAYS),
            )
        )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        path="/api",
        httponly=True,
        samesite="lax",
        secure=_settings(request).cookie_secure,
    )


def _user_from_row(row: Any) -> User:
    return User(id=row.id, email=row.email, plan=row.plan, created_at=row.created_at)


def optional_user(request: Request) -> User | None:
    """The signed-in user, or ``None``. An expired session is deleted on sight."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    token_hash = _token_hash(token)
    with _db(request).begin() as connection:
        row = connection.execute(
            select(users, sessions.c.expires_at)
            .join(sessions, sessions.c.user_id == users.c.id)
            .where(sessions.c.token_hash == token_hash)
        ).first()
        if row is None:
            return None
        if row.expires_at <= _now():
            connection.execute(delete(sessions).where(sessions.c.token_hash == token_hash))
            return None
    return _user_from_row(row)


def current_user(request: Request) -> User:
    """FastAPI dependency: the signed-in user, or a 401 in the standard error format."""
    user = optional_user(request)
    if user is None:
        raise ApiError(401, "not_signed_in", "sign in to ask questions")
    return user


#: Route parameter type for "requires a signed-in user".
CurrentUser = Annotated[User, Depends(current_user)]

router = APIRouter(prefix="/auth")


@router.post("/signup", status_code=201)
def signup(request: Request, body: Credentials) -> JSONResponse:
    email = normalise_email(body.email)
    check_password_policy(body.password, email)
    signup_key = check_signup_allowed(_db(request), _settings(request), request)
    user_id = secrets.token_hex(16)
    now = _now()
    try:
        with _db(request).begin() as connection:
            connection.execute(
                insert(users).values(
                    id=user_id,
                    email=email,
                    password_hash=_hasher.hash(body.password),
                    plan="free",
                    created_at=now,
                )
            )
            audit(connection, "user.signup", user_id=user_id)
    except IntegrityError:
        raise ApiError(
            409, "email_taken", "an account with this email already exists; sign in instead"
        ) from None
    note_event(_db(request), signup_key)
    user = User(id=user_id, email=email, plan="free", created_at=now)
    response = JSONResponse({"user": user.to_json()}, status_code=201)
    _start_session(request, response, user_id)
    return response


@router.post("/login")
def login(request: Request, body: Credentials) -> JSONResponse:
    email = body.email.strip().lower()
    failure_keys = check_login_allowed(_db(request), _settings(request), request, email)
    with _db(request).begin() as connection:
        row = connection.execute(select(users).where(users.c.email == email)).first()
    try:
        _hasher.verify(row.password_hash if row is not None else _DUMMY_HASH, body.password)
        if row is None:  # pragma: no cover - the dummy hash's password is random
            raise VerificationError
    except (VerificationError, InvalidHashError):
        with _db(request).begin() as connection:
            audit(
                connection,
                "user.login_failed",
                user_id=row.id if row is not None else None,
                known_email=row is not None,
            )
        note_event(_db(request), *failure_keys)
        raise ApiError(401, "invalid_credentials", "that email and password do not match") from None

    if _hasher.check_needs_rehash(row.password_hash):
        with _db(request).begin() as connection:
            connection.execute(
                users.update()
                .where(users.c.id == row.id)
                .values(password_hash=_hasher.hash(body.password))
            )
    with _db(request).begin() as connection:
        audit(connection, "user.login", user_id=row.id)
    response = JSONResponse({"user": _user_from_row(row).to_json()})
    _start_session(request, response, row.id)
    return response


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with _db(request).begin() as connection:
            connection.execute(delete(sessions).where(sessions.c.token_hash == _token_hash(token)))
    response = Response(status_code=204)
    response.delete_cookie(
        SESSION_COOKIE,
        path="/api",
        httponly=True,
        samesite="lax",
        secure=_settings(request).cookie_secure,
    )
    return response


@router.get("/me")
def me(request: Request) -> dict[str, Any]:
    user = current_user(request)
    quota = quota_for(_db(request), _settings(request), user.id)
    return {"user": user.to_json(), "quota": quota.to_json()}
