"""The derived store: one row per district per day, and every row traceable.

The acceptance criterion for P1-06 is "every row traceable to its source; store
size reported". Traceability is tested two ways here: structurally, that the
columns and file metadata together name the granule, the collection version, the
processing token, the method and the boundary vintage; and numerically, that a
value read back out of the store matches one computed by a completely different
route.

Most of these run against a tiny synthetic store built in a temporary directory,
so they do not need the 2 GB backfill. The two that check real values are skipped
when the store is not built.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from earth_agent.data.store import (
    SCHEMA_VERSION,
    StoreError,
    build_store,
    day_table_path,
    fact_table_path,
    open_store,
    read_metadata,
    store_root,
    store_size,
)

pytest.importorskip("pyarrow")
pytest.importorskip("duckdb")

PRODUCT = "GPM_3IMERGDL"
VARIABLE = "precipitation"


def store_is_built() -> bool:
    return bool(list(store_root().rglob("*.parquet"))) if store_root().exists() else False


built = pytest.mark.skipif(
    not store_is_built(),
    reason="needs a built store; run tools/build_store.py",
)


@pytest.fixture(scope="module")
def connection():
    if not store_is_built():
        pytest.skip("needs a built store")
    return open_store(PRODUCT, VARIABLE)


@pytest.fixture(scope="module")
def metadata():
    if not store_is_built():
        pytest.skip("needs a built store")
    path = next(iter(sorted((store_root() / PRODUCT / VARIABLE).glob("*.parquet"))))
    return read_metadata(path)


# --- structural traceability -------------------------------------------------


@built
def test_the_fact_table_has_the_columns_an_answer_needs(connection):
    columns = {row[0] for row in connection.execute("DESCRIBE observations").fetchall()}
    assert columns == {
        "district_id",
        "date",
        "value",
        "n_cells",
        "n_contributing",
        "weight_fraction",
        "version_token",
    }


@built
def test_coverage_travels_with_every_value(connection):
    """A district resting on one grid cell and one resting on sixty are not the
    same kind of estimate, and the answer card has to be able to say which."""
    row = connection.execute(
        "SELECT n_cells, n_contributing, weight_fraction FROM observations LIMIT 1"
    ).fetchone()
    assert row[0] > 0
    assert 0 <= row[1] <= row[0]
    assert 0.0 <= row[2] <= 1.0


@built
def test_the_version_token_is_on_every_row_not_just_the_file(connection):
    """The CMR collection version is "07" on both sides of 2026-03-03. If the
    token lived only in the file header, a chart could silently span two
    processing versions - which is what ADR 0005 exists to prevent."""
    tokens = connection.execute("SELECT DISTINCT version_token FROM observations").fetchall()
    assert all(token[0] for token in tokens)
    assert {t[0] for t in tokens} <= {"V07B", "V07C"}

    boundary = connection.execute(
        "SELECT max(CASE WHEN version_token = 'V07B' THEN date END),"
        "       min(CASE WHEN version_token = 'V07C' THEN date END) FROM observations"
    ).fetchone()
    if boundary[0] and boundary[1]:
        assert boundary[0] < dt.date(2026, 3, 3) <= boundary[1]


@built
def test_every_row_joins_to_the_granule_it_came_from(connection):
    """The traceability claim, as a query: no row may be an orphan."""
    orphans = connection.execute(
        "SELECT count(*) FROM observations o LEFT JOIN days d USING (date) "
        "WHERE d.granule_id IS NULL OR d.granule_id = ''"
    ).fetchone()[0]
    assert orphans == 0


@built
def test_the_granule_id_contains_the_date_it_is_filed_under(connection):
    """A granule filed under the wrong date is the failure mode that produces a
    complete-looking store with a day's rainfall in the wrong place."""
    mismatched = connection.execute(
        "SELECT count(*) FROM days WHERE position(strftime(date, '%Y%m%d') IN granule_id) = 0"
    ).fetchone()[0]
    assert mismatched == 0


@built
def test_the_file_metadata_carries_what_does_not_vary_per_row(metadata):
    """Repeating a DOI 7.8 million times would not make a number more traceable;
    it would make the store too big to ship."""
    assert metadata["schema_version"] == SCHEMA_VERSION
    assert metadata["short_name"] == PRODUCT
    assert metadata["doi"] == "10.5067/GPM/IMERGDL/DAY/07"
    assert metadata["collection_version"] == "07"
    assert metadata["run"] == "late"
    assert metadata["units"] == "mm/day"
    assert metadata["aggregation_over_time"] == "sum"
    assert "cos(cell centre latitude)" in metadata["method"]
    assert metadata["boundary_vintage"] == "2023-07-01"


@built
def test_the_metadata_states_the_utc_day_convention(metadata):
    """It has to reach the answer card from somewhere, and the data file is the
    one place it cannot be separated from the numbers."""
    assert metadata["time_convention"] == "utc_day"
    assert "05:30 IST" in metadata["time_convention_note"]


@built
def test_the_metadata_carries_the_limitation_codes(metadata):
    """So a reader of the file alone knows the caveats, without the registry."""
    codes = set(metadata["limitation_codes"])
    assert "imerg.late.not_gauge_calibrated" in codes
    assert "imerg.utc_day" in codes


@built
def test_the_boundary_source_and_licence_are_recorded(metadata):
    assert "LGD_Districts" in metadata["boundary_source"]
    assert "CC0" in metadata["boundary_source"]


# --- the store contains what it should, and nothing it should not ------------


@built
def test_refused_districts_are_absent_from_the_store(connection):
    """A district we refuse to answer for has no business occupying 10,576 rows
    that nothing may ever read."""
    for district_id in ("delhi/central", "rajasthan/kekri", "ladakh/leh-ladakh"):
        count = connection.execute(
            "SELECT count(*) FROM observations WHERE district_id = ?", [district_id]
        ).fetchone()[0]
        assert count == 0, f"{district_id} is refused but present"


@built
def test_answerable_districts_are_present(connection):
    for district_id in ("gujarat/surat", "rajasthan/udaipur", "kerala/wayanad"):
        count = connection.execute(
            "SELECT count(*) FROM observations WHERE district_id = ?", [district_id]
        ).fetchone()[0]
        assert count > 0, f"{district_id} is answerable but missing"


@built
def test_every_day_has_the_same_number_of_districts(connection):
    """A day short of districts means a partial write that was not caught."""
    counts = connection.execute(
        "SELECT count(DISTINCT district_id) FROM observations GROUP BY date"
    ).fetchall()
    assert len({c[0] for c in counts}) == 1


@built
def test_rainfall_is_never_negative_and_never_absurd(connection):
    """The registry declares 0 to 2000 mm/day for a grid cell. A district mean
    cannot exceed the wettest cell in it, so the same bound holds."""
    row = connection.execute(
        "SELECT min(value), max(value) FROM observations WHERE value IS NOT NULL"
    ).fetchone()
    assert row[0] >= 0.0
    assert row[1] <= 2000.0


@built
def test_values_are_stored_as_float32_and_that_is_enough(connection):
    """float32 halves the store and costs about 1e-6 relative precision - around
    0.0001 mm on a 37 mm day, which is four orders of magnitude inside IMERG's
    own uncertainty. Recorded as a deliberate choice, not an accident."""
    dtype = connection.execute(
        "SELECT column_type FROM (DESCRIBE observations) WHERE column_name = 'value'"
    ).fetchone()[0]
    assert dtype == "FLOAT"


# --- the numeric check: a different route must reach the same number ---------


@built
@pytest.mark.slow
def test_a_stored_value_matches_an_independently_computed_one():
    """End to end, sharing nothing with the pipeline: the whole global granule
    downloaded in Phase 0, a plain Python loop over cells, float64 throughout.

    If this disagrees, one of streaming, the sparse weights, the window, or the
    store is wrong - and which one does not matter until it is fixed."""
    shapely = pytest.importorskip("shapely")
    xr = pytest.importorskip("xarray")
    import pyarrow.parquet as pq

    from earth_agent.config import get_settings

    granule = (
        get_settings().raw_dir
        / PRODUCT
        / "3B-DAY-L.MS.MRG.3IMERG.20240715-S000000-E235959.V07B.nc4"
    )
    boundaries = get_settings().boundaries_dir / "LGD_Districts.parquet"
    if not granule.is_file() or not boundaries.is_file():
        pytest.skip("needs the Phase 0 granule and the boundary file")

    row = next(
        r
        for r in pq.read_table(boundaries).to_pylist()
        if r["dtname"] == "Surat" and r["stname"] == "GUJARAT"
    )
    geometry = shapely.from_wkb(row["geometry"])

    dataset = xr.open_dataset(granule, engine="h5netcdf", decode_timedelta=False)
    try:
        minx, miny, maxx, maxy = geometry.bounds
        window = (
            dataset["precipitation"]
            .isel(time=0)
            .sel(lat=slice(miny - 0.25, maxy + 0.25), lon=slice(minx - 0.25, maxx + 0.25))
            .transpose("lat", "lon")
        )
        lats, lons, values = window["lat"].values, window["lon"].values, window.values
    finally:
        dataset.close()

    res_lat, res_lon = abs(lats[1] - lats[0]), abs(lons[1] - lons[0])
    total = weight_sum = 0.0
    cells = 0
    for i, lat in enumerate(lats):
        for j, lon in enumerate(lons):
            cell = shapely.box(
                lon - res_lon / 2, lat - res_lat / 2, lon + res_lon / 2, lat + res_lat / 2
            )
            overlap = cell.intersection(geometry).area
            if overlap <= 0:
                continue
            cells += 1
            if np.isnan(values[i, j]):
                continue
            weight = overlap * float(np.cos(np.deg2rad(lat)))
            total += float(values[i, j]) * weight
            weight_sum += weight
    expected = total / weight_sum

    connection = open_store(PRODUCT, VARIABLE)
    stored = connection.execute(
        "SELECT value, n_cells FROM observations "
        "WHERE district_id = 'gujarat/surat' AND date = DATE '2024-07-15'"
    ).fetchone()
    if stored is None:
        pytest.skip("2024-07-15 is not in the store yet")

    assert stored[1] == cells == 61, "Phase 0 found 61 cells intersecting Surat"
    # float32 storage: ~1e-6 relative, about 0.0001 mm on a 37 mm day.
    assert stored[0] == pytest.approx(expected, rel=1e-5)


# --- size, which the acceptance criterion asks to be reported ----------------


@built
def test_the_store_fits_the_free_tier_budget():
    """Vercel's function bundle limit is 500 MB (ADR 0008), and the store has to
    fit inside it along with everything else."""
    assert 0 < store_size() / 1024**2 < 400


@built
def test_the_store_is_partitioned_by_year(connection):
    """So the nightly update rewrites about 2 MB rather than the whole store."""
    years = {
        row[0]
        for row in connection.execute("SELECT DISTINCT year(date) FROM observations").fetchall()
    }
    for year in years:
        assert fact_table_path(PRODUCT, VARIABLE, year).is_file()


@built
def test_the_day_table_exists_and_is_one_row_per_day(connection):
    assert day_table_path(PRODUCT).is_file()
    days, distinct = connection.execute(
        "SELECT count(*), count(DISTINCT date) FROM days"
    ).fetchone()
    assert days == distinct


# --- failure modes -----------------------------------------------------------


def test_building_an_unknown_variable_is_refused():
    with pytest.raises(KeyError, match="no variable"):
        build_store(PRODUCT, "not_a_variable")


def test_building_an_unknown_product_is_refused():
    with pytest.raises(KeyError, match="no product"):
        build_store("NOT_A_PRODUCT", VARIABLE)


def test_reading_metadata_from_a_foreign_parquet_file_is_refused(tmp_path):
    """A Parquet file without our provenance block is not a store file, and
    reading it as one would produce numbers with no traceable origin."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = tmp_path / "stranger.parquet"
    pq.write_table(pa.table({"x": [1, 2, 3]}), path)
    with pytest.raises(StoreError, match="no earth_agent provenance"):
        read_metadata(path)


def _write_weights(root, short_name: str, weights: dict[str, float]) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = root / short_name / "district_weights.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.table({"district_id": list(weights), "total_weight": list(weights.values())}), path
    )


def test_read_district_weights_is_cached_process_wide(tmp_path):
    """Task P3-08: profiling found this the one real repeated-I/O hot spot - a
    state-level question re-read the whole weights table on every call. The
    fix must not let a second (short_name, root) pair silently read the first
    pair's cached table, or two different stores in one process (plausible in
    tests, and in principle for a multi-product server) would answer from the
    wrong weights."""
    from earth_agent.data.store import read_district_weights

    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    _write_weights(root_a, "PRODUCT_A", {"d1": 1.0})
    _write_weights(root_b, "PRODUCT_A", {"d1": 2.0})

    first = read_district_weights("PRODUCT_A", root=root_a)
    second = read_district_weights("PRODUCT_A", root=root_a)
    other_root = read_district_weights("PRODUCT_A", root=root_b)

    assert first is second, "a repeat call with the same (short_name, root) must hit the cache"
    assert first == {"d1": 1.0}
    assert other_root == {"d1": 2.0}, "a different root must not read the first root's cached table"
    assert first is not other_root


def test_read_district_weights_never_caches_on_a_bare_none_root(tmp_path, monkeypatch):
    """Found by adversarial review (ADR 0028): caching directly on
    ``(short_name, root)`` with ``root`` left as the literal ``None`` default
    would key the cache on "whichever concrete path ``store_root()`` resolved
    to on the FIRST such call" - unreachable today (every real call site
    always passes a concrete ``root``), but a latent trap for the next caller
    who passes ``root=None``, which this product's whole design exists to
    close rather than leave for someone to discover by accident. The fix
    resolves ``root`` to a concrete path *before* the cached function sees it,
    so two calls with ``root=None`` after the underlying store root changes
    must see the NEW data, not a stale cache keyed on ``None``."""
    import earth_agent.data.store as store_module

    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    _write_weights(root_a, "PRODUCT_NONE_TEST", {"d1": 1.0})
    _write_weights(root_b, "PRODUCT_NONE_TEST", {"d1": 2.0})

    monkeypatch.setattr(store_module, "store_root", lambda: root_a)
    first = store_module.read_district_weights("PRODUCT_NONE_TEST")
    assert first == {"d1": 1.0}

    monkeypatch.setattr(store_module, "store_root", lambda: root_b)
    second = store_module.read_district_weights("PRODUCT_NONE_TEST")
    assert second == {"d1": 2.0}, (
        "a root=None call after store_root() resolves differently must read the "
        "new data, not a cache keyed on the literal None"
    )


def test_read_district_weights_cache_does_not_see_a_file_rewritten_in_place(tmp_path):
    """Documents the one real limitation of caching a file read process-wide:
    a store rebuilt at the SAME path, within the SAME process, is not picked
    up - exactly like :func:`earth_agent.engine.regions.get_resolver`'s
    existing cache over the district index. This is a known, accepted
    consequence (see ADR 0028), not a bug; this test exists so a future change
    that silently "fixes" it (defeating the whole point of caching a serving
    process's static reference data) is a deliberate choice, not an accident."""
    from earth_agent.data.store import read_district_weights

    root = tmp_path / "store"
    _write_weights(root, "PRODUCT_B", {"d1": 1.0})
    first = read_district_weights("PRODUCT_B", root=root)

    _write_weights(root, "PRODUCT_B", {"d1": 99.0})
    second = read_district_weights("PRODUCT_B", root=root)

    assert first == second == {"d1": 1.0}


# --- reproducing the Phase 0 ground truth -----------------------------------
#
# P0-05 hand-computed Surat's 2023 monsoon rainfall as 1333.26 mm over 61 IMERG
# cells and 122 days, by a separate script (tools/ground_truth.py) that streams
# granules one at a time and loops over cells in Python. The store reaches the
# same number by a completely different road: a month-at-a-time ingestion, a
# cached sparse weight matrix, float32 Parquet, and a SQL sum.
#
# This is the acceptance criterion for P1-07 and part of P1-11. It skips until
# the backfill reaches 2023 — the backfill runs newest-first, so recent years
# land before historical ones.

GROUND_TRUTH_PATH = "docs/research/ground-truth-surat-2023.json"


def load_ground_truth():
    import json

    from earth_agent.paths import REPO_ROOT

    path = REPO_ROOT / GROUND_TRUTH_PATH
    if not path.is_file():
        pytest.skip(f"{GROUND_TRUTH_PATH} is missing")
    return json.loads(path.read_text(encoding="utf-8"))


@built
@pytest.mark.slow
def test_the_store_reproduces_the_phase_0_ground_truth(connection):
    truth = load_ground_truth()
    first = truth["period"]["start"]
    last = truth["period"]["end"]

    row = connection.execute(
        "SELECT sum(value), count(*), max(n_cells) FROM observations "
        "WHERE district_id = 'gujarat/surat' AND date BETWEEN ? AND ?",
        [first, last],
    ).fetchone()
    total, days, cells = row

    if not days or days < truth["n_days"]:
        pytest.skip(
            f"the store holds {days or 0} of {truth['n_days']} days for {first}..{last}; "
            "the backfill has not reached 2023 yet"
        )

    assert cells == truth["n_cells"] == 61
    assert days == truth["n_days"] == 122
    # float32 storage over 122 summed values: ~1e-5 relative is the floor.
    assert total == pytest.approx(truth["season_total_mm"], rel=1e-4)


@built
@pytest.mark.slow
def test_the_store_reproduces_the_ground_truth_day_by_day(connection):
    """The season total agreeing could hide two days' values swapped. The daily
    series agreeing could not."""
    truth = load_ground_truth()
    series = truth["series"]

    rows = connection.execute(
        "SELECT date, value FROM observations "
        "WHERE district_id = 'gujarat/surat' AND date BETWEEN ? AND ? ORDER BY date",
        [truth["period"]["start"], truth["period"]["end"]],
    ).fetchall()
    if len(rows) < len(series):
        pytest.skip(
            f"the store holds {len(rows)} of {len(series)} days; "
            "the backfill has not reached 2023 yet"
        )

    for day, value in rows:
        expected = series[day.isoformat()]
        # An absolute floor as well as a relative one: many monsoon days are
        # near zero, where a relative tolerance is meaningless.
        assert value == pytest.approx(expected, rel=1e-4, abs=1e-4), day


# --- P1-08: MERRA-2 temperature, built through the same store ---------------
#
# The acceptance criterion is "daily per-district values with contributing grid-
# cell count recorded". That count is the honesty feature ADR 0006 asked for:
# the median Indian district is about one MERRA-2 cell, so district temperature
# is barely resolved, and an answer resting on one cell must be able to say so.


def merra2_store_is_built() -> bool:
    return (
        bool(list((store_root() / "M2SDNXSLV").rglob("*.parquet")))
        if (store_root() / "M2SDNXSLV").exists()
        else False
    )


merra2_built = pytest.mark.skipif(
    not merra2_store_is_built(),
    reason="needs a built MERRA-2 store; run tools/build_store.py --product M2SDNXSLV",
)


@merra2_built
def test_all_three_temperature_variables_are_built_separately():
    """Mean, max and min are different quantities with different caveats (the
    UTC-day extrema caveat applies to max/min but not mean) and must not share
    one store file."""
    for variable in ("T2MMEAN", "T2MMAX", "T2MMIN"):
        path = next(iter(sorted((store_root() / "M2SDNXSLV" / variable).glob("*.parquet"))))
        metadata = read_metadata(path)
        assert metadata["short_name"] == "M2SDNXSLV"
        assert metadata["units"] == "K"


@merra2_built
def test_extrema_caveat_applies_to_max_and_min_but_not_mean():
    for variable, expect_extrema_caveat in (
        ("T2MMEAN", False),
        ("T2MMAX", True),
        ("T2MMIN", True),
    ):
        path = next(iter(sorted((store_root() / "M2SDNXSLV" / variable).glob("*.parquet"))))
        codes = set(read_metadata(path)["limitation_codes"])
        assert ("merra2.utc_day_extrema" in codes) is expect_extrema_caveat, variable


@merra2_built
def test_contributing_grid_cell_count_is_recorded():
    """The acceptance criterion, verbatim."""
    connection = open_store("M2SDNXSLV", "T2MMEAN")
    row = connection.execute("SELECT n_cells, n_contributing FROM observations LIMIT 1").fetchone()
    assert row[0] is not None and row[1] is not None
    assert row[1] <= row[0]


@merra2_built
def test_some_districts_rest_on_exactly_one_merra2_cell():
    """ADR 0006: the median Indian district is roughly one MERRA-2 cell. If this
    count ever reaches zero, something about the grid or the weights changed in
    a way the coverage reporting would otherwise hide."""
    connection = open_store("M2SDNXSLV", "T2MMEAN")
    one_cell = connection.execute(
        "SELECT count(DISTINCT district_id) FROM observations WHERE n_cells = 1"
    ).fetchone()[0]
    assert one_cell > 0


@merra2_built
def test_merra2_values_are_still_kelvin_in_the_store():
    """Conversion to Celsius is an engine/display concern (P2), not an ingestion
    one: converting during storage would put a unit change where it could be
    silently applied twice."""
    connection = open_store("M2SDNXSLV", "T2MMEAN")
    row = connection.execute("SELECT min(value), max(value) FROM observations").fetchone()
    # 180-340 K is the registry's declared physical bound; anything in Celsius
    # range would be two orders of magnitude off and caught here immediately.
    assert 180.0 < row[0] < 340.0
    assert 180.0 < row[1] < 340.0


@merra2_built
def test_merra2_granule_ids_trace_to_a_stream_not_just_a_collection_version():
    """MERRA2_400/_401 etc. The CMR collection version (5.12.4) does not change
    across a stream boundary, so the stream is the only record of which
    production run made a given day."""
    connection = open_store("M2SDNXSLV", "T2MMEAN")
    tokens = {
        row[0]
        for row in connection.execute("SELECT DISTINCT version_token FROM observations").fetchall()
    }
    assert tokens
    assert all(token.startswith("MERRA2_") for token in tokens)


# --- P4-13: the serving path reads Parquet through DuckDB alone ---------------------


def test_read_metadata_turns_an_unreadable_file_into_a_store_error(tmp_path) -> None:
    """compose() handles StoreError as an honest "store_broken" answer; a raw
    DuckDB exception would crash it instead (ADR 0025's finding 4)."""
    from earth_agent.data.store import StoreError, read_metadata

    bad = tmp_path / "not-parquet.parquet"
    bad.write_bytes(b"definitely not parquet")
    with pytest.raises(StoreError, match="could not be read"):
        read_metadata(bad)


@pytest.mark.store
def test_answering_a_question_never_loads_pyarrow() -> None:
    """ADR 0036: pyarrow is 171 MB unzipped on Linux, and the deployed function
    only fits Vercel's 500 MB limit without it. Run in a fresh interpreter, since
    this suite imports pyarrow itself for the write-path tests."""
    import subprocess
    import sys

    script = (
        "import sys, datetime as dt\n"
        "from earth_agent.agent.refuse import decide\n"
        "from earth_agent.agent.compose import compose\n"
        "for q in ['How much rain did Kerala get during the 2022 monsoon?',\n"
        "          'Was the 2024 monsoon in Latur wetter or drier than the 10-year average?',\n"
        "          'Minimum temperature in Shimla in January 2023.']:\n"
        "    assert compose(decide(q, today=dt.date(2026, 12, 18))).ok, q\n"
        "print(sorted({'pyarrow', 'pandas'} & {m.split('.')[0] for m in sys.modules}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]", result.stdout
