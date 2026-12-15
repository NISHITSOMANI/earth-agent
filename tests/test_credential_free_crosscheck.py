"""Unit coverage for the parts of the P1-12 cross-check that need no network.

The tool itself streams from two live services (IMD's anonymous HTTPS endpoint
and Earthdata) and is exercised by hand, as the research and ADR 0014 describe.
What is tested here is the arithmetic around it: the fill-value masking, the
agreement statistics, and the district list it evaluates against.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import credential_free_crosscheck as module
from earth_agent.data.boundaries import get_district_index

# --- the sample district list -------------------------------------------------


def test_every_sample_district_exists_and_is_answerable():
    """A refused district in this list would make the comparison claim
    something about a district we cannot otherwise answer for at all."""
    index = get_district_index()
    for district_id in module.SAMPLE_DISTRICTS:
        district = index.get(district_id)
        assert district.status.answerable, district_id


def test_the_sample_excludes_districts_carrying_the_leh_caveat():
    """IMD's mask reproduces the unadministered-territory problem rather than
    solving it (ADR 0014); the sample is chosen to not need that caveat at all,
    so the comparison is not confounded by it."""
    index = get_district_index()
    for district_id in module.SAMPLE_DISTRICTS:
        assert not index.get(district_id).caveats, district_id


def test_there_are_ten_districts_spanning_distinct_regimes():
    assert len(module.SAMPLE_DISTRICTS) == 10
    assert len(set(module.SAMPLE_DISTRICTS)) == 10


def test_the_period_is_the_2023_monsoon_a_completed_year():
    """ADR 0014: IMD is a historical validation reference for completed years
    only, never a real-time comparison."""
    import datetime as dt

    assert dt.date(2023, 6, 1) == module.PERIOD_START
    assert dt.date(2023, 9, 30) == module.PERIOD_END
    assert module.PERIOD_END.year < 2026  # comfortably a completed year


# --- agreement statistics -----------------------------------------------------


def test_identical_series_show_perfect_agreement():
    days = [f"2023-06-{d:02d}" for d in range(1, 21)]
    series = dict.fromkeys(days, 5.0)
    stats = module.agreement_stats(series, series)
    assert stats["bias_pct"] == pytest.approx(0.0)
    assert stats["rmse_mm"] == pytest.approx(0.0)


def test_a_constant_offset_shows_up_as_bias_not_as_poor_correlation():
    days = [f"2023-06-{d:02d}" for d in range(1, 21)]
    base = {day: float(index) for index, day in enumerate(days)}
    offset = {day: value + 10.0 for day, value in base.items()}
    stats = module.agreement_stats(base, offset)
    assert stats["correlation"] == pytest.approx(1.0, abs=1e-9)
    assert stats["bias_pct"] > 0


def test_only_overlapping_days_are_compared():
    """A day present in one series and not the other must not silently count
    as agreement or as disagreement - it is simply not part of the comparison."""
    common_days = [f"2023-06-{d:02d}" for d in range(1, 12)]
    imd = {day: 5.0 for day in ["2023-05-30", *common_days]}
    imerg = {day: 6.0 for day in [*common_days, "2023-06-12"]}
    stats = module.agreement_stats(imd, imerg)
    assert stats["n_days"] == len(common_days)


def test_too_few_overlapping_days_is_reported_not_silently_computed():
    """A correlation over three points is not a correlation worth publishing."""
    imd = {"2023-06-01": 5.0, "2023-06-02": 6.0}
    imerg = {"2023-06-01": 5.5, "2023-06-02": 6.5}
    stats = module.agreement_stats(imd, imerg)
    assert "note" in stats
    assert "correlation" not in stats


def test_bias_is_signed_towards_the_second_series():
    """bias_pct is (imerg - imd) / imd: positive means IMERG runs wetter."""
    days = [f"2023-06-{d:02d}" for d in range(1, 11)]
    imd = dict.fromkeys(days, 10.0)
    imerg_wetter = dict.fromkeys(days, 11.0)
    imerg_drier = dict.fromkeys(days, 9.0)
    assert module.agreement_stats(imd, imerg_wetter)["bias_pct"] > 0
    assert module.agreement_stats(imd, imerg_drier)["bias_pct"] < 0


# --- IMD fill-value masking ---------------------------------------------------


def test_imd_fill_values_are_masked_to_nan(tmp_path):
    """IMD's sentinel is -999, and it is not declared as a NetCDF _FillValue
    attribute (confirmed against the real file), so it has to be masked
    explicitly or it silently enters a district mean as -999 mm of rainfall."""
    import xarray as xr

    path = tmp_path / "fake_imd.nc"
    dataset = xr.Dataset(
        {
            "RAINFALL": (
                ("TIME", "LATITUDE", "LONGITUDE"),
                np.array([[[5.0, -999.0], [-999.0, 3.0]]]),
            )
        },
        coords={
            "TIME": [44562.0],
            "LATITUDE": [10.0, 10.25],
            "LONGITUDE": [70.0, 70.25],
        },
    )
    dataset["TIME"].attrs["units"] = "days since 1900-12-31 00:00:00"
    dataset.to_netcdf(path)

    _lats, _lons, _dates, values = module.read_imd(path)
    assert np.isnan(values[0, 0, 1])
    assert np.isnan(values[0, 1, 0])
    assert values[0, 0, 0] == pytest.approx(5.0)
    assert values[0, 1, 1] == pytest.approx(3.0)


def test_imd_time_decodes_against_its_stated_origin(tmp_path):
    """1900-12-31 is IMD's own declared origin, not an assumption - decoding
    against the wrong origin would silently shift every day's rainfall onto
    the wrong date."""
    import datetime as dt

    import xarray as xr

    path = tmp_path / "fake_imd_time.nc"
    # 2023-06-01 is 44713 days after 1900-12-31.
    days_since_origin = (dt.date(2023, 6, 1) - dt.date(1900, 12, 31)).days
    dataset = xr.Dataset(
        {"RAINFALL": (("TIME", "LATITUDE", "LONGITUDE"), np.array([[[1.0]]]))},
        coords={"TIME": [float(days_since_origin)], "LATITUDE": [10.0], "LONGITUDE": [70.0]},
    )
    dataset["TIME"].attrs["units"] = "days since 1900-12-31 00:00:00"
    dataset.to_netcdf(path)

    _lats, _lons, dates, _values = module.read_imd(path)
    assert dates[0] == dt.date(2023, 6, 1)


# --- the IMD zonal path, end to end on a synthetic grid ----------------------


def test_imd_district_series_returns_series_and_weights_for_the_period():
    """Calls the function main() calls, with the shape main() unpacks. A refactor
    once changed this return value and only a live run caught it."""
    import datetime as dt

    from shapely import box

    from earth_agent.data.boundaries import District, DistrictStatus

    district = District(
        district_id="test/square",
        name="Square",
        state="Test",
        state_raw="TEST",
        dist_lgd=1,
        state_lgd=1,
        stcode11="",
        dtcode11="",
        year_stat="",
        geometry_hash="x",
        bbox=(70.0, 10.0, 70.5, 10.5),
        area_deg2=0.25,
        status=DistrictStatus.AVAILABLE,
    )
    lats = np.array([10.125, 10.375, 10.625])
    lons = np.array([70.125, 70.375, 70.625])
    dates = [dt.date(2023, 5, 31), dt.date(2023, 6, 1), dt.date(2023, 6, 2)]
    values = np.full((3, 3, 3), 4.0)

    series, weights = module.imd_district_series(
        lats, lons, dates, values, [district], {"test/square": box(70.0, 10.0, 70.5, 10.5)}
    )
    # 31 May is outside the 2023 monsoon period and must not appear.
    assert set(series["test/square"]) == {"2023-06-01", "2023-06-02"}
    assert series["test/square"]["2023-06-01"] == pytest.approx(4.0)
    assert weights.cells_for("test/square") == 4


# --- a hung granule read cannot hang this script either -----------------------


def test_imerg_streaming_reuses_the_bounded_batch_reader():
    """An earlier run of this exact script hung indefinitely on one stuck HTTP
    read: the hand-written loop predated READ_TIMEOUT_SECONDS. It must use the
    same bounded reader the production ingestion path uses, not a second,
    unbounded copy of the same logic."""
    import inspect

    source = inspect.getsource(module.imerg_district_series)
    assert "_read_batch" in source
    assert "READ_TIMEOUT_SECONDS" in source
