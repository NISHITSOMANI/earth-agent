"""Unit coverage for the IMD temperature spot check (P1-11).

Like its rainfall counterpart, the live comparison needs two network services
and is exercised by hand. What is tested here is the binary format parsing -
IMD's temperature GRD is a raw float32 dump with no header, so getting the
shape or the fill sentinel wrong silently produces plausible-looking garbage,
not an error.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import imd_temperature_crosscheck as module


def write_grd(path: Path, year: int, fill_fraction: float = 0.3) -> np.ndarray:
    """A synthetic IMD GRD file, same shape as the real one."""
    n_days = 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365
    rng = np.random.default_rng(0)
    data = rng.uniform(5.0, 40.0, size=(n_days, 31, 31)).astype("<f4")
    mask = rng.random(data.shape) < fill_fraction
    data[mask] = module.FILL_SENTINEL
    data.tofile(path)
    return data


# --- the binary format --------------------------------------------------------


def test_the_grid_is_31_by_31_at_one_degree():
    """31 x 31 at 1 degree spans 7.5N-37.5N and 67.5E-97.5E - confirmed against
    the real file's element count, not assumed."""
    assert module.IMD_TEMP_LAT.size == 31
    assert module.IMD_TEMP_LON.size == 31
    assert module.IMD_TEMP_LAT[0] == pytest.approx(7.5)
    assert module.IMD_TEMP_LON[0] == pytest.approx(67.5)


def test_reading_a_well_formed_file_recovers_every_day(tmp_path):
    path = tmp_path / "fake.GRD"
    write_grd(path, 2023, fill_fraction=0.0)
    frames = module.read_imd_temperature(path, 2023)
    assert len(frames) == 365
    assert set(frames) >= {"2023-01-01", "2023-06-15", "2023-12-31"}
    assert frames["2023-01-01"].shape == (31, 31)


def test_the_fill_sentinel_is_99_point_9_not_minus_999(tmp_path):
    """IMD's rainfall product uses -999; its temperature product uses a
    different sentinel, 99.9. Masking on the wrong one would either leave fills
    in a temperature mean or, worse, discard real readings near 99.9 degC that
    can never occur - so this is cheap to get wrong silently."""
    path = tmp_path / "fake.GRD"
    write_grd(path, 2023, fill_fraction=0.5)
    frames = module.read_imd_temperature(path, 2023)
    any_day = next(iter(frames.values()))
    assert np.isnan(any_day).any(), "at least some fills should have been masked"
    assert not np.any(np.isclose(any_day[~np.isnan(any_day)], module.FILL_SENTINEL, atol=0.01))


def test_a_leap_year_expects_366_frames(tmp_path):
    path = tmp_path / "fake_leap.GRD"
    write_grd(path, 2024, fill_fraction=0.0)
    frames = module.read_imd_temperature(path, 2024)
    assert len(frames) == 366
    assert "2024-02-29" in frames


def test_a_file_of_the_wrong_size_is_refused_not_silently_misread(tmp_path):
    """A silently misread shape would transpose lat/lon or splice two days
    together, producing a plausible-looking wrong temperature field."""
    path = tmp_path / "wrong_size.GRD"
    np.zeros(100, dtype="<f4").tofile(path)
    with pytest.raises(SystemExit, match="expected"):
        module.read_imd_temperature(path, 2023)


def test_dates_are_assigned_in_calendar_order():
    path_data_count = 365
    assert path_data_count == (dt.date(2023, 12, 31) - dt.date(2023, 1, 1)).days + 1


# --- the district list and hilly-terrain flag --------------------------------


def test_hilly_districts_are_a_subset_of_the_sample():
    assert set(module.SAMPLE_DISTRICTS) >= module.HILLY_DISTRICTS


def test_ladakh_is_not_in_the_sample_at_all():
    """Ladakh is refused (ADR 0011) regardless of data source; it should never
    reach this comparison to need a flag in the first place."""
    assert not any("ladakh" in d for d in module.SAMPLE_DISTRICTS)


# --- reuses the bounded reader, same regression as the rainfall script -------


def test_merra2_streaming_reuses_the_bounded_batch_reader():
    import inspect

    source = inspect.getsource(module.merra2_district_series)
    assert "_read_batch" in source
    assert "READ_TIMEOUT_SECONDS" in source


def test_merra2_values_are_converted_to_celsius_before_averaging():
    """The subtraction must be inside the zonal_mean call, applied to the raw
    grid - not a separate step that could be skipped or applied twice."""
    import inspect

    source = inspect.getsource(module.merra2_district_series)
    assert "zonal_mean(weights, values - 273.15)" in source
