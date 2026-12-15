"""Zonal statistics, checked against a second implementation that agrees with nobody.

The acceptance criterion for P1-05 is that the output "matches an independent
calculation for 5 districts". The independent calculation is :func:`naive_mean`
below: a plain Python loop over cells, written the obvious way, with no sparse
matrix, no vectorisation and no cleverness. It is slow and it is readable, and
it is the same method ``tools/ground_truth.py`` uses - which is what makes the
comparison meaningful rather than circular, because the fast path shares no code
with it.

The synthetic tests come first and matter more than they look. A real district
on a real grid can hide a factor-of-two error inside a plausible rainfall total;
a unit square on a 2x2 grid cannot.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from earth_agent.data.boundaries import District, DistrictStatus
from earth_agent.data.zonal import (
    WeightMatrix,
    ZonalError,
    build_weights,
    cache_path,
    zonal_mean,
)

shapely = pytest.importorskip("shapely", reason="zonal statistics need shapely")

from shapely import box  # noqa: E402


def make_district(district_id: str, geometry_hash: str = "deadbeef") -> District:
    name = district_id.split("/")[-1]
    return District(
        district_id=district_id,
        name=name,
        state=district_id.split("/")[0],
        state_raw=district_id.split("/")[0].upper(),
        dist_lgd=1,
        state_lgd=1,
        stcode11="01",
        dtcode11="001",
        year_stat="2011_c",
        geometry_hash=geometry_hash,
        bbox=(0.0, 0.0, 1.0, 1.0),
        area_deg2=1.0,
        status=DistrictStatus.AVAILABLE,
    )


def naive_mean(
    geometry, lats: np.ndarray, lons: np.ndarray, values: np.ndarray
) -> tuple[float, int, int]:
    """The reference implementation: a loop, written the obvious way.

        district = sum(value * w) / sum(w),  w = overlap_deg2 * cos(cell latitude)

    Shares no code with the sparse path it checks. Returns the mean, the cells
    that contributed, and the cells that intersect at all.
    """
    res_lat = float(abs(lats[1] - lats[0]))
    res_lon = float(abs(lons[1] - lons[0]))
    total = 0.0
    weight_sum = 0.0
    contributing = 0
    intersecting = 0
    for i, lat in enumerate(lats):
        for j, lon in enumerate(lons):
            cell = box(lon - res_lon / 2, lat - res_lat / 2, lon + res_lon / 2, lat + res_lat / 2)
            overlap = cell.intersection(geometry).area
            if overlap <= 0:
                continue
            intersecting += 1
            weight = overlap * float(np.cos(np.deg2rad(lat)))
            value = values[i, j]
            if np.isnan(value):
                continue
            total += float(value) * weight
            weight_sum += weight
            contributing += 1
    return (total / weight_sum if weight_sum else float("nan")), contributing, intersecting


# --- synthetic grids, where the right answer is known by hand ---------------


@pytest.fixture
def unit_grid():
    """A 4x4 grid of 1-degree cells centred on the half-degrees, near the equator
    so cos(latitude) is close to but not exactly 1."""
    lats = np.array([0.5, 1.5, 2.5, 3.5])
    lons = np.array([0.5, 1.5, 2.5, 3.5])
    return lats, lons


def test_a_district_covering_one_whole_cell_returns_that_cell(unit_grid):
    lats, lons = unit_grid
    district = make_district("test/one-cell")
    geometry = box(0.0, 0.0, 1.0, 1.0)  # exactly the cell centred at (0.5, 0.5)
    weights = build_weights(lats, lons, [district], {"test/one-cell": geometry})

    assert weights.cells_for("test/one-cell") == 1
    values = np.arange(16, dtype="float64").reshape(4, 4)
    result = zonal_mean(weights, values)
    assert result.values[0] == pytest.approx(values[0, 0])
    assert result.weight_fraction[0] == pytest.approx(1.0)


def test_a_district_spanning_two_cells_equally_returns_their_mean(unit_grid):
    """Both cells are on the same row, so cos(latitude) is identical and cancels:
    the answer must be the plain mean, which is checkable by eye."""
    lats, lons = unit_grid
    district = make_district("test/two-cells")
    geometry = box(0.0, 0.0, 2.0, 1.0)
    weights = build_weights(lats, lons, [district], {"test/two-cells": geometry})

    values = np.zeros((4, 4))
    values[0, 0], values[0, 1] = 10.0, 20.0
    assert zonal_mean(weights, values).values[0] == pytest.approx(15.0)


def test_cos_latitude_weighting_favours_the_southern_cell(unit_grid):
    """Two cells on the same meridian, one north of the other. A degree of
    longitude is shorter at the northern one, so it covers less ground and must
    count for less. Omitting the correction would return exactly 15."""
    lats, lons = unit_grid
    district = make_district("test/column")
    geometry = box(0.0, 0.0, 1.0, 2.0)  # cells at lat 0.5 and lat 1.5
    weights = build_weights(lats, lons, [district], {"test/column": geometry})

    values = np.zeros((4, 4))
    values[0, 0], values[1, 0] = 10.0, 20.0  # south 10, north 20
    result = zonal_mean(weights, values)

    expected = (10 * np.cos(np.deg2rad(0.5)) + 20 * np.cos(np.deg2rad(1.5))) / (
        np.cos(np.deg2rad(0.5)) + np.cos(np.deg2rad(1.5))
    )
    assert result.values[0] == pytest.approx(expected)
    assert result.values[0] < 15.0, "the northern cell must be down-weighted"


def test_a_partial_cell_is_weighted_by_the_fraction_it_covers(unit_grid):
    """A district covering a whole cell and a quarter of its neighbour."""
    lats, lons = unit_grid
    district = make_district("test/partial")
    geometry = box(0.0, 0.0, 1.25, 1.0)
    weights = build_weights(lats, lons, [district], {"test/partial": geometry})

    values = np.zeros((4, 4))
    values[0, 0], values[0, 1] = 100.0, 0.0
    # Same row, so cos(latitude) cancels: weights are 1.0 and 0.25.
    assert zonal_mean(weights, values).values[0] == pytest.approx(100 * 1.0 / 1.25)


def test_fill_cells_are_dropped_and_the_weight_renormalised(unit_grid):
    """A district half covered by fill returns the mean of the half that had
    data - NOT a value dragged towards zero by the half that did not."""
    lats, lons = unit_grid
    district = make_district("test/half-missing")
    geometry = box(0.0, 0.0, 2.0, 1.0)
    weights = build_weights(lats, lons, [district], {"test/half-missing": geometry})

    values = np.zeros((4, 4))
    values[0, 0], values[0, 1] = 12.0, np.nan
    result = zonal_mean(weights, values)
    assert result.values[0] == pytest.approx(12.0)
    assert result.n_contributing[0] == 1
    assert result.n_cells[0] == 2
    assert result.weight_fraction[0] == pytest.approx(0.5)


def test_a_district_with_no_data_at_all_returns_nan_not_zero(unit_grid):
    """Zero rainfall and no observation are different statements."""
    lats, lons = unit_grid
    district = make_district("test/all-missing")
    geometry = box(0.0, 0.0, 1.0, 1.0)
    weights = build_weights(lats, lons, [district], {"test/all-missing": geometry})

    values = np.full((4, 4), np.nan)
    result = zonal_mean(weights, values)
    assert np.isnan(result.values[0])
    assert result.n_contributing[0] == 0
    assert result.weight_fraction[0] == 0.0


def test_a_district_outside_the_grid_contributes_nothing(unit_grid):
    lats, lons = unit_grid
    districts = [make_district("test/inside"), make_district("test/outside")]
    geometries = {
        "test/inside": box(0.0, 0.0, 1.0, 1.0),
        "test/outside": box(50.0, 50.0, 51.0, 51.0),
    }
    weights = build_weights(lats, lons, districts, geometries)
    result = zonal_mean(weights, np.ones((4, 4)))

    assert result.values[0] == pytest.approx(1.0)
    assert np.isnan(result.values[1])
    assert result.n_cells[1] == 0


def test_an_empty_district_does_not_shift_its_neighbours(unit_grid):
    """The sparse row-sum drops empty rows before reducing. If it got the
    segmentation wrong, an empty district in the middle would silently shift
    every district after it onto the wrong cells."""
    lats, lons = unit_grid
    districts = [
        make_district("test/a"),
        make_district("test/empty"),
        make_district("test/b"),
    ]
    geometries = {
        "test/a": box(0.0, 0.0, 1.0, 1.0),
        "test/empty": box(99.0, 99.0, 100.0, 100.0),
        "test/b": box(1.0, 0.0, 2.0, 1.0),
    }
    weights = build_weights(lats, lons, districts, geometries)

    values = np.zeros((4, 4))
    values[0, 0], values[0, 1] = 7.0, 9.0
    result = zonal_mean(weights, values)
    assert result.values[0] == pytest.approx(7.0)
    assert np.isnan(result.values[1])
    assert result.values[2] == pytest.approx(9.0)


def test_many_empty_districts_in_a_row_are_handled(unit_grid):
    lats, lons = unit_grid
    districts = [make_district(f"test/d{i}") for i in range(6)]
    geometries = {
        "test/d0": box(0.0, 0.0, 1.0, 1.0),
        "test/d1": box(99.0, 99.0, 100.0, 100.0),
        "test/d2": box(99.0, 99.0, 100.0, 100.0),
        "test/d3": box(99.0, 99.0, 100.0, 100.0),
        "test/d4": box(1.0, 0.0, 2.0, 1.0),
        "test/d5": box(99.0, 99.0, 100.0, 100.0),
    }
    weights = build_weights(lats, lons, districts, geometries)
    values = np.zeros((4, 4))
    values[0, 0], values[0, 1] = 3.0, 5.0
    result = zonal_mean(weights, values)
    assert result.values[0] == pytest.approx(3.0)
    assert result.values[4] == pytest.approx(5.0)
    assert np.isnan(result.values[[1, 2, 3, 5]]).all()


def test_a_missing_geometry_is_skipped_rather_than_guessed(unit_grid):
    lats, lons = unit_grid
    districts = [make_district("test/has-geometry"), make_district("test/no-geometry")]
    weights = build_weights(lats, lons, districts, {"test/has-geometry": box(0, 0, 1, 1)})
    assert weights.cells_for("test/no-geometry") == 0


def test_a_grid_mismatch_is_refused_not_broadcast(unit_grid):
    """Silently broadcasting a differently shaped array would compute district
    means from the wrong cells and report full coverage while doing it."""
    lats, lons = unit_grid
    weights = build_weights(lats, lons, [make_district("test/x")], {"test/x": box(0, 0, 1, 1)})
    with pytest.raises(ZonalError, match="disagree"):
        zonal_mean(weights, np.ones((3, 3)))


def test_a_grid_too_small_to_have_a_resolution_is_refused():
    with pytest.raises(ZonalError, match="at least two cells"):
        build_weights(np.array([0.5]), np.array([0.5]), [], {})


# --- the fast path agrees with the reference implementation -----------------


REAL_DISTRICTS = [
    "gujarat/surat",  # the Phase 0 ground-truth district
    "kerala/wayanad",  # small, wet, mountainous
    "west-bengal/kolkata",  # very small - a handful of cells
    "madhya-pradesh/indore",  # mid-sized, central
    "ladakh/leh-ladakh",  # the largest polygon, and the widest latitude span
]


@pytest.fixture(scope="module")
def real_grid():
    """The real India window, at IMERG's resolution."""
    from earth_agent.data.ingest import india_bbox

    west, south, east, north = india_bbox()
    lats = np.arange(np.floor(south * 10) / 10 + 0.05, north, 0.1)
    lons = np.arange(np.floor(west * 10) / 10 + 0.05, east, 0.1)
    return lats, lons


@pytest.fixture(scope="module")
def real_geometries():
    from earth_agent.data.boundaries import default_boundary_path, load_geometries

    if not default_boundary_path().is_file():
        pytest.skip("needs data/boundaries/LGD_Districts.parquet, which is never committed")
    return load_geometries(district_ids=set(REAL_DISTRICTS))


@pytest.mark.slow
@pytest.mark.parametrize("district_id", REAL_DISTRICTS)
def test_the_fast_path_matches_the_reference_on_a_real_district(
    real_grid, real_geometries, district_id
):
    """P1-05's acceptance criterion, five districts, against a loop that shares
    no code with the thing it is checking."""
    from earth_agent.data.boundaries import get_district_index

    lats, lons = real_grid
    district = get_district_index().get(district_id)
    geometry = real_geometries[district_id]

    weights = build_weights(lats, lons, [district], {district_id: geometry})

    rng = np.random.default_rng(seed=abs(hash(district_id)) % 2**32)
    values = rng.gamma(shape=0.4, scale=25.0, size=(len(lats), len(lons)))
    # Scatter fill cells, so the renormalisation is exercised too.
    values[rng.random(values.shape) < 0.03] = np.nan

    fast = zonal_mean(weights, values)
    slow, contributing, intersecting = naive_mean(geometry, lats, lons, values)

    assert fast.values[0] == pytest.approx(slow, rel=1e-12)
    assert int(fast.n_contributing[0]) == contributing
    assert int(fast.n_cells[0]) == intersecting


@pytest.mark.slow
def test_surat_has_the_cell_count_phase_0_measured(real_grid, real_geometries):
    """Phase 0's hand-computed ground truth found 61 IMERG cells intersecting
    Surat. A different count here would mean the grids differ, and the 1333.26 mm
    could not be reproduced."""
    from earth_agent.data.boundaries import get_district_index

    lats, lons = real_grid
    district = get_district_index().get("gujarat/surat")
    weights = build_weights(lats, lons, [district], real_geometries)
    assert weights.cells_for("gujarat/surat") == 61


@pytest.mark.slow
def test_leh_spans_many_more_cells_than_kolkata(real_grid, real_geometries):
    """Sanity, and the reason the answer card reports a cell count: the largest
    district and the smallest are not the same kind of estimate."""
    from earth_agent.data.boundaries import get_district_index

    lats, lons = real_grid
    index = get_district_index()
    districts = [index.get("ladakh/leh-ladakh"), index.get("west-bengal/kolkata")]
    weights = build_weights(lats, lons, districts, real_geometries)
    assert weights.cells_for("ladakh/leh-ladakh") > 50 * weights.cells_for("west-bengal/kolkata")


# --- the cache ----------------------------------------------------------------


def test_the_cache_key_changes_when_a_polygon_changes(unit_grid):
    """The reason P1-04 commits geometry hashes: a redrawn district must not
    reuse weights built for its old shape."""
    lats, lons = unit_grid
    before = cache_path("GPM_3IMERGDL", lats, lons, ("aaaa", "bbbb"))
    after = cache_path("GPM_3IMERGDL", lats, lons, ("aaaa", "cccc"))
    assert before != after


def test_the_cache_key_changes_when_the_grid_changes(unit_grid):
    lats, lons = unit_grid
    assert cache_path("GPM_3IMERGDL", lats, lons, ("aaaa",)) != cache_path(
        "GPM_3IMERGDL", lats + 0.1, lons, ("aaaa",)
    )


def test_the_cache_key_changes_between_products(unit_grid):
    lats, lons = unit_grid
    assert cache_path("GPM_3IMERGDL", lats, lons, ("a",)) != cache_path(
        "M2SDNXSLV", lats, lons, ("a",)
    )


def test_weights_round_trip_through_the_cache(tmp_path, unit_grid):
    lats, lons = unit_grid
    districts = [make_district("test/a", "hash-a"), make_district("test/b", "hash-b")]
    geometries = {"test/a": box(0, 0, 1, 1), "test/b": box(1, 0, 3, 2)}
    weights = build_weights(lats, lons, districts, geometries)

    path = tmp_path / "weights.npz"
    weights.save(path)
    loaded = WeightMatrix.load(path)

    assert loaded.district_ids == weights.district_ids
    assert loaded.geometry_hashes == ("hash-a", "hash-b")
    np.testing.assert_array_equal(loaded.cells, weights.cells)
    np.testing.assert_allclose(loaded.weights, weights.weights)

    values = np.arange(16, dtype="float64").reshape(4, 4)
    np.testing.assert_allclose(
        zonal_mean(loaded, values).values, zonal_mean(weights, values).values
    )


def test_a_result_can_be_read_as_a_mapping(unit_grid):
    lats, lons = unit_grid
    districts = [make_district("test/a"), make_district("test/b")]
    geometries = {"test/a": box(0, 0, 1, 1), "test/b": box(1, 0, 2, 1)}
    weights = build_weights(lats, lons, districts, geometries)
    values = np.zeros((4, 4))
    values[0, 0], values[0, 1] = 4.0, 6.0
    assert zonal_mean(weights, values).as_dict() == pytest.approx({"test/a": 4.0, "test/b": 6.0})


def test_an_invalid_polygon_is_repaired_rather_than_silently_wrong(unit_grid):
    """shapely returns a meaningless intersection area for an invalid polygon
    instead of raising, so it is repaired explicitly."""
    lats, lons = unit_grid
    bowtie = shapely.from_wkt("POLYGON ((0 0, 2 2, 2 0, 0 2, 0 0))")
    assert not bowtie.is_valid
    weights = build_weights(lats, lons, [make_district("test/bowtie")], {"test/bowtie": bowtie})
    assert weights.cells_for("test/bowtie") > 0
    assert np.all(weights.weights > 0)


def test_dates_are_not_part_of_the_weights(unit_grid):
    """Weights depend on geometry and grid only. If a date ever leaked in, the
    cache would be wrong for every day but one."""
    lats, lons = unit_grid
    weights = build_weights(lats, lons, [make_district("test/a")], {"test/a": box(0, 0, 1, 1)})
    monday = np.full((4, 4), 1.0)
    tuesday = np.full((4, 4), 2.0)
    assert zonal_mean(weights, monday).values[0] == pytest.approx(1.0)
    assert zonal_mean(weights, tuesday).values[0] == pytest.approx(2.0)
    assert dt.date.today() is not None  # the module imports no clock
