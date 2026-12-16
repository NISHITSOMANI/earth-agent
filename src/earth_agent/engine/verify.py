"""The verifier: the last check before a computed answer reaches a user (task P2-07).

:func:`verify` is the one function this module exists for. Given an
:class:`~earth_agent.engine.analysis.AnalysisResult`, it checks units, physical
bounds, fill values and data coverage, flags the known provisional-vs-final
bias, and returns a confidence level - never raises, and never recomputes the
number itself. It is a second opinion on an answer already computed, not a
second way of computing it: a check that re-derived the value the same way the
engine did would only catch a bug twice, not find one the engine missed.

**Scope: every daily series, never an aggregate.** Physical bounds and fill
values are checked against :data:`AnalysisResult.series` - the query period's
own daily values, always within the variable's registered per-day range - and,
for an anomaly, against each :class:`~earth_agent.engine.anomaly.BaselineWindow`'s
``series`` too, the same way: a corrupted day inside a baseline year is summed
into the normal exactly as a corrupted day in the query period is summed into
the total, and both must be caught the same way. What is never checked this
way is any *aggregate* - the headline `value`, a window's own `value`, or an
anomaly's `absolute`/`percent`/`percentile` - because a season's total can
honestly exceed a single day's valid maximum, and a percent or percentile has
no physical bound at all. Checking an aggregate against a per-day bound would
flag every good monsoon total as "impossible". If every day that built the
aggregate is in bounds, the aggregate needs no separate check: a sum or mean
of in-range numbers is mathematically in whatever range that sum or mean can
honestly reach.

**Reject vs caveat.** A :class:`VerifyIssue` is one of two severities:

``reject``
    The number should not be shown. Either it rests on too little of what was
    asked (:data:`MIN_COVERAGE_FOR_TRUST`), or something in it should be
    structurally impossible - a stored value equal to the product's fill
    sentinel, or outside its own registered physical range - which means a
    bug upstream, not an unusual day of weather.
``caveat``
    True, and the answer must say so. Missing or partially covered days that
    do not cross the reject threshold; the product's own registered caveats
    (IMERG Late's missing gauge calibration, MERRA-2's coarse grid); a version
    token or processing stream actually crossed by this answer.

The verifier does not decide *what the user is told* when it rejects - that is
the refusal and answer-composition layer's job (P3-04, P3-05). It decides
*whether a number may be shown at all*, with a reason.

**Confidence is about resolution and sample size, not about the product's
tier.** IMERG Late being provisional is a caveat on every answer it produces,
not a reason to call any particular one of them less trustworthy - the number
is exactly what the Late run says, every time. Confidence instead answers "how
much does this specific number rest on": full coverage versus gaps, many grid
cells versus one, a twenty-year baseline versus the five-year floor.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from earth_agent.engine.analysis import AnalysisResult, Coverage
from earth_agent.engine.spec import MIN_BASELINE_YEARS, Operation
from earth_agent.engine.units import DISPLAY_DECIMALS, conversion_for, to_display_level

if TYPE_CHECKING:  # pragma: no cover
    from earth_agent.registry import ProductVariable

__all__ = [
    "CONFIDENCE_DOWNGRADE_LIMIT",
    "MIN_COVERAGE_FOR_TRUST",
    "ConfidenceLevel",
    "IssueSeverity",
    "VerifyIssue",
    "VerifyReport",
    "verify",
]

#: Below this fraction of the region's weight, time-averaged over the whole
#: period (:data:`Coverage.mean_weight_fraction`), the number rests on too
#: little of what was asked to be shown at all - "half the monsoon" is not a
#: monsoon total, whatever the arithmetic says, and neither is a monsoon where
#: every day rests on 1% of the district (full day-count, almost no weight).
#: A day-count measure alone cannot tell those two failures apart; the
#: weighted one catches both the same way (found by review).
MIN_COVERAGE_FOR_TRUST = 0.5

#: Bound violations closer than this (in the series' display units) to the
#: registered figure still count: float32 storage and the Kelvin conversion
#: both introduce rounding far smaller than this.
_TOLERANCE = 1e-3

#: The store writes every value as float32 (``pyarrow.float32()``); a fill
#: sentinel compared after that round trip can be off by its own
#: machine-epsilon fraction, not by a fixed absolute amount. MERRA-2's
#: sentinel is 1e15, where 1e-9 relative (the first version of this check)
#: is far tighter than float32 can even represent - found by review, where a
#: realistic float32-stored 1e15 leak was missed and mis-reported as an
#: ordinary bound violation instead.
_FLOAT32_EPS = 2.0**-23

#: Confidence factors below this count stay HIGH; at or above it, MEDIUM; at
#: or above double it, LOW. See :func:`_confidence`.
CONFIDENCE_DOWNGRADE_LIMIT = 1


class IssueSeverity(StrEnum):
    CAVEAT = "caveat"
    REJECT = "reject"


class ConfidenceLevel(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True, slots=True)
class VerifyIssue:
    """One thing the verifier found, true of this specific answer."""

    code: str
    severity: IssueSeverity
    message: str

    def __str__(self) -> str:
        return f"[{self.severity.value}:{self.code}] {self.message}"


@dataclass(frozen=True, slots=True)
class VerifyReport:
    """Everything the verifier decided about one computed answer."""

    ok: bool
    confidence: ConfidenceLevel
    issues: tuple[VerifyIssue, ...]
    #: Registry limitation codes that must appear on the answer card,
    #: independent of anything specific to this computation.
    limitation_codes: tuple[str, ...]

    @property
    def caveats(self) -> tuple[VerifyIssue, ...]:
        return tuple(i for i in self.issues if i.severity is IssueSeverity.CAVEAT)

    @property
    def rejections(self) -> tuple[VerifyIssue, ...]:
        return tuple(i for i in self.issues if i.severity is IssueSeverity.REJECT)


def verify(result: AnalysisResult) -> VerifyReport:
    """Check ``result`` and report whether it may be shown, and how confidently."""
    variable = result.spec.product_variable()
    issues: list[VerifyIssue] = []
    issues += _check_units(result)
    issues += _check_series_values(result.series, variable, "period")
    issues += _check_coverage(result.coverage, "period")
    if result.anomaly is not None:
        issues += _check_anomaly(result, variable)

    limitation_codes = _limitation_codes(result)
    confidence = _confidence(result, issues)
    ok = not any(i.severity is IssueSeverity.REJECT for i in issues)
    return VerifyReport(
        ok=ok, confidence=confidence, issues=tuple(issues), limitation_codes=limitation_codes
    )


# --- units ------------------------------------------------------------------------


def _is_finite(value: float | None) -> bool:
    return value is None or math.isfinite(value)


def _check_units(result: AnalysisResult) -> list[VerifyIssue]:
    issues: list[VerifyIssue] = []
    if result.units not in DISPLAY_DECIMALS:
        issues.append(
            VerifyIssue(
                "unit_unknown",
                IssueSeverity.REJECT,
                f"the result is reported in {result.units!r}, which has no declared "
                "display precision; the engine and the verifier disagree about units",
            )
        )
    if result.operation is Operation.ANOMALY and result.anomaly is not None:
        expected = {"percent", result.anomaly.units}
        if result.units not in expected:
            issues.append(
                VerifyIssue(
                    "unit_unknown",
                    IssueSeverity.REJECT,
                    f"an anomaly's headline must be reported in percent or in "
                    f"{result.anomaly.units!r}, not {result.units!r}",
                )
            )
    for label, value in (
        ("value", result.value),
        *((f"series[{day}]", v) for day, v in result.series),
    ):
        if not _is_finite(value):
            issues.append(
                VerifyIssue(
                    "non_finite_value",
                    IssueSeverity.REJECT,
                    f"{label} is {value!r}, not a finite number",
                )
            )
    if result.anomaly is not None:
        for label, value in (
            ("anomaly.absolute", result.anomaly.absolute),
            ("anomaly.percent", result.anomaly.percent),
            ("anomaly.normal", result.anomaly.normal),
            *(
                (f"baseline {window.year} series[{day}]", v)
                for window in result.anomaly.windows
                for day, v in window.series
            ),
        ):
            if not _is_finite(value):
                issues.append(
                    VerifyIssue(
                        "non_finite_value",
                        IssueSeverity.REJECT,
                        f"{label} is {value!r}, not a finite number",
                    )
                )
    return issues


# --- physical bounds and fill values, on a daily series only -------------------------


def _check_series_values(
    series: Sequence[tuple[dt.date, float | None]], variable: ProductVariable, scope: str
) -> list[VerifyIssue]:
    """Scan one daily series - the query period's, or one baseline window's - for a
    leaked fill value or a value outside ``variable``'s registered physical range."""
    conversion = conversion_for(variable)
    low = to_display_level(variable.valid_min, conversion)
    high = to_display_level(variable.valid_max, conversion)
    if low is not None and high is not None and low > high:
        low, high = (
            high,
            low,
        )  # a negative offset can flip the order; compare the range, not the ends
    fill = (
        to_display_level(variable.fill_value, conversion)
        if variable.fill_value is not None
        else None
    )
    fill_tolerance = max(_TOLERANCE, abs(fill) * _FLOAT32_EPS) if fill is not None else 0.0

    out_of_bounds: list[str] = []
    leaked_fill: list[str] = []
    for day, value in series:
        if value is None:
            continue
        if fill is not None and math.isclose(value, fill, rel_tol=0, abs_tol=fill_tolerance):
            leaked_fill.append(day.isoformat())
            continue
        if low is not None and value < low - _TOLERANCE:
            out_of_bounds.append(f"{day.isoformat()}={value!r}<{low!r}")
        elif high is not None and value > high + _TOLERANCE:
            out_of_bounds.append(f"{day.isoformat()}={value!r}>{high!r}")

    issues: list[VerifyIssue] = []
    if leaked_fill:
        issues.append(
            VerifyIssue(
                "fill_value_leaked",
                IssueSeverity.REJECT,
                f"{len(leaked_fill)} day(s) of the {scope} carry {variable.name}'s fill sentinel "
                f"as if it were data, e.g. {', '.join(leaked_fill[:5])}; this is an ingestion bug, "
                "not weather",
            )
        )
    if out_of_bounds:
        issues.append(
            VerifyIssue(
                "physical_bound_violated",
                IssueSeverity.REJECT,
                f"{len(out_of_bounds)} day(s) of the {scope} fall outside {variable.name}'s "
                f"registered range [{variable.valid_min}, {variable.valid_max}] {variable.units}, "
                f"e.g. {', '.join(out_of_bounds[:5])}",
            )
        )
    return issues


# --- coverage -----------------------------------------------------------------------


def _check_coverage(coverage: Coverage, scope: str) -> list[VerifyIssue]:
    issues: list[VerifyIssue] = []
    if coverage.n_days_with_data == 0:
        issues.append(
            VerifyIssue("no_data", IssueSeverity.REJECT, f"the store holds no data for the {scope}")
        )
        return issues

    if coverage.mean_weight_fraction < MIN_COVERAGE_FOR_TRUST:
        issues.append(
            VerifyIssue(
                "coverage_insufficient",
                IssueSeverity.REJECT,
                f"the {scope} rests on {coverage.mean_weight_fraction:.0%} of the region, "
                f"time-averaged over the whole period (below the {MIN_COVERAGE_FOR_TRUST:.0%} "
                f"floor) - {coverage.n_days_with_data} of {coverage.n_days} days have any data "
                "at all, but a number resting on less than this of what was asked, whether from "
                "missing days or from thinly covered ones, is not an answer to it",
            )
        )
    elif coverage.missing_dates:
        issues.append(
            VerifyIssue(
                "coverage_gap",
                IssueSeverity.CAVEAT,
                f"{len(coverage.missing_dates)} of {coverage.n_days} days of the {scope} have no "
                f"data (e.g. {', '.join(d.isoformat() for d in coverage.missing_dates[:5])})",
            )
        )

    if coverage.partial_dates:
        issues.append(
            VerifyIssue(
                "partial_region_coverage",
                IssueSeverity.CAVEAT,
                f"{len(coverage.partial_dates)} day(s) of the {scope} rest on only part of the "
                f"region (as little as {coverage.min_weight_fraction:.0%} of its weight)",
            )
        )
    return issues


# --- anomaly-specific checks --------------------------------------------------------


def _check_anomaly(result: AnalysisResult, variable: ProductVariable) -> list[VerifyIssue]:
    anomaly = result.anomaly
    assert anomaly is not None
    issues: list[VerifyIssue] = []
    for window in anomaly.windows:
        window_issues = [
            *_check_series_values(window.series, variable, f"{window.year} baseline window"),
            *_check_coverage(window.coverage, f"{window.year} baseline window"),
        ]
        issues += (
            VerifyIssue(
                f"baseline_{i.code}", i.severity, f"baseline year {window.year}: {i.message}"
            )
            for i in window_issues
        )
    if anomaly.n_years == MIN_BASELINE_YEARS:
        issues.append(
            VerifyIssue(
                "baseline_thin",
                IssueSeverity.CAVEAT,
                f"the baseline holds exactly {MIN_BASELINE_YEARS} years, the minimum a normal "
                "is computed from; a longer baseline would be a steadier normal",
            )
        )
    if anomaly.overlaps_query:
        issues.append(
            VerifyIssue(
                "baseline_overlaps_query",
                IssueSeverity.CAVEAT,
                "the period being judged is part of its own baseline, which pulls the normal "
                "towards it and damps the anomaly by roughly one part in "
                f"{anomaly.n_years}",
            )
        )
    return issues


# --- registry limitations, surfaced as caveats -----------------------------------------

#: Limitation codes only worth surfacing when this specific answer actually
#: crosses the boundary they describe - the registry declares them universal
#: ("applies_to: *"), but attaching them to every single answer would bury the
#: caveats that are always true under one that is usually not relevant.
_CONDITIONAL_LIMITATIONS: dict[str, str] = {
    "imerg.late.version_token_change": "version_tokens",
}


def _limitation_codes(result: AnalysisResult) -> tuple[str, ...]:
    from earth_agent.registry import Severity, get_registry

    product = get_registry().get(result.product)
    variable = result.spec.product_variable()
    all_tokens = set(result.version_tokens)
    if result.anomaly is not None:
        all_tokens |= set(result.anomaly.baseline_version_tokens)

    codes = []
    for limitation in product.limitations_for(variable.name, severity=Severity.CAVEAT):
        field = _CONDITIONAL_LIMITATIONS.get(limitation.code)
        if field == "version_tokens" and len(all_tokens) <= 1:
            continue
        codes.append(limitation.code)
    return tuple(codes)


# --- confidence --------------------------------------------------------------------


#: Below this (time-averaged) weight fraction, incompleteness is severe enough
#: to count for two confidence factors rather than one - still above the
#: MIN_COVERAGE_FOR_TRUST reject floor, but most of the way to it.
_POOR_COVERAGE = 0.8


def _coverage_factors(coverage: Coverage) -> list[str]:
    """Exactly one coverage-related factor, never two for the same shortfall.

    An earlier version had ``not coverage.complete`` and
    ``coverage.fraction < 0.8`` as independent factors, which routinely both
    fired for the same handful of missing days and collapsed an ordinary
    70%-covered answer to the same LOW confidence as a fully rejected one.
    Found by review.
    """
    if coverage.mean_weight_fraction < _POOR_COVERAGE:
        return ["coverage_poor"]
    if not coverage.complete:
        return ["coverage_minor_gap"]
    return []


def _confidence_factors(result: AnalysisResult) -> list[str]:
    """Reasons to trust this specific number a little less. See the module docstring."""
    factors: list[str] = [*_coverage_factors(result.coverage)]
    if result.coverage.n_cells <= 1:
        factors.append("single_cell")
    if result.region.caveats:
        factors.append("boundary_caveat")
    if result.anomaly is not None:
        if result.anomaly.n_years == MIN_BASELINE_YEARS:
            factors.append("baseline_thin")
        windows = result.anomaly.windows
        if any(_coverage_factors(w.coverage) for w in windows):
            factors.append("baseline_coverage")
        if any(w.coverage.n_cells <= 1 for w in windows) and "single_cell" not in factors:
            factors.append("single_cell")
    return factors


def _confidence(result: AnalysisResult, issues: list[VerifyIssue]) -> ConfidenceLevel:
    if any(i.severity is IssueSeverity.REJECT for i in issues):
        return ConfidenceLevel.LOW
    score = len(_confidence_factors(result))
    if score >= CONFIDENCE_DOWNGRADE_LIMIT * 2:
        return ConfidenceLevel.LOW
    if score >= CONFIDENCE_DOWNGRADE_LIMIT:
        return ConfidenceLevel.MEDIUM
    return ConfidenceLevel.HIGH
