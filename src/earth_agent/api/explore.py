"""The explorer's API: the district map and district pages (ADR 0043).

* ``GET /api/explore/options`` - what can be mapped, and for which years.
* ``GET /api/explore/map`` - every district's answer for one variable and period.
* ``GET /api/explore/districts`` - every district's name and state, for search.
* ``GET /api/explore/districts/{id}`` - one district's page.

Every figure these return is a composed answer's (see
:mod:`earth_agent.agent.explore`), reached through the agent's public service
like every other route (ADR 0031); this module adds no number of its own. It
only caches: a map is 785 answers and about half a minute of work, so each
built page is kept in ``explore_cache`` under a stamp of what it was built
from, and served from there until the store moves on.

No sign-in is needed: these pages cost the reader nothing. Building an uncached
page is rate-limited per client and capped for everyone per day, because free
hosting has a CPU budget (ADR 0034).
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import select

from earth_agent.agent.service import (
    ExploreFailure,
    explore_check_map_request,
    explore_district,
    explore_districts,
    explore_has_district,
    explore_map,
    explore_options,
    explore_profile_variables,
    explore_stamp,
)
from earth_agent.api.db import Database, explore_cache
from earth_agent.api.errors import ApiError
from earth_agent.api.limits import client_key, count_events, note_event
from earth_agent.api.settings import ApiSettings

__all__ = ["EXPLORE_VERSION", "map_key", "router", "warm_maps"]

router = APIRouter()
logger = logging.getLogger(__name__)

#: Part of every cache stamp. Bump when what a page contains changes, so pages
#: built by older code are rebuilt rather than served.
EXPLORE_VERSION = 2

#: How long a store stamp is trusted before the store is read again.
_STAMP_TTL_S = 300.0

_stamp_lock = threading.Lock()
_stamp_cache: dict[tuple[str, ...], tuple[float, str]] = {}
_build_locks: dict[str, threading.Lock] = {}
_build_locks_guard = threading.Lock()


def _db(request: Request) -> Database:
    return request.app.state.db


def _settings(request: Request) -> ApiSettings:
    return request.app.state.settings


def store_stamp(variables: tuple[str, ...]) -> str:
    """The explorer version plus what the store holds, re-read at most every five minutes."""
    now = time.monotonic()
    with _stamp_lock:
        cached = _stamp_cache.get(variables)
        if cached is not None and now - cached[0] < _STAMP_TTL_S:
            return cached[1]
    stamp = f"v{EXPLORE_VERSION}|{explore_stamp(variables)}"
    with _stamp_lock:
        _stamp_cache[variables] = (now, stamp)
    return stamp


def map_key(variable: str, kind: str, year: int, month: int | None) -> str:
    return f"map:{variable}:{kind}:{year}:{month or ''}"


def _lock_for(key: str) -> threading.Lock:
    with _build_locks_guard:
        return _build_locks.setdefault(key, threading.Lock())


#: The last few pages served, kept in this process as well: a page read from
#: the database is about 400 KB of JSON from Neon, which is a few seconds.
_MEMORY_PAGES = 12
_memory: OrderedDict[str, tuple[str, dict[str, Any]]] = OrderedDict()
_memory_lock = threading.Lock()


def _remember(key: str, stamp: str, document: dict[str, Any]) -> None:
    with _memory_lock:
        _memory[key] = (stamp, document)
        _memory.move_to_end(key)
        while len(_memory) > _MEMORY_PAGES:
            _memory.popitem(last=False)


def _recall(key: str, stamp: str) -> dict[str, Any] | None:
    with _memory_lock:
        held = _memory.get(key)
        if held is None or held[0] != stamp:
            return None
        _memory.move_to_end(key)
        return held[1]


def _read(db: Database, key: str, stamp: str) -> dict[str, Any] | None:
    remembered = _recall(key, stamp)
    if remembered is not None:
        return remembered
    document = _read_db(db, key, stamp)
    if document is not None:
        _remember(key, stamp, document)
    return document


def _read_db(db: Database, key: str, stamp: str) -> dict[str, Any] | None:
    with db.begin() as connection:
        row = connection.execute(
            select(explore_cache.c.stamp, explore_cache.c.document).where(
                explore_cache.c.key == key
            )
        ).first()
    if row is None or row.stamp != stamp:
        return None
    return row.document


def _write(db: Database, key: str, stamp: str, document: dict[str, Any], seconds: float) -> None:
    _remember(key, stamp, document)
    with db.begin() as connection:
        connection.execute(explore_cache.delete().where(explore_cache.c.key == key))
        connection.execute(
            explore_cache.insert().values(
                key=key,
                stamp=stamp,
                document=document,
                seconds=seconds,
                created_at=dt.datetime.now(dt.UTC),
            )
        )


def _check_build_allowed(request: Request) -> None:
    db, settings = _db(request), _settings(request)
    if count_events(db, "explore_build", dt.timedelta(days=1)) >= (
        settings.global_explore_builds_per_day
    ):
        raise ApiError(
            503,
            "at_capacity",
            "this page has not been built yet, and earth-agent has built as many new pages "
            "today as its free hosting allows. Pages already built still open; please try this "
            "one again tomorrow.",
            headers={"Retry-After": "3600"},
        )
    client = f"explore_build:client:{client_key(request, settings)}"
    if count_events(db, client, dt.timedelta(hours=1)) >= (
        settings.explore_builds_per_client_per_hour
    ):
        raise ApiError(
            429,
            "rate_limited",
            "you have opened many pages that had not been built yet; please wait a little and "
            "try again",
            headers={"Retry-After": "600"},
        )
    note_event(db, "explore_build", client)


def cached_page(
    request: Request,
    response: Response,
    key: str,
    stamp: str,
    build: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """The page under ``key`` as built from ``stamp``: from the cache, or built now and kept."""
    db = _db(request)
    document = _read(db, key, stamp)
    if document is not None:
        response.headers["X-Explore-Cache"] = "hit"
        return document
    # One build per page at a time in this process: a second reader of a page
    # being built waits for it instead of building it again.
    with _lock_for(key):
        document = _read(db, key, stamp)
        if document is not None:
            response.headers["X-Explore-Cache"] = "hit"
            return document
        _check_build_allowed(request)
        started = time.perf_counter()
        try:
            document = build()
        except ExploreFailure as failure:
            raise ApiError(422, failure.code, str(failure)) from None
        try:
            _write(db, key, stamp, document, time.perf_counter() - started)
        except Exception:
            # Not caching it costs the next reader a rebuild; failing here
            # would cost this one the page. Logged, because it is a bug.
            logger.exception("could not cache explorer page %s", key)
            response.headers["X-Explore-Cache"] = "built-uncached"
            return document
    response.headers["X-Explore-Cache"] = "built"
    return document


# --- routes ------------------------------------------------------------------------------


@router.get("/explore/options")
def get_options() -> dict[str, Any]:
    return explore_options()


@router.get("/explore/map")
def get_map(
    request: Request,
    response: Response,
    variable: str = Query(..., max_length=32),
    kind: str = Query(..., max_length=16),
    year: int = Query(..., ge=1900, le=2200),
    month: int | None = Query(default=None, ge=1, le=12),
) -> dict[str, Any]:
    try:
        variable = explore_check_map_request(variable, kind, month)
    except ExploreFailure as failure:
        raise ApiError(422, failure.code, str(failure)) from None
    if kind != "month":
        month = None
    key = map_key(variable, kind, year, month)
    return cached_page(
        request,
        response,
        key,
        store_stamp((variable,)),
        lambda: explore_map(variable, kind, year, month),
    )


@router.get("/explore/districts")
def get_districts() -> dict[str, Any]:
    """Names only: what the search box offers. No figure."""
    return {"districts": explore_districts()}


@router.get("/explore/districts/{district_id:path}")
def get_district(request: Request, response: Response, district_id: str) -> dict[str, Any]:
    if not explore_has_district(district_id):
        raise ApiError(404, "district_not_found", "there is no district with this id")
    return cached_page(
        request,
        response,
        f"district:{district_id}",
        store_stamp(explore_profile_variables()),
        lambda: explore_district(district_id),
    )


# --- warming the cache -------------------------------------------------------------------


def warm_maps(db: Database, *, log=print) -> list[str]:
    """Build the newest month and monsoon map for every variable, if not already built.

    Run by the nightly update after the store moves on (ADR 0043), so the
    first reader of a new day's maps does not wait half a minute for them, and
    so the work is done on the owner's machine rather than on free hosting's
    CPU budget. Returns the keys it built.
    """
    built: list[str] = []
    for variable in explore_options()["variables"]:
        name = variable["value"]
        stamp = store_stamp((name,))
        last = variable["last_month"]
        wanted = [
            ("month", last["year"], last["month"]),
            ("monsoon", variable["last_monsoon"], None),
        ]
        for kind, year, month in wanted:
            key = map_key(name, kind, year, month)
            if _read(db, key, stamp) is not None:
                log(f"  {key}: already built")
                continue
            started = time.perf_counter()
            try:
                document = explore_map(name, kind, year, month)
            except ExploreFailure as failure:
                log(f"  {key}: not built - {failure.code}: {failure}")
                continue
            seconds = time.perf_counter() - started
            _write(db, key, stamp, document, seconds)
            built.append(key)
            log(f"  {key}: built in {seconds:.0f}s ({document['counts']})")
    return built
