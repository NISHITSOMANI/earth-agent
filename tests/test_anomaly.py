"""Anomaly vs climatology (task P2-04).

Acceptance: "reproduces P0-05 ground truth exactly". There is no independent
anomaly ground truth from Phase 0, so that bar is met two ways here: a
synthetic anomaly worked out by hand against a :class:`MemorySource`, and - on
the real store - the engine's per-window-aggregate method cross-checked
against ``data.climatology``'s daily-normal method, which a module docstring
claims agree exactly when the daily window is zero and the baseline is
complete.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from earth_agent.engine.analysis import EngineError, analyse
from earth_agent.engine.anomaly import (
    MIN_WINDOW_COMPLETENESS,
    mid_rank_percentile,
    quantile,
)
from earth_agent.engine.source import DailyRow, MemorySource

SURAT = "gujarat/surat"
D = dt.date
PROVENANCE = {"method": "synthetic"}


def row(day: dt.date, value: float | None, wf: float = 1.0, token: str = "V07B"):
    return DailyRow(
        SURAT,
        day,
        value,
        n_cells=61,
        n_contributing=61 if value is not None else 0,
        weight_fraction=wf,
        version_token=token,
    )


def rain(rows) -> MemorySource:
    return MemorySource("GPM_3IMERGDL", "precipitation", rows=rows, provenance=PROVENANCE)


def temps(rows) -> MemorySource:
    return MemorySource("M2SDNXSLV", "T2MMEAN", rows=rows, provenance=PROVENANCE)


def season_rows(year: int, total: float, wf: float = 1.0, n_days: int = 5):
    """``n_days`` days of a June window summing to ``total``, each day equal."""
    per_day = total / n_days
    return [row(D(year, 6, 1) + dt.timedelta(days=i), per_day, wf) for i in range(n_days)]


def ask_anomaly(
    source, totals: dict[int, float], query_year=2024, query_total=100.0, n_years=5, kind="trailing"
):
    """A June 1-5 query for ``query_year`` against the given per-year baseline totals."""
    rows = list(season_rows(query_year, query_total))
    for year, total in totals.items():
        rows += season_rows(year, total)
    source.rows = rows
    first = query_year - n_years
    last = query_year - 1
    return analyse(
        {
            "variable": source.variable if source.short_name == "M2SDNXSLV" else "precipitation",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": f"{query_year}-06-01", "end": f"{query_year}-06-05"},
            "operation": "anomaly",
            "baseline": {"first_year": first, "last_year": last, "kind": kind},
        },
        source=source,
    )


# --- mid_rank_percentile: hand-computable, and bounded away from the edges --------------


class TestMidRankPercentile:
    def test_the_median_of_an_odd_sample_is_exactly_typical(self):
        pct, below, equal, above = mid_rank_percentile(30, [10, 20, 30, 40, 50])
        assert (pct, below, equal, above) == (50.0, 2, 1, 2)

    def test_a_value_strictly_above_every_window_never_reaches_100(self):
        """ADR 0018 / the module docstring: N years cannot certify "more than ever"."""
        pct, below, equal, above = mid_rank_percentile(999, [10, 20, 30, 40, 50])
        assert (below, equal, above) == (5, 0, 0)
        assert pct == pytest.approx(90.0)  # 100 * (5 - 0.5) / 5
        assert pct < 100.0

    def test_a_value_strictly_below_every_window_never_reaches_0(self):
        pct, below, equal, above = mid_rank_percentile(-999, [10, 20, 30, 40, 50])
        assert (below, equal, above) == (0, 0, 5)
        assert pct == pytest.approx(10.0)  # 100 * 0.5 / 5
        assert pct > 0.0

    def test_a_value_equal_to_every_window_is_exactly_typical(self):
        pct, below, equal, above = mid_rank_percentile(7, [7, 7, 7])
        assert (pct, below, equal, above) == (50.0, 0, 3, 0)

    def test_the_five_year_floor_still_bounds_away_from_the_edges(self):
        """MIN_BASELINE_YEARS = 5: the smallest sample the spec ever allows."""
        pct, *_ = mid_rank_percentile(1000, [1, 2, 3, 4, 5])
        assert pct == pytest.approx(90.0)
        pct, *_ = mid_rank_percentile(-1000, [1, 2, 3, 4, 5])
        assert pct == pytest.approx(10.0)

    @pytest.mark.parametrize("value,sample", [(0, [0, 1, 2]), (5, [1, 2, 3, 4, 5, 6, 7])])
    def test_percentile_is_never_exactly_0_or_100_for_a_strict_extreme(self, value, sample):
        pct, below, equal, above = mid_rank_percentile(value, sample)
        if equal == 0 and (below == 0 or above == 0):
            assert 0.0 < pct < 100.0


class TestQuantile:
    def test_matches_a_hand_computed_linear_interpolation(self):
        # Sorted [1,2,3,4,5]; position = 4*0.5 = 2.0 -> ordered[2] = 3.
        assert quantile([5, 1, 3, 2, 4], 0.5) == 3.0
        # position = 4*0.25 = 1.0 -> ordered[1] = 2.
        assert quantile([1, 2, 3, 4, 5], 0.25) == 2.0
        # position = 4*0.1 = 0.4 -> 1 + (2-1)*0.4 = 1.4.
        assert quantile([1, 2, 3, 4, 5], 0.1) == pytest.approx(1.4)

    def test_the_endpoints_are_the_min_and_max(self):
        sample = [3, 1, 4, 1, 5, 9, 2, 6]
        assert quantile(sample, 0.0) == min(sample)
        assert quantile(sample, 1.0) == max(sample)

    def test_an_empty_sample_is_refused(self):
        with pytest.raises(ValueError, match="empty"):
            quantile([], 0.5)


# --- the anomaly, hand-computed -------------------------------------------------------


class TestAnomalyArithmetic:
    def test_a_trailing_anomaly_matches_hand_arithmetic(self):
        """Query total 100; baseline 2019-2023 totals 80,90,100,110,120 -> normal 100, abs 0, pct 0."""
        result = ask_anomaly(rain([]), {2019: 80, 2020: 90, 2021: 100, 2022: 110, 2023: 120})
        x = result.anomaly
        assert x.normal == pytest.approx(100.0)
        assert x.value == pytest.approx(100.0)
        assert x.absolute == pytest.approx(0.0)
        assert x.percent == pytest.approx(0.0)
        assert x.percent_withheld == ""
        assert x.p50 == pytest.approx(100.0)
        assert result.reported_value == 0.0
        assert result.units == "percent"

    def test_wetter_than_normal_is_a_positive_percent(self):
        result = ask_anomaly(
            rain([]), {2019: 100, 2020: 100, 2021: 100, 2022: 100, 2023: 100}, query_total=150.0
        )
        assert result.anomaly.percent == pytest.approx(50.0)
        assert result.anomaly.absolute == pytest.approx(50.0)

    def test_drier_than_normal_is_a_negative_percent(self):
        result = ask_anomaly(
            rain([]), {2019: 100, 2020: 100, 2021: 100, 2022: 100, 2023: 100}, query_total=25.0
        )
        assert result.anomaly.percent == pytest.approx(-75.0)

    def test_quantity_is_total_for_a_summed_variable(self):
        assert (
            ask_anomaly(rain([]), {y: 100 for y in range(2019, 2024)}).anomaly.quantity == "total"
        )

    def test_std_p10_p50_p90_are_over_the_baseline_window_values(self):
        totals = {2019: 60, 2020: 80, 2021: 100, 2022: 120, 2023: 140}
        result = ask_anomaly(rain([]), totals)
        x = result.anomaly
        sample = sorted(totals.values())
        assert x.p10 == pytest.approx(quantile(sample, 0.1))
        assert x.p50 == pytest.approx(quantile(sample, 0.5))
        assert x.p90 == pytest.approx(quantile(sample, 0.9))
        mean = sum(sample) / 5
        expected_std = math.sqrt(sum((s - mean) ** 2 for s in sample) / 4)
        assert x.std == pytest.approx(expected_std)


class TestPercentWithheld:
    def test_percent_is_withheld_for_temperature(self):
        """A percentage of a Kelvin level is not a quantity (ADR 0018)."""
        rows = []
        for year, mean_c in [
            (2024, 30.0),
            (2019, 28),
            (2020, 29),
            (2021, 30),
            (2022, 31),
            (2023, 32),
        ]:
            rows += [row(D(year, 6, 1) + dt.timedelta(days=i), mean_c + 273.15) for i in range(5)]
        result = analyse(
            {
                "variable": "temperature_mean",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2024-06-01", "end": "2024-06-05"},
                "operation": "anomaly",
                "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
            },
            source=temps(rows),
        )
        assert result.anomaly.percent is None
        assert result.anomaly.percent_withheld
        assert result.units == result.anomaly.units == "degC", "headline falls back to absolute"
        assert result.anomaly.absolute == pytest.approx(0.0, abs=1e-9)

    def test_percent_is_withheld_when_the_normal_is_zero(self):
        result = ask_anomaly(rain([]), {y: 0.0 for y in range(2019, 2024)}, query_total=5.0)
        assert result.anomaly.normal == 0.0
        assert result.anomaly.percent is None
        assert "zero" in result.anomaly.percent_withheld
        assert result.units == "mm", "headline falls back to the absolute difference"
        assert result.anomaly.absolute == pytest.approx(5.0)

    def test_percent_is_withheld_when_the_normal_is_negative(self):
        """Impossible for rainfall in practice, but the guard must not divide by a negative."""
        result = ask_anomaly(rain([]), {y: -10.0 for y in range(2019, 2024)}, query_total=5.0)
        assert result.anomaly.percent is None
        assert "zero" in result.anomaly.percent_withheld


# --- completeness: both sides of the comparison, fully covered --------------------------


class TestCompleteness:
    def test_a_missing_baseline_day_is_refused_naming_the_year(self):
        rows = list(season_rows(2024, 100.0))
        for year in range(2019, 2024):
            days = season_rows(year, 100.0)
            if year == 2021:
                days = days[:-1]  # one day short
            rows += days
        with pytest.raises(EngineError, match=r"\[baseline_incomplete\].*2021"):
            analyse(
                {
                    "variable": "precipitation",
                    "region": {"name": "Surat", "type": "district"},
                    "period": {"start": "2024-06-01", "end": "2024-06-05"},
                    "operation": "anomaly",
                    "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
                },
                source=rain(rows),
            )

    def test_a_missing_query_day_is_refused_even_if_every_baseline_is_complete(self):
        rows = season_rows(2024, 100.0)[:-1]
        for year in range(2019, 2024):
            rows += season_rows(year, 100.0)
        with pytest.raises(EngineError, match=r"\[period_incomplete\]"):
            analyse(
                {
                    "variable": "precipitation",
                    "region": {"name": "Surat", "type": "district"},
                    "period": {"start": "2024-06-01", "end": "2024-06-05"},
                    "operation": "anomaly",
                    "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
                },
                source=rain(rows),
            )

    def test_a_thinly_covered_baseline_day_is_refused_not_averaged_in(self):
        """Every day present, but at 5% of the district's weight: review found this slipped through."""
        rows = list(season_rows(2024, 100.0))
        for year in range(2019, 2024):
            rows += season_rows(year, 10000.0, wf=0.05)
        with pytest.raises(EngineError, match=r"\[baseline_incomplete\]"):
            analyse(
                {
                    "variable": "precipitation",
                    "region": {"name": "Surat", "type": "district"},
                    "period": {"start": "2024-06-01", "end": "2024-06-05"},
                    "operation": "anomaly",
                    "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
                },
                source=rain(rows),
            )

    def test_a_thinly_covered_query_day_is_refused(self):
        rows = list(season_rows(2024, 100.0, wf=0.3))
        for year in range(2019, 2024):
            rows += season_rows(year, 100.0)
        with pytest.raises(EngineError, match=r"\[period_incomplete\]"):
            analyse(
                {
                    "variable": "precipitation",
                    "region": {"name": "Surat", "type": "district"},
                    "period": {"start": "2024-06-01", "end": "2024-06-05"},
                    "operation": "anomaly",
                    "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
                },
                source=rain(rows),
            )

    def test_a_temperature_window_only_needs_the_98_percent_floor(self):
        """A mean variable tolerates a short gap a sum cannot; the floor is MIN_WINDOW_COMPLETENESS."""
        rows = []
        for year in [2024, *range(2019, 2024)]:
            days = [row(D(year, 6, 1) + dt.timedelta(days=i), 300.0) for i in range(100)]
            rows += days
        with_a_gap = [r for r in rows if not (r.date.year == 2021 and r.date.day == 50)]
        result = analyse(
            {
                "variable": "temperature_mean",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2024-06-01", "end": "2024-09-08"},
                "operation": "anomaly",
                "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
            },
            source=temps(with_a_gap),
        )
        assert result.anomaly.n_years == 5
        window_2021 = next(w for w in result.anomaly.windows if w.year == 2021)
        assert window_2021.coverage.fraction >= MIN_WINDOW_COMPLETENESS


# --- overlap: a reported fact, not a refusal ---------------------------------------------


class TestOverlap:
    def test_a_reference_baseline_overlapping_the_query_is_reported(self):
        rows = list(season_rows(2015, 100.0))
        for year in range(2001, 2021):
            rows += season_rows(year, 100.0)
        result = analyse(
            {
                "variable": "precipitation",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2015-06-01", "end": "2015-06-05"},
                "operation": "anomaly",
                "baseline": {"first_year": 2001, "last_year": 2020, "kind": "reference"},
            },
            source=rain(rows),
        )
        assert result.anomaly.overlaps_query is True

    def test_a_trailing_baseline_never_overlaps(self):
        result = ask_anomaly(rain([]), {y: 100.0 for y in range(2019, 2024)})
        assert result.anomaly.overlaps_query is False

    def test_an_explicit_baseline_before_the_query_does_not_overlap(self):
        rows = list(season_rows(2024, 100.0))
        for year in range(2005, 2015):
            rows += season_rows(year, 100.0)
        result = analyse(
            {
                "variable": "precipitation",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2024-06-01", "end": "2024-06-05"},
                "operation": "anomaly",
                "baseline": {"first_year": 2005, "last_year": 2014, "kind": "explicit"},
            },
            source=rain(rows),
        )
        assert result.anomaly.overlaps_query is False


# --- the real store: cross-checked against the daily climatology --------------------------


def _store_has(short_name: str, variable: str, years: range) -> bool:
    from earth_agent.data.store import fact_table_path

    return all(fact_table_path(short_name, variable, y).is_file() for y in years)


real_imerg_2013_2023 = pytest.mark.skipif(
    not _store_has("GPM_3IMERGDL", "precipitation", range(2013, 2024)),
    reason="needs IMERG 2013-2023 in the store",
)


@real_imerg_2013_2023
def test_the_engine_reproduces_a_hand_recomputed_trailing_anomaly():
    """Surat 2023 monsoon vs its own 2013-2022 trailing baseline, recomputed independently in SQL."""
    duckdb = pytest.importorskip("duckdb")
    from earth_agent.data.store import fact_table_path

    result = analyse(
        {
            "variable": "precipitation",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-09-30"},
            "operation": "anomaly",
            "baseline": {"first_year": 2013, "last_year": 2022, "kind": "trailing"},
        }
    )
    connection = duckdb.connect()
    pattern = (
        fact_table_path("GPM_3IMERGDL", "precipitation", 2013).parent / "precipitation_*.parquet"
    )
    totals = connection.execute(
        f"""
        SELECT year(date), sum(value)
        FROM read_parquet('{pattern}')
        WHERE CAST(district_id AS VARCHAR) = 'gujarat/surat'
          AND month(date) BETWEEN 6 AND 9 AND year(date) BETWEEN 2013 AND 2023
        GROUP BY 1
        """
    ).fetchall()
    by_year = dict(totals)
    expected_normal = sum(by_year[y] for y in range(2013, 2023)) / 10
    assert result.anomaly.normal == pytest.approx(expected_normal, rel=1e-5)
    assert result.anomaly.value == pytest.approx(by_year[2023], rel=1e-5)
    assert result.anomaly.absolute == pytest.approx(by_year[2023] - expected_normal, rel=1e-4)
