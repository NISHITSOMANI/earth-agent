"""The explorer's routes (ADR 0043): caching, its stamp, its limits and its errors.

The pages themselves are tested in tests/test_explore.py. Here the service
functions are replaced, so what is under test is only what the API adds:
serving a built page from the cache, rebuilding when the store moves on, and
refusing to build too many pages on free hosting.
"""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from earth_agent.agent import service  # noqa: E402
from earth_agent.api import explore as explore_api  # noqa: E402
from earth_agent.api.app import create_app  # noqa: E402
from earth_agent.api.settings import ApiSettings  # noqa: E402


@pytest.fixture
def stamp(monkeypatch):
    """The store's state, as the test says it is."""
    state = {"stamp": "2025-12-31|2023-07-01"}
    monkeypatch.setattr(explore_api, "explore_stamp", lambda variables: state["stamp"])
    explore_api._stamp_cache.clear()
    explore_api._memory.clear()
    yield state
    explore_api._stamp_cache.clear()
    explore_api._memory.clear()


@pytest.fixture
def builds(monkeypatch):
    calls: list[tuple] = []

    def fake_map(variable, kind, year, month):
        calls.append((variable, kind, year, month))
        if year == 2026:
            raise service.ExploreFailure("period_not_complete", "the period has not ended yet")
        return {"variable": variable, "kind": kind, "year": year, "districts": []}

    monkeypatch.setattr(explore_api, "explore_map", fake_map)
    monkeypatch.setattr(
        explore_api,
        "explore_district",
        lambda district_id: {"district": {"district_id": district_id}},
    )
    return calls


def _client(**settings) -> TestClient:
    app = create_app(ApiSettings(environment="test", database_url="sqlite://", **settings))
    return TestClient(app, raise_server_exceptions=False)


def _map(client: TestClient, **params):
    query = {"variable": "precipitation", "kind": "month", "year": 2025, "month": 8, **params}
    return client.get("/api/explore/map", params=query)


def test_a_map_is_built_once_and_then_served_from_the_cache(stamp, builds):
    client = _client()
    first = _map(client)
    assert first.status_code == 200, first.text
    assert first.headers["X-Explore-Cache"] == "built"
    second = _map(client)
    assert second.headers["X-Explore-Cache"] == "hit"
    assert second.json() == first.json()
    assert len(builds) == 1


def test_no_sign_in_is_needed(stamp, builds):
    assert _map(_client()).status_code == 200
    assert _client().get("/api/explore/districts/gujarat/surat").status_code == 200


def test_a_new_day_in_the_store_means_the_map_is_built_again(stamp, builds):
    client = _client()
    _map(client)
    stamp["stamp"] = "2026-01-01|2023-07-01"
    explore_api._stamp_cache.clear()
    again = _map(client)
    assert again.headers["X-Explore-Cache"] == "built"
    assert len(builds) == 2


def test_a_refused_period_is_a_422_with_the_refusal_code_and_is_not_cached(stamp, builds):
    client = _client()
    for _ in range(2):
        response = _map(client, year=2026)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "period_not_complete"
    assert len(builds) == 2


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"variable": "humidity"}, "bad_variable"),
        ({"kind": "decade"}, "bad_period_kind"),
        ({"month": None}, "bad_month"),
    ],
)
def test_a_malformed_request_is_a_422_and_builds_nothing(stamp, builds, params, code):
    query = {"variable": "precipitation", "kind": "month", "year": 2025, "month": 8, **params}
    query = {k: v for k, v in query.items() if v is not None}
    response = _client().get("/api/explore/map", params=query)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code
    assert builds == []


def test_a_monsoon_map_ignores_a_month(stamp, builds):
    client = _client()
    _map(client, kind="monsoon", month=3)
    _map(client, kind="monsoon", month=7)
    assert builds == [("precipitation", "monsoon", 2025, None)]


def test_a_client_may_build_only_so_many_new_pages_an_hour(stamp, builds):
    client = _client(explore_builds_per_client_per_hour=2)
    assert _map(client, month=1).status_code == 200
    assert _map(client, month=2).status_code == 200
    limited = _map(client, month=3)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    # Pages already built still open.
    assert _map(client, month=1).headers["X-Explore-Cache"] == "hit"


def test_everyone_together_may_build_only_so_many_pages_a_day(stamp, builds):
    client = _client(global_explore_builds_per_day=1)
    assert _map(client, month=1).status_code == 200
    capped = _map(client, month=2)
    assert capped.status_code == 503
    assert capped.json()["error"]["code"] == "at_capacity"


def test_the_district_list_holds_names_and_no_figures(stamp):
    response = _client().get("/api/explore/districts")
    assert response.status_code == 200
    districts = response.json()["districts"]
    assert len(districts) > 700
    surat = next(d for d in districts if d["district_id"] == "gujarat/surat")
    assert surat == {
        "district_id": "gujarat/surat",
        "name": "Surat",
        "state": "Gujarat",
        "answerable": True,
    }


def test_an_unknown_district_page_is_a_404(stamp, builds):
    response = _client().get("/api/explore/districts/nowhere/at-all")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "district_not_found"


def test_a_district_page_id_may_contain_a_slash(stamp, builds):
    response = _client().get("/api/explore/districts/maharashtra/pune")
    assert response.status_code == 200
    assert response.json() == {"district": {"district_id": "maharashtra/pune"}}


def test_the_nightly_warm_up_builds_the_newest_maps_once(stamp, builds, monkeypatch):
    monkeypatch.setattr(
        explore_api,
        "explore_options",
        lambda: {
            "variables": [
                {
                    "value": "precipitation",
                    "last_month": {"year": 2025, "month": 11},
                    "last_monsoon": 2025,
                }
            ]
        },
    )
    monkeypatch.setattr(
        explore_api,
        "explore_map",
        lambda variable, kind, year, month: {"kind": kind, "counts": {"ok": 1}},
    )
    client = _client()
    db = client.app.state.db
    built = explore_api.warm_maps(db, log=lambda _: None)
    assert built == ["map:precipitation:month:2025:11", "map:precipitation:monsoon:2025:"]
    assert explore_api.warm_maps(db, log=lambda _: None) == []
    # And a reader then gets the warmed page from the cache.
    response = _map(client, month=11)
    assert response.headers["X-Explore-Cache"] == "hit"


def test_a_page_that_cannot_be_cached_is_still_served(stamp, builds, monkeypatch):
    def broken(*_args, **_kwargs):
        raise TypeError("Object of type date is not JSON serializable")

    monkeypatch.setattr(explore_api, "_write", broken)
    response = _map(_client())
    assert response.status_code == 200
    assert response.headers["X-Explore-Cache"] == "built-uncached"
