"""Analysis tools: total, mean, max, min, time series (task P2-03).

Acceptance: "unit tests against known values". Two kinds here.

Synthetic: a :class:`MemorySource` holding values chosen so every expected
answer can be worked out by hand - including the awkward ones: a missing day,
a partially covered day, a tie for the maximum, a state whose districts carry
different weights. These need no store and no DuckDB, so they run in CI.

Real: the Phase 0 ground truth (Surat, 2023 monsoon, 1333.26 mm), reproduced
through the engine's public entry point, and a state and a temperature answer
recomputed independently with SQL. These skip when the store is not built.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import random

import pytest

from earth_agent.engine.analysis import (
    AnalysisResult,
    EngineError,
    RegionUnresolved,
    analyse,
    region_series,
)
from earth_agent.engine.source import DailyRow, MemorySource
from earth_agent.engine.spec import Period
from earth_agent.engine.units import (
    CONVERSIONS,
    conversion_for,
    display_round,
    to_display_difference,
    to_display_level,
)
from earth_agent.paths import REPO_ROOT

SURAT = "gujarat/surat"
D = dt.date
PROVENANCE = {"method": "area-weighted mean (synthetic)", "short_name": "GPM_3IMERGDL"}


def row(district: str, day: dt.date, value: float | None, wf: float = 1.0, token: str = "V07B"):
    return DailyRow(
        district,
        day,
        value,
        n_cells=61,
        n_contributing=61 if value is not None else 0,
        weight_fraction=wf,
        version_token=token,
    )


def rain(rows, weights=None) -> MemorySource:
    return MemorySource(
        "GPM_3IMERGDL", "precipitation", rows=rows, provenance=PROVENANCE, weights=weights or {}
    )


def temps(rows, variable="T2MMAX") -> MemorySource:
    return MemorySource("M2SDNXSLV", variable, rows=rows, provenance=PROVENANCE)


def ask(
    source,
    operation="total",
    start="2023-06-01",
    end="2023-06-05",
    region=None,
    variable="precipitation",
):
    return analyse(
        {
            "variable": variable,
            "region": region or {"name": "Surat", "type": "district"},
            "period": {"start": start, "end": end},
            "operation": operation,
        },
        source=source,
    )


FIVE_DAYS = [
    row(SURAT, D(2023, 6, 1) + dt.timedelta(days=i), v)
    for i, v in enumerate([1.5, 0.0, 10.25, 3.0, 0.5])
]


# --- the operations, against hand-computed values ------------------------------------


class TestOperations:
    def test_total_is_the_sum(self):
        result = ask(rain(FIVE_DAYS))
        assert result.value == 15.25
        assert result.units == "mm"
        assert result.coverage.complete

    def test_mean_is_a_rate(self):
        result = ask(rain(FIVE_DAYS), "mean")
        assert result.value == pytest.approx(3.05)
        assert result.units == "mm/day"

    def test_max_reports_the_day(self):
        result = ask(rain(FIVE_DAYS), "max")
        assert (result.value, result.when) == (10.25, D(2023, 6, 3))
        assert result.units == "mm", "a single day's rainfall is a depth"

    def test_min_reports_the_day(self):
        assert ask(rain(FIVE_DAYS), "min").when == D(2023, 6, 2)

    def test_a_tie_reports_the_earliest_day(self):
        tied = [row(SURAT, D(2023, 6, 1) + dt.timedelta(days=i), 7.0) for i in range(5)]
        assert ask(rain(tied), "max").when == D(2023, 6, 1)
        assert ask(rain(list(reversed(tied))), "min").when == D(2023, 6, 1)

    def test_timeseries_is_one_value_per_day(self):
        result = ask(rain(FIVE_DAYS), "timeseries")
        assert result.value is None
        assert [v for _, v in result.series] == [1.5, 0.0, 10.25, 3.0, 0.5]
        assert [d for d, _ in result.series] == Period(
            start=D(2023, 6, 1), end=D(2023, 6, 5)
        ).days()


class TestMissingIsNotZero:
    def test_a_missing_day_is_left_out_and_counted(self):
        gappy = [r for r in FIVE_DAYS if r.date != D(2023, 6, 3)]
        result = ask(rain(gappy))
        assert result.value == 5.0
        assert result.coverage.missing_dates == (D(2023, 6, 3),)
        assert result.coverage.n_days_with_data == 4
        assert not result.coverage.complete

    def test_a_day_stored_without_data_is_missing_not_zero(self):
        nulled = [*FIVE_DAYS[:2], row(SURAT, D(2023, 6, 3), None), *FIVE_DAYS[3:]]
        result = ask(rain(nulled), "mean")
        assert result.value == pytest.approx(5.0 / 4)
        assert result.coverage.missing_dates == (D(2023, 6, 3),)

    def test_a_missing_day_is_none_in_a_series(self):
        gappy = [r for r in FIVE_DAYS if r.date != D(2023, 6, 3)]
        assert dict(ask(rain(gappy), "timeseries").series)[D(2023, 6, 3)] is None

    def test_no_data_at_all_gives_no_value(self):
        result = ask(rain([]))
        assert result.value is None
        assert result.coverage.n_days_with_data == 0

    def test_partial_coverage_is_recorded(self):
        partial = [*FIVE_DAYS[:4], row(SURAT, D(2023, 6, 5), 0.5, wf=0.6)]
        coverage = ask(rain(partial)).coverage
        assert coverage.partial_dates == (D(2023, 6, 5),)
        assert coverage.min_weight_fraction == pytest.approx(0.6)


class TestDeterminism:
    def test_row_order_does_not_change_the_answer_by_a_single_bit(self):
        values = [random.Random(seed).uniform(0, 200) for seed in range(120)]
        rows = [row(SURAT, D(2023, 6, 1) + dt.timedelta(days=i), v) for i, v in enumerate(values)]
        forward = ask(rain(rows), end="2023-09-28").value
        shuffled = rows[:]
        random.Random(7).shuffle(shuffled)
        assert ask(rain(shuffled), end="2023-09-28").value == forward
        assert forward == math.fsum(values)

    def test_the_same_question_gives_an_equal_result(self):
        assert ask(rain(FIVE_DAYS)) == ask(rain(FIVE_DAYS))


# --- states ------------------------------------------------------------------------------


KERALA = [
    "kerala/alappuzha",
    "kerala/ernakulam",
    "kerala/idukki",
    "kerala/kannur",
    "kerala/kasaragod",
    "kerala/kollam",
    "kerala/kottayam",
    "kerala/kozhikode",
    "kerala/malappuram",
    "kerala/palakkad",
    "kerala/pathanamthitta",
    "kerala/thiruvananthapuram",
    "kerala/thrissur",
    "kerala/wayanad",
]


class TestStates:
    def test_a_state_is_the_weighted_mean_of_its_districts(self):
        """Two districts carry everything: weight 1 at 10 mm, weight 3 at 20 mm -> 17.5 mm."""
        weights = dict.fromkeys(KERALA, 0.0) | {KERALA[0]: 1.0, KERALA[1]: 3.0}
        rows = [row(KERALA[0], D(2022, 6, 1), 10.0), row(KERALA[1], D(2022, 6, 1), 20.0)]
        result = ask(
            rain(rows, weights),
            start="2022-06-01",
            end="2022-06-01",
            region={"name": "Kerala", "type": "state"},
        )
        assert result.value == pytest.approx(17.5)

    def test_partial_district_coverage_reduces_that_districts_weight(self):
        """wf=0.5 on the heavier district: (10*1 + 20*1.5) / 2.5 = 16, from 2.5/4 of the state."""
        weights = dict.fromkeys(KERALA, 0.0) | {KERALA[0]: 1.0, KERALA[1]: 3.0}
        rows = [row(KERALA[0], D(2022, 6, 1), 10.0), row(KERALA[1], D(2022, 6, 1), 20.0, wf=0.5)]
        series = region_series(
            rows, KERALA, Period(start=D(2022, 6, 1), end=D(2022, 6, 1)), weights
        )
        assert series[0].value == pytest.approx(16.0)
        assert series[0].weight_fraction == pytest.approx(2.5 / 4)

    def test_equal_weights_give_the_plain_mean(self):
        weights = dict.fromkeys(KERALA, 2.0)
        rows = [row(d, D(2022, 6, 1), float(i)) for i, d in enumerate(KERALA)]
        result = ask(
            rain(rows, weights),
            start="2022-06-01",
            end="2022-06-01",
            region={"name": "Kerala", "type": "state"},
        )
        assert result.value == pytest.approx(sum(range(14)) / 14)
        assert result.coverage.complete

    def test_a_district_without_a_weight_is_an_error_not_a_zero(self):
        weights = dict.fromkeys(KERALA[1:], 1.0)
        with pytest.raises(EngineError, match="weights_missing"):
            ask(rain([], weights), region={"name": "Kerala", "type": "state"})

    def test_a_duplicated_district_id_is_an_error_not_a_doubled_weight(self):
        """Found by review: a duplicate would silently double a district's weight."""
        weights = dict.fromkeys(KERALA, 1.0)
        rows = [row(KERALA[0], D(2022, 6, 1), 10.0)]
        with pytest.raises(EngineError, match="duplicate_district"):
            region_series(
                rows,
                [KERALA[0], KERALA[0], KERALA[1]],
                Period(start=D(2022, 6, 1), end=D(2022, 6, 1)),
                weights,
            )


# --- temperature: units ---------------------------------------------------------------------


class TestTemperature:
    def days(self, values, district="maharashtra/nagpur"):
        return [
            row(district, D(2024, 6, 1) + dt.timedelta(days=i), v, token="MERRA2_400")
            for i, v in enumerate(values)
        ]

    def test_kelvin_is_shown_in_celsius(self):
        result = ask(
            temps(self.days([300.0, 310.0, 305.0])),
            "max",
            "2024-06-01",
            "2024-06-03",
            {"name": "Nagpur", "type": "district"},
            "temperature_max",
        )
        assert result.value == pytest.approx(36.85)
        assert result.units == "degC"
        assert result.when == D(2024, 6, 2)
        assert result.series[0][1] == pytest.approx(26.85)

    def test_a_temperature_mean_is_in_celsius_not_a_rate(self):
        result = ask(
            temps(self.days([300.0, 310.0]), "T2MMEAN"),
            "mean",
            "2024-06-01",
            "2024-06-02",
            {"name": "Nagpur", "type": "district"},
            "temperature_mean",
        )
        assert result.value == pytest.approx(31.85)
        assert result.units == "degC"

    def test_a_difference_never_takes_the_offset(self):
        kelvin = conversion_for(_registry_variable("M2SDNXSLV", "T2MMEAN"))
        assert to_display_difference(1.2, kelvin) == pytest.approx(1.2)
        assert to_display_level(274.35, kelvin) == pytest.approx(1.2)


# --- failure modes -------------------------------------------------------------------------


def test_an_ambiguous_region_raises_with_the_clarification():
    with pytest.raises(RegionUnresolved) as caught:
        ask(rain([]), region={"name": "Aurangabad", "type": "district"})
    assert caught.value.code == "ambiguous_region"
    assert caught.value.resolution.clarification is not None


def test_a_source_for_the_wrong_variable_is_refused():
    with pytest.raises(EngineError, match="source_mismatch"):
        ask(temps([]), region={"name": "Surat", "type": "district"})


def test_an_invalid_spec_never_reaches_the_store():
    from earth_agent.engine.spec import SpecError

    with pytest.raises(SpecError):
        ask(rain(FIVE_DAYS), variable="temperature_mean", operation="total")


# --- units table ----------------------------------------------------------------------------


def _registry_variable(product, name):
    from earth_agent.registry import get_registry

    return get_registry().get(product).variable(name)


def test_every_queryable_variable_has_a_declared_conversion():
    from earth_agent.registry import get_registry

    for product in get_registry():
        for variable in product.variables:
            if variable.query_variable:
                assert (variable.units, variable.display_units) in CONVERSIONS, variable.name


@pytest.mark.parametrize(
    ("value", "units", "expected"),
    [
        (0.125, "mm", 0.13),
        (1333.2575, "mm", 1333.26),
        (-6.015, "degC", -6.02),
        (12.25, "percent", 12.3),
        (None, "mm", None),
    ],
)
def test_reported_values_round_half_away_from_zero(value, units, expected):
    assert display_round(value, units) == expected


# --- the real store ---------------------------------------------------------------------------


def _store_has(short_name: str, variable: str, year: int) -> bool:
    from earth_agent.data.store import fact_table_path

    return fact_table_path(short_name, variable, year).is_file()


real_imerg_2023 = pytest.mark.skipif(
    not _store_has("GPM_3IMERGDL", "precipitation", 2023), reason="needs the IMERG 2023 store"
)


@real_imerg_2023
def test_the_engine_reproduces_the_phase_0_ground_truth():
    """P0-05: Surat, 2023 monsoon, 1333.26 mm over 61 cells and 122 days.

    The engine reads float32 values from the store, so the unrounded total is
    1333.2575 against the reference implementation's float64 1333.2569 - a
    4.4e-7 relative difference that is the storage format's floor, not an error.
    At the precision an answer states, the two are identical.
    """
    pytest.importorskip("duckdb")
    truth = json.loads(
        (REPO_ROOT / "docs/research/ground-truth-surat-2023.json").read_text("utf-8")
    )
    result = analyse(
        {
            "variable": "precipitation",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": truth["period"]["start"], "end": truth["period"]["end"]},
            "operation": "total",
        }
    )
    assert isinstance(result, AnalysisResult)
    assert result.value == pytest.approx(truth["season_total_mm"], rel=1e-6)
    assert result.reported_value == 1333.26
    assert result.coverage.n_days_with_data == truth["n_days"] == 122
    assert result.coverage.n_cells == truth["n_cells"] == 61
    assert result.coverage.complete
    assert result.version_tokens == ("V07B",)
    for day, value in result.series:
        assert value == pytest.approx(truth["series"][day.isoformat()], rel=1e-4, abs=1e-4), day


@pytest.mark.skipif(
    not _store_has("GPM_3IMERGDL", "precipitation", 2022), reason="needs the IMERG 2022 store"
)
def test_a_state_total_matches_an_independent_sql_computation():
    """Kerala 2022: the same union-polygon mean, computed in one SQL statement."""
    duckdb = pytest.importorskip("duckdb")
    from earth_agent.data.store import district_weights_path, fact_table_path

    result = analyse(
        {
            "variable": "precipitation",
            "region": {"name": "Kerala", "type": "state"},
            "period": {"start": "2022-06-01", "end": "2022-09-30"},
            "operation": "total",
        }
    )
    expected = (
        duckdb.connect()
        .execute(
            f"""
        WITH daily AS (
            SELECT o.date, sum(w.total_weight * o.weight_fraction * o.value)
                         / sum(w.total_weight * o.weight_fraction) AS v
            FROM read_parquet('{fact_table_path("GPM_3IMERGDL", "precipitation", 2022)}') o
            JOIN read_parquet('{district_weights_path("GPM_3IMERGDL")}') w
              ON CAST(o.district_id AS VARCHAR) = w.district_id
            WHERE w.district_id LIKE 'kerala/%' AND o.value IS NOT NULL
              AND o.date BETWEEN DATE '2022-06-01' AND DATE '2022-09-30'
            GROUP BY o.date
        )
        SELECT sum(v), count(*) FROM daily
        """
        )
        .fetchone()
    )
    assert result.coverage.n_days_with_data == expected[1] == 122
    assert result.value == pytest.approx(expected[0], rel=1e-9)


@pytest.mark.skipif(
    not _store_has("M2SDNXSLV", "T2MMAX", 2024), reason="needs the MERRA-2 2024 store"
)
def test_a_temperature_extreme_matches_the_stored_kelvin():
    duckdb = pytest.importorskip("duckdb")
    from earth_agent.data.store import fact_table_path

    result = analyse(
        {
            "variable": "temperature_max",
            "region": {"name": "Nagpur", "type": "district"},
            "period": {"start": "2024-06-01", "end": "2024-06-30"},
            "operation": "max",
        }
    )
    kelvin, day = (
        duckdb.connect()
        .execute(
            f"""SELECT value, date FROM read_parquet('{fact_table_path("M2SDNXSLV", "T2MMAX", 2024)}')
            WHERE CAST(district_id AS VARCHAR) = 'maharashtra/nagpur'
              AND date BETWEEN DATE '2024-06-01' AND DATE '2024-06-30'
            ORDER BY value DESC, date LIMIT 1"""
        )
        .fetchone()
    )
    assert result.value == pytest.approx(kelvin - 273.15, abs=1e-9)
    assert result.when == day
    assert result.coverage.n_cells >= 1
