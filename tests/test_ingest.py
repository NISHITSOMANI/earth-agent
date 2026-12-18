"""Ingestion logic that must be right before 10,574 granules are read.

Nothing here touches the network. The parts that do - opening a granule and
reading its window - are exercised by actually running the backfill and by the
coverage report; what is tested here is everything that decides *which* granule
goes where, because those are the mistakes that produce a complete-looking store
with a day's rainfall filed under the wrong date.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from earth_agent.data.ingest import (
    BBOX_MARGIN,
    DayRecord,
    IngestError,
    Ledger,
    _expected_days,
    _month_is_complete,
    granule_date_and_token,
    india_bbox,
    month_path,
    months_between,
)
from earth_agent.registry import get_registry


@pytest.fixture(scope="module")
def late():
    return get_registry().get("GPM_3IMERGDL")


@pytest.fixture(scope="module")
def final():
    return get_registry().get("GPM_3IMERGDF")


@pytest.fixture(scope="module")
def merra2():
    return get_registry().get("M2SDNXSLV")


def record(date: str, **kwargs) -> DayRecord:
    base = {
        "product": "GPM_3IMERGDL",
        "date": date,
        "granule_id": f"3B-DAY-L.MS.MRG.3IMERG.{date.replace('-', '')}-S000000-E235959.V07B.nc4",
        "version_token": "V07B",
        "n_cells": 88_506,
        "n_valid": 88_506,
        "mean_observations": 48.0,
        "ingested_at": "2026-12-15T12:00:00+00:00",
    }
    return DayRecord(**{**base, **kwargs})


# --- the India window --------------------------------------------------------


def test_the_bbox_covers_every_district():
    from earth_agent.data.boundaries import get_district_index

    west, south, east, north = india_bbox()
    for district in get_district_index():
        if district.bbox == (0.0, 0.0, 0.0, 0.0):
            continue
        assert west <= district.bbox[0] and district.bbox[2] <= east, district.district_id
        assert south <= district.bbox[1] and district.bbox[3] <= north, district.district_id


def test_the_bbox_is_derived_not_written_down():
    """A boundary change should move the window, not fall outside it."""
    tight = india_bbox(margin=0.0)
    loose = india_bbox(margin=1.0)
    assert loose[0] == pytest.approx(tight[0] - 1.0)
    assert loose[3] == pytest.approx(tight[3] + 1.0)
    # Leh is the northern edge; Kachchh the western.
    assert tight[3] == pytest.approx(37.088342)
    assert tight[0] == pytest.approx(68.177512)


def test_the_default_margin_is_several_imerg_cells(late):
    # Rounded, because 3 * 0.1 is 0.30000000000000004 and this is a claim about
    # cell counts, not about floats.
    assert round(BBOX_MARGIN / late.grid.resolution_lat_deg) >= 3


# --- matching a granule to a day ---------------------------------------------


def test_a_late_granule_yields_its_day_and_token(late):
    day, token = granule_date_and_token(
        late, "3B-DAY-L.MS.MRG.3IMERG.20240715-S000000-E235959.V07B.nc4"
    )
    assert day == dt.date(2024, 7, 15)
    assert token == "V07B"


def test_the_v07c_token_is_read_from_the_filename(late):
    _, token = granule_date_and_token(
        late, "3B-DAY-L.MS.MRG.3IMERG.20260303-S000000-E235959.V07C.nc4"
    )
    assert token == "V07C"


def test_late_and_final_filenames_do_not_match_each_other(late, final):
    """Final is "3B-DAY", Late is "3B-DAY-L". A pattern written for one matches
    nothing in the other, and an ingestion that matches nothing looks exactly
    like a quiet day."""
    final_id = "3B-DAY.MS.MRG.3IMERG.20250930-S000000-E235959.V07B.nc4"
    late_id = "3B-DAY-L.MS.MRG.3IMERG.20250930-S000000-E235959.V07B.nc4"
    assert granule_date_and_token(final, final_id) is not None
    assert granule_date_and_token(late, final_id) is None
    assert granule_date_and_token(late, late_id) is not None
    assert granule_date_and_token(final, late_id) is None


def test_a_merra2_granule_yields_its_day_and_stream(merra2):
    day, token = granule_date_and_token(merra2, "MERRA2_400.statD_2d_slv_Nx.20240715.nc4")
    assert day == dt.date(2024, 7, 15)
    assert token == "MERRA2_400"


def test_an_unrecognised_granule_is_skipped_not_guessed(late):
    """Guessing a date for an unparseable name would file a day's rainfall under
    the wrong date, which is worse than not ingesting it."""
    for bad in ("something-else.nc4", "", "3B-DAY-L.MS.MRG.3IMERG.nc4"):
        assert granule_date_and_token(late, bad) is None


def test_an_impossible_date_in_a_well_formed_name_is_rejected(late):
    assert (
        granule_date_and_token(late, "3B-DAY-L.MS.MRG.3IMERG.20240732-S000000-E235959.V07B.nc4")
        is None
    )


# --- which months, and which days in them ------------------------------------


def test_months_between_is_inclusive_at_both_ends():
    assert list(months_between(dt.date(2024, 11, 15), dt.date(2025, 2, 3))) == [
        (2024, 11),
        (2024, 12),
        (2025, 1),
        (2025, 2),
    ]


def test_months_between_handles_a_single_month():
    assert list(months_between(dt.date(2024, 7, 2), dt.date(2024, 7, 29))) == [(2024, 7)]


def test_months_between_crosses_a_year_boundary():
    assert list(months_between(dt.date(2024, 12, 31), dt.date(2025, 1, 1))) == [
        (2024, 12),
        (2025, 1),
    ]


def test_expected_days_fills_a_whole_month(late):
    days = _expected_days(late, 2024, 2, dt.date(2026, 12, 15))
    assert len(days) == 29  # a leap year
    assert days[0] == dt.date(2024, 2, 1)
    assert days[-1] == dt.date(2024, 2, 29)


def test_expected_days_is_clamped_to_the_record_start(late):
    """IMERG begins on 1998-01-01, so December 1997 holds nothing."""
    assert _expected_days(late, 1997, 12, dt.date(2026, 12, 15)) == []
    assert _expected_days(late, 1998, 1, dt.date(2026, 12, 15))[0] == dt.date(1998, 1, 1)


def test_expected_days_stops_where_a_finished_record_stops(final):
    """IMERG Final's last day is 2025-09-30. September is a short month for it,
    and October does not exist at all."""
    september = _expected_days(final, 2025, 9, dt.date(2026, 12, 15))
    assert september[-1] == dt.date(2025, 9, 30)
    assert _expected_days(final, 2025, 10, dt.date(2026, 12, 15)) == []


def test_expected_days_does_not_ask_for_the_future(late):
    """A live collection has no granule for tomorrow, and asking for one would
    make every run report a permanent gap."""
    today = dt.date(2026, 12, 15)
    days = _expected_days(late, 2026, 12, today)
    assert days[-1] == today


def test_month_path_is_stable_and_sorts_by_date():
    first = month_path("GPM_3IMERGDL", 2024, 7)
    assert first.name == "GPM_3IMERGDL_india_202407.nc4"
    assert first.parent.name == "2024"
    # Zero-padded, so a directory listing is in date order.
    assert month_path("GPM_3IMERGDL", 2024, 9).name < month_path("GPM_3IMERGDL", 2024, 10).name


# --- the ledger ---------------------------------------------------------------


def test_a_ledger_round_trips(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    written = [record("2024-07-01"), record("2024-07-02")]
    ledger.append(written)
    read_back = ledger.read()
    assert set(read_back) == {"2024-07-01", "2024-07-02"}
    assert read_back["2024-07-01"] == written[0]


def test_a_missing_ledger_reads_as_empty(tmp_path):
    assert Ledger(tmp_path / "nope.jsonl").read() == {}


def test_a_later_line_supersedes_an_earlier_one(tmp_path):
    """Re-ingesting a day appends rather than rewrites, so the newest line wins.
    This is what makes a re-version re-run (P1-10) safe."""
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append([record("2024-07-01", version_token="V07B")])
    ledger.append([record("2024-07-01", version_token="V07C")])
    assert ledger.read()["2024-07-01"].version_token == "V07C"


def test_a_truncated_last_line_does_not_make_the_crash_permanent(tmp_path):
    """A crash mid-append leaves half a line. Refusing to start because of it
    would turn a lost day into a lost backfill."""
    path = tmp_path / "ledger.jsonl"
    ledger = Ledger(path)
    ledger.append([record("2024-07-01"), record("2024-07-02")])
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"product": "GPM_3IMERGDL", "date": "2024-07-0')
    read_back = ledger.read()
    assert set(read_back) == {"2024-07-01", "2024-07-02"}


def test_a_line_with_unknown_fields_is_skipped_rather_than_crashing(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = Ledger(path)
    ledger.append([record("2024-07-01")])
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"date": "2024-07-02", "surprise": 1}) + "\n")
    assert set(ledger.read()) == {"2024-07-01"}


def test_appending_nothing_does_not_create_a_file(tmp_path):
    path = tmp_path / "ledger.jsonl"
    Ledger(path).append([])
    assert not path.exists()


def test_a_day_record_reports_its_own_coverage():
    full = record("2024-07-01")
    assert full.valid_fraction == 1.0
    assert full.day == dt.date(2024, 7, 1)
    partial = record("2024-07-02", n_valid=44_253)
    assert partial.valid_fraction == pytest.approx(0.5)


# --- resumability -------------------------------------------------------------


def test_a_month_is_complete_only_when_the_file_and_the_ledger_agree(tmp_path):
    """Trusting the file alone accepts a month written before a schema change;
    trusting the ledger alone accepts a record whose file was deleted."""
    path = tmp_path / "month.nc4"
    days = [dt.date(2024, 7, 1), dt.date(2024, 7, 2)]
    ledger = {day.isoformat(): record(day.isoformat()) for day in days}

    assert not _month_is_complete(path, days, ledger), "no file yet"
    path.write_bytes(b"not really netcdf, but present")
    assert _month_is_complete(path, days, ledger)

    short = {days[0].isoformat(): ledger[days[0].isoformat()]}
    assert not _month_is_complete(path, days, short), "the ledger is missing a day"


def test_a_month_with_nothing_expected_is_never_complete(tmp_path):
    path = tmp_path / "month.nc4"
    path.write_bytes(b"x")
    assert not _month_is_complete(path, [], {})


# --- the reader refuses a product it would mis-index --------------------------


def test_the_imerg_reader_refuses_a_product_with_the_other_dimension_order():
    """IMERG is (time, lon, lat) and MERRA-2 is (time, lat, lon). Reading one as
    the other transposes India onto the Pacific and raises nothing, so the
    reader checks rather than trusts."""
    from earth_agent.data.imerg import ImergReader

    with pytest.raises(IngestError, match="dim_order"):
        ImergReader("M2SDNXSLV")


def test_the_imerg_reader_accepts_both_runs():
    from earth_agent.data.imerg import ImergReader

    for short_name in ("GPM_3IMERGDL", "GPM_3IMERGDF"):
        reader = ImergReader(short_name)
        assert reader.product.short_name == short_name
        assert reader.primary_variable == "precipitation"
        assert reader.count_variable == "precipitation_cnt"


def test_the_window_is_expressed_in_coordinates_not_indices():
    """Index slices would hard-code the grid's origin; coordinate slices make a
    grid change show up as a wrong cell count rather than a shifted window."""
    from earth_agent.data.imerg import ImergReader

    lat_slice, lon_slice = ImergReader().window((68.0, 6.0, 98.0, 38.0))
    assert (lat_slice.start, lat_slice.stop) == (6.0, 38.0)
    assert (lon_slice.start, lon_slice.stop) == (68.0, 98.0)


def test_the_merra2_reader_refuses_imergs_dimension_order():
    from earth_agent.data.merra2 import Merra2Reader

    with pytest.raises(IngestError, match="dim_order"):
        Merra2Reader("GPM_3IMERGDL")


def test_the_merra2_reader_takes_its_variables_from_the_registry(merra2):
    """Adding a temperature variable should be a YAML change, not a code change."""
    from earth_agent.data.merra2 import Merra2Reader

    reader = Merra2Reader()
    served = {v.name for v in merra2.variables if v.query_variable}
    assert set(reader._variables) == served == {"T2MMEAN", "T2MMAX", "T2MMIN"}
    # TPRECMAX is in the file and deliberately not ingested: it is a maximum
    # rate, not a daily total, and rainfall comes from IMERG.
    assert "TPRECMAX" not in reader._variables


def test_merra2_has_no_observation_count_variable():
    """IMERG ships one; a reanalysis cannot. Reporting full coverage for MERRA-2
    as though it meant the same thing would be the wrong kind of reassuring."""
    from earth_agent.data.merra2 import Merra2Reader

    assert Merra2Reader().count_variable is None


# --- retrying through a transient upstream failure ---------------------------


def test_retry_succeeds_after_a_transient_failure():
    """The 29-year backfill crashed partway through on a real but transient
    NASA-side 502 ("Cannot get group info ... in URS"). Resumability meant no
    progress was lost, but a run should not need a human to restart it by hand
    for a problem that clears itself in seconds."""
    from earth_agent.data.ingest import _with_retry

    calls = {"count": 0}

    def flaky():
        calls["count"] += 1
        if calls["count"] < 3:
            raise RuntimeError('{"errors":["Cannot get group info ... 502."]}')
        return "ok"

    assert _with_retry(flaky, attempts=4) == "ok"
    assert calls["count"] == 3


def test_retry_gives_up_after_the_attempt_limit():
    """An outage that does not clear must still surface as a failure, not hang
    forever retrying something that will never succeed."""
    from earth_agent.data.ingest import _with_retry

    def always_fails():
        raise RuntimeError("permanent outage")

    with pytest.raises(RuntimeError, match="permanent outage"):
        _with_retry(always_fails, attempts=3)


def test_retry_does_not_catch_a_programming_error():
    """A KeyError or a TypeError is a bug in our own code, not a transient
    network problem, and retrying it would just hide the bug for three
    attempts before failing anyway."""
    from earth_agent.data.ingest import _with_retry

    def broken():
        raise KeyError("not a network problem")

    with pytest.raises(KeyError):
        _with_retry(broken, attempts=4)


# --- a hung read cannot hold an ingestion hostage ----------------------------


def test_a_hung_read_is_abandoned_at_the_timeout():
    """A single stuck HTTP read froze an ingestion for over twenty minutes with
    nothing written. Bounded now: the stuck read yields None, like a failed one,
    and the day is retried on the next run."""
    import threading
    import time

    from earth_agent.data.ingest import _read_batch

    release = threading.Event()

    def read(handle):
        if handle == "stuck":
            release.wait(30)
            return "late"
        return f"frame-{handle}"

    started = time.monotonic()
    try:
        results = _read_batch(read, ["a", "stuck", "b"], concurrency=3, timeout=0.5)
    finally:
        release.set()
    assert time.monotonic() - started < 5
    assert results == ["frame-a", None, "frame-b"]


def test_a_read_that_raises_yields_none_rather_than_failing_the_batch():
    from earth_agent.data.ingest import _read_batch

    def read(handle):
        if handle == "bad":
            raise OSError("connection reset")
        return handle.upper()

    assert _read_batch(read, ["x", "bad", "y"], concurrency=2, timeout=5) == ["X", None, "Y"]


def test_results_keep_the_order_of_their_handles():
    """Frames are matched to days by position; reordering them would file one
    day's rainfall under another day's date."""
    import time

    from earth_agent.data.ingest import _read_batch

    def read(handle):
        time.sleep(0.05 * (3 - handle))
        return handle

    assert _read_batch(read, [0, 1, 2], concurrency=3, timeout=5) == [0, 1, 2]


# --- a transient server-side read failure is retried, not given up on --------


def test_a_502_during_a_read_is_retried_and_can_still_succeed():
    """Found live: a nightly update run hit a real 502 from GES DISC reading a
    granule that read cleanly hours earlier. The CMR search/open/login calls
    already retried transient failures; the per-granule byte read did not."""
    import aiohttp

    from earth_agent.data.ingest import _read_one

    calls = {"count": 0}

    class FlakyReader:
        def read(self, handle, lat_slice, lon_slice):
            calls["count"] += 1
            if calls["count"] < 3:
                request_info = aiohttp.RequestInfo(
                    url="https://data.gesdisc.earthdata.nasa.gov/x.nc4",
                    method="GET",
                    headers={},
                    real_url="https://data.gesdisc.earthdata.nasa.gov/x.nc4",
                )
                raise aiohttp.ClientResponseError(
                    request_info, history=(), status=502, message="Bad Gateway"
                )
            return "the-dataset"

    result = _read_one(FlakyReader(), "handle", lat_slice=slice(None), lon_slice=slice(None))
    assert result == "the-dataset"
    assert calls["count"] == 3


def test_a_persistent_502_still_yields_none_not_a_crash():
    """An outage that outlasts the retry budget must still behave like any
    other unreadable granule: the day is skipped, not a failed ingestion."""
    import aiohttp

    from earth_agent.data.ingest import _read_one

    class AlwaysFails:
        def read(self, handle, lat_slice, lon_slice):
            request_info = aiohttp.RequestInfo(
                url="https://data.gesdisc.earthdata.nasa.gov/x.nc4",
                method="GET",
                headers={},
                real_url="https://data.gesdisc.earthdata.nasa.gov/x.nc4",
            )
            raise aiohttp.ClientResponseError(
                request_info, history=(), status=502, message="Bad Gateway"
            )

    assert _read_one(AlwaysFails(), "handle", lat_slice=slice(None), lon_slice=slice(None)) is None


def test_a_404_is_not_retried():
    """A 404 means the granule genuinely is not there - retrying three times
    would just waste the batch's time budget for the same answer."""
    import aiohttp

    from earth_agent.data.ingest import _read_one

    calls = {"count": 0}

    class NotFoundReader:
        def read(self, handle, lat_slice, lon_slice):
            calls["count"] += 1
            request_info = aiohttp.RequestInfo(
                url="https://data.gesdisc.earthdata.nasa.gov/x.nc4",
                method="GET",
                headers={},
                real_url="https://data.gesdisc.earthdata.nasa.gov/x.nc4",
            )
            raise aiohttp.ClientResponseError(
                request_info, history=(), status=404, message="Not Found"
            )

    assert NotFoundReader().read is not None
    assert _read_one(NotFoundReader(), "h", lat_slice=slice(None), lon_slice=slice(None)) is None
    assert calls["count"] == 1


def test_a_programming_error_during_a_read_is_not_retried_either():
    """A KeyError in our own reader code is a bug, not a network blip -
    retrying it three times would just hide it for longer before giving up."""
    from earth_agent.data.ingest import _read_one

    calls = {"count": 0}

    class BrokenReader:
        def read(self, handle, lat_slice, lon_slice):
            calls["count"] += 1
            raise KeyError("not a network problem")

    assert _read_one(BrokenReader(), "h", lat_slice=slice(None), lon_slice=slice(None)) is None
    assert calls["count"] == 1
