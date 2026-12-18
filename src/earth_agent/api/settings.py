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

from typing import Literal

from pydantic import Field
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
    #: The in-memory job store's bound, so a long-running process cannot grow
    #: without limit. Oldest finished jobs are dropped first.
    max_jobs_in_memory: int = Field(default=1000, ge=10)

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

    @property
    def cookie_secure(self) -> bool:
        """Session cookies are HTTPS-only everywhere except local development and tests,
        which run over plain http://localhost."""
        return self.environment in ("staging", "production")
