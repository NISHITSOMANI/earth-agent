"""The verifier (task P2-07).

Acceptance: "seeded bad inputs are each caught with the right message". Each
test below seeds exactly one kind of bad input into an otherwise clean
:class:`~earth_agent.engine.source.MemorySource` and checks the verifier's
issue code, severity and message name the right thing - not just that
``ok`` went ``False``, because a verifier that rejects for the wrong reason
is as unhelpful as one that does not reject at all.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math

import pytest

from earth_agent.engine.analysis import analyse
from earth_agent.engine.source import DailyRow, MemorySource
from earth_agent.engine.spec import MIN_BASELINE_YEARS
from earth_agent.engine.verify import (
    MIN_COVERAGE_FOR_TRUST,
    ConfidenceLevel,
    IssueSeverity,
    verify,
)

SURAT = "gujarat/surat"
D = dt.date
PROVENANCE = {"method": "synthetic"}


def row(day, value, wf=1.0, token="V07B", district=SURAT, n_cells=61):
    return DailyRow(district, day, value, n_cells, n_cells if value is not None else 0, wf, token)


def rain(rows) -> MemorySource:
    return MemorySource("GPM_3IMERGDL", "precipitation", rows=rows, provenance=PROVENANCE)


def temps(rows, variable="T2MMEAN") -> MemorySource:
    return MemorySource("M2SDNXSLV", variable, rows=rows, provenance=PROVENANCE)


def clean_total(days=5, value=5.0, **kw):
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), value) for i in range(days)]
    return analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": f"2023-06-0{days}"},
        },
        source=rain(rows),
        **kw,
    )


def codes(report):
    return {i.code for i in report.issues}


# --- a clean answer passes with nothing to say -----------------------------------------


def test_a_clean_answer_has_no_issues_and_full_confidence():
    report = verify(clean_total())
    assert report.ok
    assert report.issues == ()
    assert report.confidence is ConfidenceLevel.HIGH


def test_registry_caveats_are_surfaced_even_when_nothing_is_wrong():
    report = verify(clean_total())
    assert "imerg.late.not_gauge_calibrated" in report.limitation_codes


# --- fill values --------------------------------------------------------------------


def test_a_leaked_fill_value_is_rejected_by_name():
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(5)]
    rows[2] = row(D(2023, 6, 3), -9999.9)  # precipitation's registered fill sentinel
    report = verify(_run(rain(rows)))
    assert not report.ok
    (issue,) = [i for i in report.issues if i.code == "fill_value_leaked"]
    assert issue.severity is IssueSeverity.REJECT
    assert "2023-06-03" in issue.message


def _run(source):
    return analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-06-05"},
        },
        source=source,
    )


def test_a_leaked_merra2_fill_value_is_rejected_in_kelvin():
    """MERRA-2's fill is 1e15 K, not IMERG's -9999.9; the verifier must check the right sentinel."""
    rows = [row(D(2023, 1, 1) + dt.timedelta(days=i), 300.0) for i in range(5)]
    rows[0] = row(D(2023, 1, 1), 1.0e15)
    result = analyse(
        {
            "variable": "temperature_mean",
            "operation": "mean",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-01-01", "end": "2023-01-05"},
        },
        source=temps(rows),
    )
    report = verify(result)
    assert codes(report) == {"fill_value_leaked"}


def test_a_float32_rounded_merra2_fill_value_is_still_recognised():
    """The real store writes float32 (data/store.py's pa.float32()), which rounds 1e15 to
    999999986991104.0 - about 1.3e7 away from the registered sentinel. Found by review: an
    earlier, tighter tolerance missed this and misreported it as a bound violation instead."""
    import numpy as np

    leaked = float(np.float32(1.0e15))
    assert leaked != 1.0e15  # the whole point: this is NOT the exact literal
    rows = [row(D(2023, 1, 1) + dt.timedelta(days=i), 300.0) for i in range(5)]
    rows[0] = row(D(2023, 1, 1), leaked)
    result = analyse(
        {
            "variable": "temperature_mean",
            "operation": "mean",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-01-01", "end": "2023-01-05"},
        },
        source=temps(rows),
    )
    assert codes(verify(result)) == {"fill_value_leaked"}


# --- physical bounds, on the daily series only -----------------------------------------


def test_a_value_above_the_registered_maximum_is_rejected():
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(5)]
    rows[1] = row(D(2023, 6, 2), 5000.0)  # precipitation's valid_max is 2000 mm/day
    report = verify(_run(rain(rows)))
    assert not report.ok
    (issue,) = [i for i in report.issues if i.code == "physical_bound_violated"]
    assert "2023-06-02" in issue.message
    assert "2000" in issue.message


def test_a_value_below_the_registered_minimum_is_rejected():
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(5)]
    rows[1] = row(D(2023, 6, 2), -1.0)  # precipitation's valid_min is 0
    report = verify(_run(rain(rows)))
    assert codes(report) == {"physical_bound_violated"}


def test_a_seasonal_total_exceeding_a_single_days_bound_is_not_a_false_positive():
    """A season total can honestly exceed one day's valid_max; only the series is checked."""
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 15.0) for i in range(200)]  # total 3000 mm
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-12-17"},
        },
        source=rain(rows),
    )
    assert result.value > 2000  # the registered per-day valid_max
    report = verify(result)
    assert report.ok
    assert "physical_bound_violated" not in codes(report)


def test_a_temperature_bound_is_checked_in_celsius_not_kelvin():
    """valid_max is 340 K = 66.85 degC; a value just under that must pass, not be flagged
    against the raw Kelvin number."""
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 339.0) for i in range(5)]
    result = analyse(
        {
            "variable": "temperature_max",
            "operation": "max",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-06-05"},
        },
        source=temps(rows, "T2MMAX"),
    )
    assert verify(result).ok


# --- coverage -------------------------------------------------------------------------


def test_a_single_missing_day_is_a_caveat_not_a_rejection():
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in [0, 1, 3, 4]]  # day 3 absent
    report = verify(_run(rain(rows)))
    assert report.ok
    (issue,) = [i for i in report.issues if i.code == "coverage_gap"]
    assert issue.severity is IssueSeverity.CAVEAT
    assert "2023-06-03" in issue.message


def test_coverage_below_the_trust_floor_is_rejected():
    rows = [row(D(2023, 6, 1), 5.0)]  # 1 of 5 days = 20%, below MIN_COVERAGE_FOR_TRUST
    report = verify(_run(rain(rows)))
    assert not report.ok
    (issue,) = [i for i in report.issues if i.code == "coverage_insufficient"]
    assert str(int(MIN_COVERAGE_FOR_TRUST * 100)) in issue.message


def test_coverage_exactly_at_the_trust_floor_is_accepted():
    n = 10
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(n // 2)]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": f"2023-06-{n:02d}"},
        },
        source=rain(rows),
    )
    assert result.coverage.fraction == pytest.approx(MIN_COVERAGE_FOR_TRUST)
    assert verify(result).ok


def test_no_data_at_all_is_rejected():
    report = verify(_run(rain([])))
    assert not report.ok
    assert codes(report) == {"no_data"}


def test_partially_covered_days_are_a_caveat_naming_the_weight_fraction():
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(4)]
    rows.append(row(D(2023, 6, 5), 5.0, wf=0.4))
    report = verify(_run(rain(rows)))
    assert report.ok
    (issue,) = [i for i in report.issues if i.code == "partial_region_coverage"]
    assert "40%" in issue.message


def test_full_day_count_at_a_sliver_of_region_weight_is_rejected():
    """Every day present, but at 1% of the region's weight: a day-count measure alone
    cannot tell this apart from a healthy answer. Found by review."""
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0, wf=0.01) for i in range(30)]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-06-30"},
        },
        source=rain(rows),
    )
    assert result.coverage.n_days_with_data == result.coverage.n_days  # every day "present"
    report = verify(result)
    assert not report.ok
    (issue,) = [i for i in report.issues if i.code == "coverage_insufficient"]
    assert "1%" in issue.message


# --- confidence --------------------------------------------------------------------


def test_a_single_cell_district_caps_confidence_at_medium():
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 300.0, n_cells=1) for i in range(5)]
    result = analyse(
        {
            "variable": "temperature_mean",
            "operation": "mean",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-06-05"},
        },
        source=temps(rows),
    )
    assert verify(result).confidence is ConfidenceLevel.MEDIUM


def test_a_boundary_caveat_district_caps_confidence_at_medium():
    """Muzaffarabad carries boundary.leh_unadministered_extent and is still answerable,
    unlike Leh/Kargil, which are refused as boundary_cut since P1-13."""
    district = "jammu-and-kashmir/muzaffarabad"
    rows = [row(D(2023, 1, 1) + dt.timedelta(days=i), 5.0, district=district) for i in range(5)]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Muzaffarabad", "type": "district"},
            "period": {"start": "2023-01-01", "end": "2023-01-05"},
        },
        source=rain(rows),
    )
    assert result.region.caveats
    assert verify(result).confidence is ConfidenceLevel.MEDIUM


def test_rejection_forces_low_confidence_regardless_of_other_factors():
    report = verify(_run(rain([])))
    assert report.confidence is ConfidenceLevel.LOW


def test_a_routine_majority_covered_answer_is_medium_not_low():
    """73% coverage is one shortfall, not two: 'not complete' and 'fraction < 0.8' used to
    be independent factors that both fired for it, collapsing it to the same LOW confidence
    as a fully rejected answer. Found by review."""
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(51)]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-08-09"},
        },
        source=rain(rows),
    )
    assert 0.5 < result.coverage.fraction < 0.8
    report = verify(result)
    assert report.ok
    assert report.confidence is ConfidenceLevel.MEDIUM


def test_a_thin_five_year_baseline_is_a_caveat_and_lowers_confidence():
    rows = [row(D(2024, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    for year in range(2019, 2024):
        rows += [row(D(year, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "anomaly",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2024-06-01", "end": "2024-06-05"},
            "baseline": {
                "first_year": 2019,
                "last_year": 2023,
                "kind": "trailing",
            },
        },
        source=rain(rows),
    )
    assert result.anomaly.n_years == MIN_BASELINE_YEARS
    report = verify(result)
    assert "baseline_thin" in codes(report)
    assert report.confidence is ConfidenceLevel.MEDIUM


def test_an_overlapping_baseline_is_a_caveat_naming_the_damping():
    rows = [row(D(2015, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    for year in range(2001, 2021):
        rows += [row(D(year, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "anomaly",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2015-06-01", "end": "2015-06-05"},
            "baseline": {"first_year": 2001, "last_year": 2020, "kind": "reference"},
        },
        source=rain(rows),
    )
    assert result.anomaly.overlaps_query
    (issue,) = [i for i in verify(result).issues if i.code == "baseline_overlaps_query"]
    assert issue.severity is IssueSeverity.CAVEAT
    assert "20" in issue.message


def test_a_fill_value_leaked_inside_a_baseline_year_is_caught_not_averaged_in():
    """A corrupted day inside a baseline window used to be summed straight into the
    normal with nothing to check it against. Found by review."""
    rows = [row(D(2024, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    for year in range(2019, 2024):
        rows += [row(D(year, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    # Corrupt one day of the 2021 baseline window with precipitation's fill sentinel.
    rows = [r for r in rows if r.date != D(2021, 6, 2)]
    rows.append(row(D(2021, 6, 2), -9999.9))
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "anomaly",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2024-06-01", "end": "2024-06-05"},
            "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
        },
        source=rain(rows),
    )
    # The corruption does not stop the anomaly from computing a (wrong) number...
    assert result.anomaly.normal < -1000
    # ...but the verifier catches it and refuses to show it.
    report = verify(result)
    assert not report.ok
    (issue,) = [i for i in report.issues if i.code == "baseline_fill_value_leaked"]
    assert "2021" in issue.message
    assert "2021-06-02" in issue.message


def test_a_physical_bound_violation_inside_a_baseline_year_is_caught():
    rows = [row(D(2024, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    for year in range(2019, 2024):
        rows += [row(D(year, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
    rows = [r for r in rows if r.date != D(2022, 6, 3)]
    rows.append(row(D(2022, 6, 3), 5000.0))  # above precipitation's valid_max of 2000 mm/day
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "anomaly",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2024-06-01", "end": "2024-06-05"},
            "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
        },
        source=rain(rows),
    )
    report = verify(result)
    assert not report.ok
    (issue,) = [i for i in report.issues if i.code == "baseline_physical_bound_violated"]
    assert "2022" in issue.message


def test_a_single_cell_baseline_lowers_confidence_even_when_the_period_is_well_resolved():
    rows = [row(D(2024, 6, 1) + dt.timedelta(days=i), 10.0, n_cells=61) for i in range(5)]
    for year in range(2019, 2024):
        rows += [row(D(year, 6, 1) + dt.timedelta(days=i), 10.0, n_cells=1) for i in range(5)]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "anomaly",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2024-06-01", "end": "2024-06-05"},
            "baseline": {"first_year": 2019, "last_year": 2023, "kind": "trailing"},
        },
        source=rain(rows),
    )
    assert result.coverage.n_cells == 61  # the period itself is well-resolved
    assert all(w.coverage.n_cells == 1 for w in result.anomaly.windows)
    assert verify(result).confidence is not ConfidenceLevel.HIGH


# --- version tokens: gated so they only fire when actually crossed ------------------


def test_the_version_token_caveat_is_absent_when_only_one_token_appears():
    report = verify(clean_total())
    assert "imerg.late.version_token_change" not in report.limitation_codes


def test_the_version_token_caveat_appears_when_the_answer_spans_two_tokens():
    rows = [
        row(D(2026, 3, 1), 1.0, token="V07B"),
        row(D(2026, 3, 2), 1.0, token="V07B"),
        row(D(2026, 3, 3), 1.0, token="V07C"),
    ]
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "timeseries",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2026-03-01", "end": "2026-03-03"},
        },
        source=rain(rows),
    )
    assert len(result.version_tokens) == 2
    assert "imerg.late.version_token_change" in verify(result).limitation_codes


# --- units and finiteness: defensive, against a hypothetical engine bug -------------


def test_an_unknown_unit_is_rejected():
    bad = dataclasses.replace(clean_total(), units="furlongs")
    report = verify(bad)
    assert not report.ok
    assert codes(report) == {"unit_unknown"}


def test_a_non_finite_value_is_rejected():
    bad = dataclasses.replace(clean_total(), value=math.inf)
    report = verify(bad)
    assert not report.ok
    (issue,) = [i for i in report.issues if i.code == "non_finite_value"]
    assert "value" in issue.message


def test_a_non_finite_series_entry_is_rejected():
    clean = clean_total()
    bad_series = (*clean.series[:-1], (clean.series[-1][0], float("nan")))
    bad = dataclasses.replace(clean, series=bad_series)
    report = verify(bad)
    assert not report.ok
    assert "non_finite_value" in codes(report)
