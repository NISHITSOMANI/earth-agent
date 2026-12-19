"""API configuration (task P4-01).

Separate from :class:`earth_agent.config.Settings` on purpose: that class
describes where data lives and is read by every layer, including offline tools
that must never need a web framework's settings to run. Everything here is
about serving HTTP and is read only by :mod:`earth_agent.api`.

Every field is overridable by an environment variable prefixed
``EARTH_AGENT_API_`` (e.g. ``EARTH_AGENT_API_JOB_EXECUTION=inline``), or a
``.env`` file - never by a committed value: secrets added by later tasks
(session keys, database URLs) have no default that would work in production.
"""

from __future__ import annotations

import secrets
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from earth_agent.paths import REPO_ROOT

__all__ = ["ApiSettings"]


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="EARTH_AGENT_API_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["development", "test", "staging", "production"] = "development"

    # --- The job model ------------------------------------------------------
    #: ``thread``: a submitted job runs on a background worker thread and the
    #: submit request returns at once; a client watches the steps advance by
    #: polling. Right for any long-lived server process.
    #: ``inline``: the job runs inside the submit request itself, which then
    #: returns the finished job. Right for a serverless host, which may freeze
    #: the process as soon as a response is sent, killing a background thread
    #: mid-answer (see ADR 0031). The HTTP contract is identical either way.
    job_execution: Literal["thread", "inline"] = "thread"
    job_workers: int = Field(default=2, ge=1, le=8)
    #: Where paused (clarification) turns are kept between requests:
    #: ``memory`` or ``sqlite:///<path>`` - see earth_agent.agent.service.
    checkpoint_url: str = "memory"

    # --- Requests -------------------------------------------------------------
    question_max_chars: int = Field(default=500, ge=20, le=5000)
    #: Browser origins allowed to call the API. The deployed web app is served
    #: from the same origin as the API, so this matters only for local
    #: development (the Vite dev server).
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # --- Storage and accounts (P4-02, P4-04) ------------------------------------------
    #: SQLAlchemy URL. SQLite for local development and tests; on staging, the
    #: Neon Postgres URL (``postgresql://...`` is accepted as given). A secret
    #: in any real deployment - set it in the host's environment, never here.
    database_url: str = Field(
        default_factory=lambda: f"sqlite:///{(REPO_ROOT / '.cache' / 'api.sqlite3').as_posix()}"
    )

    #: Keys the HMACs that turn client addresses and emails into rate-limit
    #: keys. Must be set (and shared by every instance) on staging and
    #: production; locally a random per-process key is generated.
    secret_key: SecretStr = Field(default_factory=lambda: SecretStr(secrets.token_urlsafe(32)))
    #: Read the client address from X-Real-IP / X-Forwarded-For. Only behind a
    #: proxy that sets them (Vercel); anywhere else a client could forge them.
    trust_proxy_headers: bool = False

    # --- Quotas, rate limits and the global ceiling (P4-03, ADR 0034) --------------------
    #: U5. Mirrors earth_agent.config.Settings.free_tier_answers_per_month; the
    #: API keeps its own copy so it never imports the data layer's settings.
    #: ``0`` means unlimited, and is the default by the owner's decision of
    #: 2026-12-19 (ADR 0044): every user may ask as many questions as they
    #: like. Set a number to bring a monthly cap back. The rate limits and the
    #: free-tier ceiling below still apply - they protect the service, not a
    #: plan.
    free_answers_per_month: int = Field(default=0, ge=0)
    submits_per_minute: int = Field(default=6, ge=1)
    submits_per_day: int = Field(default=100, ge=1)
    login_failures_per_email: int = Field(default=10, ge=1)
    login_failures_per_client: int = Field(default=30, ge=1)
    signups_per_client_per_hour: int = Field(default=5, ge=1)
    #: A shared answer's notebook is public and each download re-runs a
    #: computation (P4-11), so it is limited per client.
    shared_notebooks_per_client_per_hour: int = Field(default=30, ge=1)
    #: Explorer pages built from scratch (ADR 0043): a map is 785 composed
    #: answers and takes about half a minute, so a client may start only this
    #: many uncached builds an hour. Pages already built are served freely.
    explore_builds_per_client_per_hour: int = Field(default=12, ge=1)
    #: And this many a day for everyone together: Vercel Hobby's 4 CPU-hours a
    #: month buys about 480 map builds in total, and answers need most of it.
    #: The nightly update pre-builds the common maps into the shared cache.
    global_explore_builds_per_day: int = Field(default=40, ge=1)
    #: The free-tier ceiling, for everyone at once. Sized against Vercel
    #: Hobby's 4 CPU-hours/month of Active CPU at a deliberately pessimistic
    #: ~1 CPU-second per job including cold starts - see ADR 0034.
    global_jobs_per_day: int = Field(default=400, ge=1)
    global_jobs_per_month: int = Field(default=6000, ge=1)
    max_accounts: int = Field(default=500, ge=1)

    @model_validator(mode="after")
    def _deployed_secrets_are_explicit(self) -> ApiSettings:
        if (
            self.environment in ("staging", "production")
            and "secret_key" not in self.model_fields_set
        ):
            raise ValueError(
                "EARTH_AGENT_API_SECRET_KEY must be set on staging/production: a per-instance "
                "random key would give every serverless instance its own rate-limit counts"
            )
        return self

    @property
    def cookie_secure(self) -> bool:
        """Session cookies are HTTPS-only everywhere except local development and tests,
        which run over plain http://localhost."""
        return self.environment in ("staging", "production")
