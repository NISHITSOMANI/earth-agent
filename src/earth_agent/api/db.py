"""The API's database: one schema, SQLite locally and in CI, Postgres in staging (P4-02, P4-04).

SQLAlchemy Core, not an ORM: the tables are small, the queries are few and
explicit, and a reader auditing what is stored about a user should be able to
see every column in one file. The same code runs against SQLite (tests, local
development - no server to install) and Postgres (Neon, staging), so CI
exercises the real queries rather than a mock.

**Schema management is ``create_all``, on first use.** It creates missing
tables and never alters existing ones. That is enough while the schema is
young and every deployment is disposable; the first change to an existing
column needs a real migration tool, and that change should bring one in
rather than hand-editing a production table.

**Connecting is lazy.** Building a :class:`Database` opens no connection; the
first query does, and creates the tables then. A health check or cold-start
probe never waits on the database (ADR 0031).
"""

from __future__ import annotations

import datetime as dt
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
)
from sqlalchemy.engine import Connection
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

__all__ = [
    "Database",
    "answers",
    "audit",
    "audit_log",
    "explore_cache",
    "jobs",
    "metadata",
    "normalise_url",
    "rate_events",
    "sessions",
    "users",
]


class UTCDateTime(TypeDecorator):
    """A timezone-aware UTC datetime on every backend.

    SQLite has no timezone type and hands back naive values; Postgres
    ``timestamptz`` hands back aware ones. Both are normalised to aware UTC on
    the way out, and a naive value on the way in is refused - a timestamp whose
    zone is a guess is not an audit record.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("refusing to store a naive datetime; use an aware UTC value")
        value = value.astimezone(dt.UTC)
        return value.replace(tzinfo=None) if dialect.name == "sqlite" else value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", String(32), primary_key=True),
    #: Stored normalised (trimmed, lower-cased); unique.
    Column("email", String(254), nullable=False, unique=True),
    #: argon2id, PHC string format - parameters travel with the hash.
    Column("password_hash", Text, nullable=False),
    Column("plan", String(16), nullable=False, default="free"),
    Column("created_at", UTCDateTime(), nullable=False),
)

sessions = Table(
    "sessions",
    metadata,
    #: SHA-256 of the cookie's token, hex. The token itself is never stored.
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("created_at", UTCDateTime(), nullable=False),
    Column("expires_at", UTCDateTime(), nullable=False),
    Index("ix_sessions_user_id", "user_id"),
)

# --- P4-04: jobs, answers and the audit log --------------------------------------------

jobs = Table(
    "jobs",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("owner_id", String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
    #: The client's idempotency key for this submission (P4-12): a retried
    #: submit with the same key returns this job instead of creating a second.
    Column("client_request_id", String(64), nullable=True),
    Column("status", String(32), nullable=False),
    #: The whole :class:`~earth_agent.api.jobs.Job`, as its own JSON - the
    #: columns above exist to be queried, this one to be returned.
    Column("document", JSON, nullable=False),
    Column("created_at", UTCDateTime(), nullable=False),
    Column("updated_at", UTCDateTime(), nullable=False),
    Index("ix_jobs_owner_created", "owner_id", "created_at"),
    Index("ux_jobs_owner_client_request", "owner_id", "client_request_id", unique=True),
)

answers = Table(
    "answers",
    metadata,
    #: One row per finished turn of a job; ``id`` is ``{job_id}.{turn}``.
    Column("id", String(48), primary_key=True),
    Column("job_id", String(32), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
    Column("turn", Integer, nullable=False),
    Column("owner_id", String(32), ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    #: answered | refused | cannot_answer | needs_clarification
    Column("status", String(32), nullable=False),
    Column("reason_code", String(64), nullable=False, default=""),
    #: Inputs: the question as typed, and the date relative terms were anchored to.
    Column("question", Text, nullable=False),
    Column("today", String(10), nullable=False),
    #: Output: the full TurnResult (spec, prose, facts, chart data, provenance).
    Column("result", JSON, nullable=False),
    #: Versions: package version and every dataset version the answer read.
    Column("versions", JSON, nullable=False),
    #: Timings: per-step durations in milliseconds.
    Column("timings", JSON, nullable=False),
    #: Set once an owner shares the answer (P4-11); a random, unguessable slug.
    Column("share_slug", String(32), nullable=True, unique=True),
    Column("created_at", UTCDateTime(), nullable=False),
    Index("ix_answers_owner_created", "owner_id", "created_at"),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("at", UTCDateTime(), nullable=False),
    #: e.g. user.signup, user.login, user.login_failed, job.submitted, job.finished,
    #: quota.blocked, answer.shared
    Column("event", String(48), nullable=False),
    Column("user_id", String(32), nullable=True),
    Column("subject_id", String(48), nullable=True),
    Column("detail", JSON, nullable=False),
    Index("ix_audit_event_at", "event", "at"),
)


rate_events = Table(
    "rate_events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    #: e.g. ``submit:<user id>``, ``login_fail:client:<hmac>`` - never a raw
    #: address or email (see earth_agent.api.limits).
    Column("key", String(96), nullable=False),
    Column("at", UTCDateTime(), nullable=False),
    Index("ix_rate_events_key_at", "key", "at"),
)


explore_cache = Table(
    "explore_cache",
    metadata,
    #: e.g. ``map:precipitation:month:2025:8`` or ``district:maharashtra/pune``.
    Column("key", String(160), primary_key=True),
    #: What the document was built from: the explorer's version, the store's
    #: newest day and the boundary vintage. A different stamp is a miss, so a
    #: nightly update can never leave a map showing last week's data as current.
    Column("stamp", String(160), nullable=False),
    #: The page's data exactly as the explorer returned it: every figure in it
    #: is a composed answer's (ADR 0043). A cache of answers, not of numbers.
    Column("document", JSON, nullable=False),
    Column("seconds", Float, nullable=False),
    Column("created_at", UTCDateTime(), nullable=False),
)


def normalise_url(url: str) -> str:
    """Accept the URL forms hosts hand out, and use the driver this package installs.

    Neon and most hosts give ``postgres://`` or ``postgresql://``; SQLAlchemy
    would pick psycopg2 for those, which is not a dependency here.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def _make_engine(url: str) -> Engine:
    url = normalise_url(url)
    if url in ("sqlite://", "sqlite:///:memory:"):
        # One shared in-memory database for every thread of the process.
        return create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    # Serverless: few connections, and check each before use - a scaled-to-zero
    # Neon endpoint drops idle connections.
    # prepare_threshold=None: never use server-side prepared statements, which
    # a pooled endpoint (Neon's "-pooler" host, PgBouncer) cannot guarantee
    # survive between transactions.
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=2,
        connect_args={"prepare_threshold": None},
    )


class Database:
    def __init__(self, url: str) -> None:
        self.engine = _make_engine(url)
        self._ready = False
        self._lock = threading.Lock()
        #: SQLite allows one writer at a time, and the in-memory database used
        #: in tests is a single shared connection that must never be used by
        #: two threads at once. So on SQLite every transaction is serialised
        #: here; Postgres keeps real concurrency (and row locks, see
        #: storage.SqlJobStore). Re-entrant, so a transaction may be opened
        #: while another on the same thread is already held.
        self._serial = threading.RLock() if self.engine.dialect.name == "sqlite" else None

    def _ensure_schema(self) -> None:
        if self._ready:
            return
        with self._lock:
            if not self._ready:
                if self.engine.dialect.name == "sqlite":
                    from sqlalchemy import event

                    @event.listens_for(self.engine, "connect")
                    def _fk_on(dbapi_connection, _record):  # pragma: no cover - trivial
                        dbapi_connection.execute("PRAGMA foreign_keys=ON")

                    # The listener only applies to new connections.
                    self.engine.dispose()
                metadata.create_all(self.engine)
                self._ready = True

    @contextmanager
    def begin(self) -> Iterator[Connection]:
        """A connection inside one transaction: committed on success, rolled back on error."""
        self._ensure_schema()
        if self._serial is None:
            with self.engine.begin() as connection:
                yield connection
            return
        with self._serial, self.engine.begin() as connection:
            yield connection


def audit(
    connection: Connection,
    event: str,
    *,
    user_id: str | None = None,
    subject_id: str | None = None,
    **detail: object,
) -> None:
    """Append one audit record, inside the caller's transaction.

    Inside, not beside: an audit row for something that was then rolled back
    would record an event that never happened. ``detail`` must be JSON-safe and
    must never include a password, a session token or a full question's
    answer - it is a log of *what happened*, not a second copy of the data.
    """
    connection.execute(
        audit_log.insert().values(
            at=dt.datetime.now(dt.UTC),
            event=event,
            user_id=user_id,
            subject_id=subject_id,
            detail=detail,
        )
    )
