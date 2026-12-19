"""Quotas, rate limits and the global usage ceiling (task P4-03, ADR 0034).

Three different limits, protecting three different things:

* **The monthly quota (U5)** protects fairness: a free account gets
  ``free_answers_per_month`` (20) *answers* per calendar month, UTC. Only an
  ``answered`` turn counts - a refusal, a clarification question or a
  "cannot answer yet" gave the user no number, so it costs them nothing. A
  submission is refused when answers already given *plus* the user's jobs
  still in flight would reach the limit, so twenty parallel submissions cannot
  slip a 21st answer through.
* **Rate limits** protect the service from bursts and guessing: job
  submissions per user per minute and per day (refusals are free under the
  quota, so this is what bounds a script hammering the parser), failed logins
  per email and per client, and sign-ups per client.
* **The global ceiling** protects the free tier itself (ADR 0008: a paused
  Vercel Hobby team does not resume on its own). Once the whole service has
  run ``global_jobs_per_day`` / ``global_jobs_per_month`` jobs, or holds
  ``max_accounts`` accounts, new work is declined for everyone with a clear
  "at capacity" message, rather than risking the account.

All of them are counted in the database, never in process memory: on a
serverless host every instance would otherwise keep its own count, and a
limit any instance can reset is not a limit.

Client addresses are never stored. A rate-limit key for a client is an HMAC of
its address under the server's secret key, so the table cannot be reversed
into IP addresses by brute-forcing the IPv4 space.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy import delete, func, insert, select

from earth_agent.api.db import Database, answers, audit, jobs, rate_events, users
from earth_agent.api.errors import ApiError
from earth_agent.api.settings import ApiSettings

__all__ = [
    "Quota",
    "check_capacity",
    "check_login_allowed",
    "check_quota",
    "check_signup_allowed",
    "check_submit_rate",
    "client_key",
    "count_events",
    "month_window",
    "note_event",
    "quota_for",
]

_ACTIVE = ("queued", "running")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def month_window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """The UTC calendar month containing ``now``: [start, next month's start)."""
    start = now.astimezone(dt.UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + dt.timedelta(days=32)).replace(day=1)
    return start, end


@dataclass(frozen=True, slots=True)
class Quota:
    limit: int
    used: int
    in_flight: int
    resets_at: dt.datetime

    @property
    def unlimited(self) -> bool:
        """A limit of 0 means no monthly cap at all (ADR 0044)."""
        return self.limit <= 0

    @property
    def remaining(self) -> int | None:
        if self.unlimited:
            return None
        return max(0, self.limit - self.used - self.in_flight)

    def to_json(self) -> dict[str, Any]:
        return {
            "unlimited": self.unlimited,
            "limit": None if self.unlimited else self.limit,
            "used": self.used,
            "remaining": self.remaining,
            "resets_at": self.resets_at.isoformat().replace("+00:00", "Z"),
        }


def quota_for(
    db: Database, settings: ApiSettings, user_id: str, now: dt.datetime | None = None
) -> Quota:
    start, end = month_window(now or _now())
    with db.begin() as connection:
        used = connection.execute(
            select(func.count())
            .select_from(answers)
            .where(
                answers.c.owner_id == user_id,
                answers.c.status == "answered",
                answers.c.created_at >= start,
                answers.c.created_at < end,
            )
        ).scalar_one()
        in_flight = connection.execute(
            select(func.count())
            .select_from(jobs)
            .where(jobs.c.owner_id == user_id, jobs.c.status.in_(_ACTIVE))
        ).scalar_one()
    return Quota(settings.free_answers_per_month, used, in_flight, end)


def check_quota(db: Database, settings: ApiSettings, user_id: str) -> Quota:
    """Raise a 429 ``quota_exceeded`` if this user may not start another answer."""
    quota = quota_for(db, settings, user_id)
    if quota.unlimited:
        return quota
    assert quota.remaining is not None
    if quota.remaining <= 0:
        with db.begin() as connection:
            audit(connection, "quota.blocked", user_id=user_id, used=quota.used, limit=quota.limit)
        resets = quota.resets_at
        raise ApiError(
            429,
            "quota_exceeded",
            f"you have used all {quota.limit} answers included this month. Your allowance resets "
            f"on {resets:%d %B %Y} (00:00 UTC). Refusals and clarifying questions never count "
            "against it.",
            detail=quota.to_json(),
            headers={"Retry-After": str(max(1, int((resets - _now()).total_seconds())))},
        )
    return quota


# --- rate limits ----------------------------------------------------------------------


def client_key(request: Request, settings: ApiSettings) -> str:
    """An HMAC of the client's address - stable for rate limiting, irreversible."""
    address = None
    if settings.trust_proxy_headers:
        # Vercel sets these; a client cannot spoof them past the platform's edge.
        address = request.headers.get("x-real-ip") or (
            request.headers.get("x-forwarded-for", "").split(",")[0].strip() or None
        )
    if address is None and request.client is not None:
        address = request.client.host
    digest = hmac.new(
        settings.secret_key.get_secret_value().encode(),
        (address or "unknown").encode(),
        hashlib.sha256,
    )
    return digest.hexdigest()[:32]


def _email_key(settings: ApiSettings, email: str) -> str:
    digest = hmac.new(
        settings.secret_key.get_secret_value().encode(),
        email.strip().lower().encode(),
        hashlib.sha256,
    )
    return digest.hexdigest()[:32]


def note_event(db: Database, *keys: str) -> None:
    """Record one occurrence under each key, and prune anything older than a day."""
    now = _now()
    with db.begin() as connection:
        for key in keys:
            connection.execute(insert(rate_events).values(key=key, at=now))
        connection.execute(delete(rate_events).where(rate_events.c.at < now - dt.timedelta(days=1)))


def count_events(db: Database, key: str, window: dt.timedelta) -> int:
    """How many times ``key`` was noted within ``window``."""
    return _count(db, key, window)


def _count(db: Database, key: str, window: dt.timedelta) -> int:
    with db.begin() as connection:
        return connection.execute(
            select(func.count())
            .select_from(rate_events)
            .where(rate_events.c.key == key, rate_events.c.at >= _now() - window)
        ).scalar_one()


def _limited(db: Database, what: str, window: dt.timedelta, user_id: str | None = None) -> ApiError:
    with db.begin() as connection:
        audit(connection, "rate.limited", user_id=user_id, limit=what)
    seconds = int(window.total_seconds())
    return ApiError(
        429,
        "rate_limited",
        f"too many {what} in a short time; please wait a little and try again",
        headers={"Retry-After": str(seconds)},
    )


def check_submit_rate(db: Database, settings: ApiSettings, user_id: str) -> None:
    key = f"submit:{user_id}"
    if _count(db, key, dt.timedelta(minutes=1)) >= settings.submits_per_minute:
        raise _limited(db, "questions", dt.timedelta(minutes=1), user_id)
    if _count(db, key, dt.timedelta(days=1)) >= settings.submits_per_day:
        raise _limited(db, "questions today", dt.timedelta(hours=1), user_id)
    note_event(db, key)


def check_login_allowed(
    db: Database, settings: ApiSettings, request: Request, email: str
) -> tuple[str, str]:
    """Before checking a password. Returns the two keys a failure must be noted under."""
    window = dt.timedelta(minutes=15)
    email_key = f"login_fail:email:{_email_key(settings, email)}"
    ip_key = f"login_fail:client:{client_key(request, settings)}"
    if (
        _count(db, email_key, window) >= settings.login_failures_per_email
        or _count(db, ip_key, window) >= settings.login_failures_per_client
    ):
        raise _limited(db, "failed sign-in attempts", window)
    return email_key, ip_key


def check_signup_allowed(db: Database, settings: ApiSettings, request: Request) -> str:
    key = f"signup:client:{client_key(request, settings)}"
    window = dt.timedelta(hours=1)
    if _count(db, key, window) >= settings.signups_per_client_per_hour:
        raise _limited(db, "new accounts from this connection", window)
    with db.begin() as connection:
        accounts = connection.execute(select(func.count()).select_from(users)).scalar_one()
    if accounts >= settings.max_accounts:
        _at_capacity(db, "accounts", accounts)
    return key


# --- the global ceiling ----------------------------------------------------------------


def _at_capacity(db: Database, what: str, count: int) -> None:
    with db.begin() as connection:
        audit(connection, "capacity.reached", ceiling=what, count=count)
    raise ApiError(
        503,
        "at_capacity",
        "earth-agent runs on free hosting and has reached its usage ceiling for now, so it is "
        "not taking new work. Nothing is wrong with your account; please try again later.",
        detail={"ceiling": what},
        headers={"Retry-After": "3600"},
    )


def check_capacity(db: Database, settings: ApiSettings) -> None:
    now = _now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start, _ = month_window(now)
    with db.begin() as connection:
        today = connection.execute(
            select(func.count()).select_from(jobs).where(jobs.c.created_at >= day_start)
        ).scalar_one()
        month = connection.execute(
            select(func.count()).select_from(jobs).where(jobs.c.created_at >= month_start)
        ).scalar_one()
    if today >= settings.global_jobs_per_day:
        _at_capacity(db, "jobs_per_day", today)
    if month >= settings.global_jobs_per_month:
        _at_capacity(db, "jobs_per_month", month)
