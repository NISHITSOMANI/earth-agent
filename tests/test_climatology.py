"""Climatology: the normal an anomaly is measured against.

Most of these run against a synthetic store built in memory, where the right
answer is known by construction rather than by inspection. That matters more
here than almost anywhere else in the pipeline: a climatology that is wrong by
a constant factor produces anomalies that look entirely reasonable and are
entirely wrong, and no amount of staring at real Indian rainfall would reveal it.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from earth_agent.data.climatology import (
    CANONICAL_YEAR,
    DEFAULT_BASELINE,
    DEFAULT_WINDOW_DAYS,
    MIN_SAMPLES,
    Baseline,
    ClimatologyError,
    canonical_slots,
    daily_climatology,
    monthly_climatology,
    slot_of,
)

duckdb = pytest.importorskip("duckdb")
pytest.importorskip("pyarrow")


def synthetic_store(rows: list[tuple[str, dt.date, float]]):
    """An in-memory store with the same shape as the real one."""
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE TABLE observations (district_id VARCHAR, date DATE, value FLOAT)")
    connection.executemany("INSERT INTO observations VALUES (?, ?, ?)", rows)
    return connection


def every_day(first_year: int, last_year: int):
    day = dt.date(first_year, 1, 1)
    end = dt.date(last_year, 12, 31)
    while day <= end:
        yield day
        day += dt.timedelta(days=1)


# --- the canonical calendar --------------------------------------------------


def test_the_calendar_has_a_slot_for_every_day_including_29_february():
    slots = canonical_slots()
    assert len(slots) == 366
    assert (2, 29) in slots
    assert slots[0] == (1, 1)
    assert slots[-1] == (12, 31)


def test_a_date_maps_to_the_same_slot_in_leap_and_non_leap_years():
    """Keyed on (month, day), NOT day-of-year. Day-of-year shifts every date
    after February in a leap year, which would smear every normal by a day for
    three years in four."""
    for month, day in [(3, 1), (6, 15), (12, 31)]:
        assert slot_of(dt.date(2020, month, day)) == slot_of(dt.date(2021, month, day))


def test_29_february_has_its_own_slot():
    assert slot_of(dt.date(2020, 2, 29)) == 58 + 1
    assert slot_of(dt.date(2020, 3, 1)) == slot_of(dt.date(2019, 3, 1))


def test_the_canonical_year_is_a_leap_year():
    """Otherwise 29 February would have no slot and every leap day would be
    dropped, silently, from twenty years of baseline."""
    assert (CANONICAL_YEAR % 4 == 0 and CANONICAL_YEAR % 100 != 0) or CANONICAL_YEAR % 400 == 0


# --- the baseline ------------------------------------------------------------


def test_the_reference_baseline_fits_inside_both_records():
    """2001-2020 is the longest decade-aligned window inside both IMERG Late
    (from 1998) and MERRA-2 (from 1980)."""
    assert DEFAULT_BASELINE.label == "2001-2020"
    assert DEFAULT_BASELINE.n_years == 20
    assert DEFAULT_BASELINE.within(dt.date(1998, 1, 1), None)
    assert DEFAULT_BASELINE.within(dt.date(1980, 1, 1), None)


def test_the_wmo_normal_does_not_fit_imerg_and_says_so():
    """WMO's current standard normal is 1991-2020. IMERG begins in 1998, so it
    cannot cover it - and silently publishing a shorter window under that label
    would be exactly the quiet approximation this product refuses."""
    assert not Baseline(1991, 2020).within(dt.date(1998, 1, 1), None)
    assert Baseline(1991, 2020).within(dt.date(1980, 1, 1), None)


def test_a_baseline_round_trips_through_the_planner_wire_format():
    assert Baseline.parse("2014-2023") == Baseline(2014, 2023)
    assert Baseline(2014, 2023).label == "2014-2023"
    assert Baseline.parse("2001-2020").years[0] == 2001
    assert Baseline.parse("2001-2020").years[-1] == 2020


def test_a_backwards_or_malformed_baseline_is_refused():
    with pytest.raises(ClimatologyError, match="backwards"):
        Baseline(2020, 2001)
    for bad in ("2020", "twenty-twenty", "", None):
        with pytest.raises(ClimatologyError, match="not 'YYYY-YYYY'"):
            Baseline.parse(bad)


def test_a_baseline_outside_a_finished_record_is_detected():
    """IMERG Final stopped on 2025-09-30, so a 2001-2026 baseline does not exist
    in it however much a user wants one."""
    assert not Baseline(2001, 2026).within(dt.date(1998, 1, 1), dt.date(2025, 9, 30))
    assert Baseline(2001, 2020).within(dt.date(1998, 1, 1), dt.date(2025, 9, 30))


# --- the daily normal, where the answer is known by construction -------------


def test_a_constant_series_has_that_constant_as_its_normal():
    """The simplest possible check, and it would catch a window that averages
    the wrong axis."""
    rows = [("test/a", day, 7.0) for day in every_day(2001, 2004)]
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2004))
    normals = table.column("normal").to_pylist()
    assert all(value == pytest.approx(7.0) for value in normals)
    assert table.num_rows == 366


def test_the_normal_averages_across_years_not_within_one():
    """Four years, each a different constant. The normal for every day must be
    the mean of the four, whatever the window does."""
    rows = []
    for offset, year in enumerate(range(2001, 2005)):
        for day in every_day(year, year):
            rows.append(("test/a", day, float(offset * 10)))  # 0, 10, 20, 30
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2004))

    # Everywhere except within one window of 29 February, where only the leap
    # year 2004 has a sample, the answer is exactly the mean of the four.
    far_from_leap_day = [
        normal
        for month, day, normal in zip(
            table.column("month").to_pylist(),
            table.column("day").to_pylist(),
            table.column("normal").to_pylist(),
            strict=True,
        )
        if not (month == 2 or (month == 3 and day <= 6))
    ]
    assert len(far_from_leap_day) > 300
    assert all(v == pytest.approx(15.0) for v in far_from_leap_day)


def test_the_leap_day_window_is_slightly_weighted_towards_leap_years():
    """Not a bug, and not hidden. Within about five days of 29 February, leap
    years contribute one more sample than other years. With 2004 the wettest of
    four years, those slots read slightly high - one sample in 41 here, and one
    in roughly 220 over a real twenty-year baseline."""
    rows = []
    for offset, year in enumerate(range(2001, 2005)):
        for day in every_day(year, year):
            rows.append(("test/a", day, float(offset * 10)))  # 2004 is the 30
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2004))
    normals = dict(
        zip(
            zip(
                table.column("month").to_pylist(),
                table.column("day").to_pylist(),
                strict=True,
            ),
            table.column("normal").to_pylist(),
            strict=True,
        )
    )
    leap_day = normals[(2, 29)]
    assert leap_day > 15.0
    assert leap_day == pytest.approx(630 / 41, rel=1e-6)
    assert leap_day - 15.0 < 0.5


def test_the_window_widens_the_sample_without_moving_the_mean():
    rows = [("test/a", day, 3.0) for day in every_day(2001, 2002)]
    connection = synthetic_store(rows)
    narrow = daily_climatology(connection, "precipitation", Baseline(2001, 2002), window_days=0)
    wide = daily_climatology(connection, "precipitation", Baseline(2001, 2002), window_days=5)

    assert narrow.column("n_samples").to_pylist()[0] == 2  # two years, one day
    assert wide.column("n_samples").to_pylist()[0] == 22  # two years, eleven days
    assert narrow.column("normal").to_pylist()[0] == pytest.approx(3.0)
    assert wide.column("normal").to_pylist()[0] == pytest.approx(3.0)


def test_the_window_wraps_around_the_new_year():
    """31 December plus five days is 5 January. Without the wrap, the last week
    of the year would rest on half the samples of every other week."""
    rows = [("test/a", day, 1.0) for day in every_day(2001, 2002)]
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2002))
    counts = table.column("n_samples").to_pylist()
    months = table.column("month").to_pylist()
    days = table.column("day").to_pylist()

    def count_on(month: int, day: int) -> int:
        return counts[next(i for i in range(len(months)) if months[i] == month and days[i] == day)]

    new_years_eve = count_on(12, 31)
    midsummer = count_on(6, 15)
    assert new_years_eve == midsummer


def test_a_missing_day_is_skipped_rather_than_counted_as_zero():
    """An absent day and a dry day are different. Collapsing them would bias
    every normal downwards by exactly the fraction of days we failed to ingest."""
    rows = [("test/a", day, 10.0) for day in every_day(2001, 2002) if day.month != 6]
    # min_completeness=0: this test is about how a missing day is HANDLED, not
    # about whether an incomplete baseline is refused, which is tested separately.
    table = daily_climatology(
        synthetic_store(rows),
        "precipitation",
        Baseline(2001, 2002),
        window_days=0,
        min_completeness=0,
    )
    months = table.column("month").to_pylist()
    normals = table.column("normal").to_pylist()
    counts = table.column("n_samples").to_pylist()

    june = [i for i, m in enumerate(months) if m == 6]
    july = [i for i, m in enumerate(months) if m == 7]
    assert all(np.isnan(normals[i]) for i in june), "a month with no data has no normal"
    assert all(counts[i] == 0 for i in june)
    assert all(normals[i] == pytest.approx(10.0) for i in july)


def test_a_thin_normal_is_flagged_rather_than_quietly_published():
    """An anomaly computed against five samples is arithmetic, not climatology."""
    rows = [("test/a", day, 5.0) for day in every_day(2001, 2002)]
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2002))
    thin = table.column("thin").to_pylist()
    counts = table.column("n_samples").to_pylist()
    assert all(thin), f"22 samples is below MIN_SAMPLES={MIN_SAMPLES} and should be flagged"
    assert all(count < MIN_SAMPLES for count in counts)


def test_a_twenty_year_baseline_is_not_thin():
    rows = [("test/a", day, 5.0) for day in every_day(2001, 2020)]
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2020))
    assert not any(table.column("thin").to_pylist())
    # 20 years x 11 days, minus the leap days missing from non-leap years.
    assert min(table.column("n_samples").to_pylist()) >= 200


def test_the_window_size_travels_with_the_normal():
    """A normal computed over +/-5 days is not the same quantity as one computed
    over a single date, and an answer that does not say which is not reproducible."""
    rows = [("test/a", day, 1.0) for day in every_day(2001, 2002)]
    table = daily_climatology(
        synthetic_store(rows), "precipitation", Baseline(2001, 2002), window_days=3
    )
    assert set(table.column("window_days").to_pylist()) == {3}


def test_percentiles_bracket_the_normal_on_a_varying_series():
    rng = np.random.default_rng(0)
    rows = [("test/a", day, float(rng.gamma(0.5, 20.0))) for day in every_day(2001, 2010)]
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2010))
    p10 = np.array(table.column("p10").to_pylist())
    p50 = np.array(table.column("p50").to_pylist())
    p90 = np.array(table.column("p90").to_pylist())
    assert np.all(p10 <= p50 + 1e-6)
    assert np.all(p50 <= p90 + 1e-6)


def test_districts_do_not_bleed_into_each_other():
    rows = [("test/a", day, 2.0) for day in every_day(2001, 2002)]
    rows += [("test/b", day, 20.0) for day in every_day(2001, 2002)]
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2002))
    by_district: dict[str, list[float]] = {}
    for district_id, normal in zip(
        table.column("district_id").to_pylist(), table.column("normal").to_pylist(), strict=True
    ):
        by_district.setdefault(district_id, []).append(normal)
    assert all(v == pytest.approx(2.0) for v in by_district["test/a"])
    assert all(v == pytest.approx(20.0) for v in by_district["test/b"])


def test_a_baseline_the_store_does_not_cover_is_refused():
    """Without this, a store holding three of twenty baseline years would quietly
    produce a normal from those three and label it "2001-2020"."""
    rows = [("test/a", day, 1.0) for day in every_day(2001, 2002)]
    with pytest.raises(ClimatologyError, match="does not cover baseline"):
        daily_climatology(synthetic_store(rows), "precipitation", Baseline(2010, 2015))


def test_a_partly_ingested_baseline_year_is_refused():
    """A year short of a fortnight is a year whose normal is missing a fortnight
    of weather, and the label would not say so."""
    rows = [
        ("test/a", day, 1.0)
        for day in every_day(2001, 2002)
        if not (day.year == 2002 and day.month == 7)
    ]
    with pytest.raises(ClimatologyError, match="2002: 334/365"):
        daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2002))


def test_a_handful_of_missing_days_does_not_refuse_a_year():
    """One failed granule should not block a twenty-year climatology. The floor
    is 98%, so a year may lose a week."""
    rows = [
        ("test/a", day, 1.0)
        for day in every_day(2001, 2002)
        if not (day.year == 2002 and day.month == 7 and day.day <= 5)
    ]
    table = daily_climatology(synthetic_store(rows), "precipitation", Baseline(2001, 2002))
    assert table.num_rows == 366


def test_a_negative_window_is_refused():
    rows = [("test/a", day, 1.0) for day in every_day(2001, 2002)]
    with pytest.raises(ClimatologyError, match="negative"):
        daily_climatology(
            synthetic_store(rows), "precipitation", Baseline(2001, 2002), window_days=-1
        )


# --- the monthly normal, where the aggregation decides the answer ------------


def test_rainfall_months_sum_and_temperature_months_average():
    """The same daily series under the two aggregations differs by a factor of
    the number of days. Reporting a monthly rainfall normal as a mean would be
    about thirty times too small, and nothing would raise."""
    rows = [("test/a", day, 2.0) for day in every_day(2001, 2003)]
    connection = synthetic_store(rows)

    summed = monthly_climatology(connection, "precipitation", "sum", Baseline(2001, 2003))
    averaged = monthly_climatology(connection, "temperature_mean", "mean", Baseline(2001, 2003))

    january_sum = summed.filter(summed.column("month").to_pylist() == np.int8(1))
    sums = dict(
        zip(summed.column("month").to_pylist(), summed.column("normal").to_pylist(), strict=True)
    )
    means = dict(
        zip(
            averaged.column("month").to_pylist(), averaged.column("normal").to_pylist(), strict=True
        )
    )
    assert sums[1] == pytest.approx(31 * 2.0)  # January: 31 days
    assert sums[4] == pytest.approx(30 * 2.0)  # April: 30 days
    assert means[1] == pytest.approx(2.0)
    assert means[4] == pytest.approx(2.0)
    assert january_sum is not None


def test_a_monthly_normal_averages_the_yearly_totals():
    rows = []
    for year, value in ((2001, 1.0), (2002, 3.0)):
        rows += [("test/a", day, value) for day in every_day(year, year) if day.month == 1]
    table = monthly_climatology(
        synthetic_store(rows), "precipitation", "sum", Baseline(2001, 2002), min_completeness=0
    )
    # January totals of 31 and 93; the normal is their mean.
    assert table.column("normal").to_pylist()[0] == pytest.approx((31 + 93) / 2)
    assert table.column("n_years").to_pylist()[0] == 2


def test_a_month_short_of_days_is_visible():
    """A month missing days has a short total, and for a SUM aggregation that
    silently understates the normal. The shortfall has to be reportable."""
    rows = [
        ("test/a", day, 1.0)
        for day in every_day(2001, 2002)
        if not (day.year == 2002 and day.month == 1 and day.day > 20)
    ]
    table = monthly_climatology(
        synthetic_store(rows), "precipitation", "sum", Baseline(2001, 2002), min_completeness=0
    )
    january = table.to_pylist()[0]
    assert january["month"] == 1
    assert january["min_days_in_any_year"] == 20


def test_an_unknown_aggregation_is_refused():
    rows = [("test/a", day, 1.0) for day in every_day(2001, 2002)]
    with pytest.raises(ClimatologyError, match="unknown aggregation"):
        monthly_climatology(synthetic_store(rows), "precipitation", "median", Baseline(2001, 2002))


def test_the_default_window_is_wide_enough_to_be_worth_having():
    """Twenty samples of "15 June" is a noisy estimate of normal June rainfall;
    the same twenty years across a eleven-day window is 220 samples."""
    assert DEFAULT_WINDOW_DAYS >= 3
    assert (2 * DEFAULT_WINDOW_DAYS + 1) * 20 >= MIN_SAMPLES
