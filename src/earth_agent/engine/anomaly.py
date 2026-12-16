"""Anomaly against a climatology: absolute, percent and percentile (task P2-04).

An anomaly is a number minus a normal, so the definition of the normal *is* the
definition of the anomaly. This one is chosen to be stated in a sentence and
checked by hand:

    The period's value is compared with **the same calendar window in each
    baseline year**. The normal is the mean of those windows' values.

"The value" is the variable's natural aggregate over a period, read from the
registry: a **total** for a variable that sums (rainfall), a **mean** for one
that does not (temperature). So "was the 2024 monsoon wetter than the 10-year
average?" compares the 2024 June-September total with the ten June-September
totals of 2014-2023, and nothing else.

Three measures, each reported only where it means something:

``absolute``
    value - normal, in the period value's units. A *difference*, so a
    temperature anomaly is converted without the Kelvin offset.
``percent``
    (value - normal) / normal x 100, **only for a summed variable**. A
    percentage of a temperature level depends on whether it is written in
    Celsius or Kelvin, so it is not a quantity at all. Also withheld when the
    normal is zero - a dry-season normal of 0 mm makes any rain "infinitely"
    above normal.
``percentile``
    Where the period falls among the baseline windows, as a mid-rank:
    100 x (windows below + half the windows equal) / N. 50 is exactly typical;
    a value above every window scores 100 x (N - 0.5)/N, not 100, because N
    years cannot establish that something exceeds every possible year.

**Why per-window aggregates and not the daily climatology.** P1-07's daily
normals are means over a +/-5-day window, which is right for a daily chart and
wrong here: summing smoothed daily normals over a season smears rain across
the season's edges, and percentiles are not additive at all - the 90th
percentile of a season total is not the sum of daily 90th percentiles. The two
methods agree exactly when the daily window is zero and the baseline is
complete, and a test holds them to that.

**Both sides of the comparison must be complete, by the same rule - and "complete"
means the whole region, not just a non-null value.** A season total short of
days is short of rain, so for a summed variable every day must be present and
fully covered (``weight_fraction`` at or above :data:`~earth_agent.engine.analysis.FULL_COVERAGE`);
for a mean, :data:`MIN_WINDOW_COMPLETENESS`, the same 98% P1-07 requires of a
climatology year, with no partially covered day at all. The rule applies to
every baseline window *and* to the period being judged. An incomplete baseline
is refused, naming the years, never computed from whichever windows happen to
be present and labelled with the full window - the same rule
``data.climatology.check_coverage`` applies.

The period rule was added after it was needed. A store year holding 31 of its
366 days produced "Latur's 2024 monsoon was 59% below normal": a partial total
against complete normals, arithmetically correct and entirely false. A plain
total over a short period is still computed (and flagged by the verifier,
P2-07), because "how much rain fell in the days we hold" is at least a true
statement about those days. An anomaly over a short period is not a true
statement about anything.

Review found the completeness check applied this correctly to *missing* days
and not to *thinly covered* ones: a baseline window where every day had some
value, built almost entirely from a sliver of the district's grid-cell weight,
passed the day-count check and fed an amplified, mostly fabricated value into
the normal. The check now uses the same full-coverage test ``region_series``
already computes per day, for exactly this reason.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from earth_agent.engine.analysis import (
    AnalysisResult,
    Coverage,
    EngineError,
    aggregate,
    coverage_of,
    load_series,
    method_for,
)
from earth_agent.engine.regions import ResolvedRegion
from earth_agent.engine.source import Source, SourceError
from earth_agent.engine.spec import BaselineSpec, Operation, Period, QuerySpec
from earth_agent.engine.units import (
    conversion_for,
    display_round,
    result_units,
    to_display_level,
)

__all__ = [
    "MIN_WINDOW_COMPLETENESS",
    "AnomalyResult",
    "BaselineWindow",
    "analyse_anomaly",
    "mid_rank_percentile",
    "quantile",
]

#: A mean-aggregated baseline window must hold at least this fraction of its
#: days. Mirrors ``data.climatology.MIN_YEAR_COMPLETENESS``, which cannot be
#: imported without numpy; a test pins the two together. A summed variable
#: needs every day - see the module docstring.
MIN_WINDOW_COMPLETENESS = 0.98


@dataclass(frozen=True, slots=True)
class BaselineWindow:
    """One baseline year's window, and what the store held for it."""

    year: int
    period: Period
    #: The window's aggregate, display units. ``None`` when the window held no data.
    value: float | None
    coverage: Coverage
    version_tokens: tuple[str, ...]
    #: The window's own daily values, display units - same shape as
    #: :data:`~earth_agent.engine.analysis.AnalysisResult.series`, so the
    #: verifier can scan a baseline year for a fill-value leak or a
    #: physical-bound violation exactly as it scans the query period. Without
    #: this, a corrupted day inside a baseline year would be summed straight
    #: into the normal with nothing to check it against (found by review).
    series: tuple[tuple[dt.date, float | None], ...]


@dataclass(frozen=True, slots=True)
class AnomalyResult:
    """The three measures, the normal they are measured against, and the windows behind it."""

    #: "total" or "mean": what was aggregated over the period and each window.
    quantity: str
    #: The period's aggregate and the normal, in ``units``.
    value: float
    normal: float
    units: str
    #: value - normal, in ``units``.
    absolute: float
    #: Percent of normal; ``None`` with ``percent_withheld`` saying why.
    percent: float | None
    percent_withheld: str
    #: Mid-rank percentile among the baseline windows, 0-100.
    percentile: float
    #: How many windows were below, equal to and above the period's value.
    below: int
    equal: int
    above: int
    #: Sample standard deviation of the window values, in ``units``.
    std: float | None
    p10: float
    p50: float
    p90: float
    baseline: BaselineSpec
    windows: tuple[BaselineWindow, ...]
    #: True when the period is part of its own normal (reference or explicit baselines only).
    overlaps_query: bool
    baseline_version_tokens: tuple[str, ...]

    @property
    def n_years(self) -> int:
        return len(self.windows)

    def reported(self, measure: str) -> float | None:
        """A measure rounded as an answer states it."""
        units = {"percent": "percent", "percentile": "percentile"}.get(measure, self.units)
        return display_round(getattr(self, measure), units)


# --- small, hand-checkable statistics -----------------------------------------------


def mid_rank_percentile(value: float, sample: list[float]) -> tuple[float, int, int, int]:
    """``(percentile, below, equal, above)`` of ``value`` within ``sample``.

    The rank is bounded away from both edges: a value outside the whole sample
    never scores exactly 0 or 100. N years cannot establish that something
    exceeds, or falls short of, every year there will ever be, so the plain
    mid-rank formula (``below + 0.5 x equal``) is clamped to ``[0.5, N - 0.5]``
    before it is turned into a percentage. Found by review: an earlier version
    computed the plain formula, which reaches exactly 100 (or 0) whenever the
    value lies strictly outside the sample - silently breaking the promise this
    docstring already made.
    """
    below = sum(1 for s in sample if s < value)
    equal = sum(1 for s in sample if s == value)
    above = len(sample) - below - equal
    n = len(sample)
    rank = min(max(below + 0.5 * equal, 0.5), n - 0.5)
    return 100.0 * rank / n, below, equal, above


def quantile(sample: list[float], q: float) -> float:
    """Linear-interpolation quantile (numpy's default, Hyndman & Fan type 7), in pure Python.

    Written out so the engine needs no numpy and an exported notebook can show
    the arithmetic in five lines.
    """
    ordered = sorted(sample)
    if not ordered:
        raise ValueError("quantile of an empty sample")
    position = (len(ordered) - 1) * q
    lower = math.floor(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _sample_std(sample: list[float]) -> float | None:
    if len(sample) < 2:
        return None
    mean = math.fsum(sample) / len(sample)
    return math.sqrt(math.fsum((s - mean) ** 2 for s in sample) / (len(sample) - 1))


# --- the computation -------------------------------------------------------------------


def analyse_anomaly(spec: QuerySpec, region: ResolvedRegion, source: Source) -> AnalysisResult:
    """The anomaly of ``spec.period`` against ``spec.baseline``. Called by ``analysis.analyse``."""
    if spec.operation is not Operation.ANOMALY or spec.baseline is None:
        raise EngineError("not_an_anomaly", "analyse_anomaly needs an anomaly spec with a baseline")

    product = spec.product()
    variable = spec.product_variable()
    conversion = conversion_for(variable)
    sums = variable.aggregation.value == "sum"
    base_operation = Operation.TOTAL if sums else Operation.MEAN
    units = result_units(base_operation, variable)

    # Every year file the answer reads must share one provenance, period and
    # baseline alike: a normal built under one boundary vintage and compared
    # with a period built under another compares two different places.
    windows_periods = spec.baseline_periods()
    years = {
        y for p in (spec.period, *windows_periods) for y in range(p.start.year, p.end.year + 1)
    }
    try:
        metadata = source.metadata(years)
    except SourceError as error:
        raise EngineError("store_unavailable", str(error)) from None

    def complete(coverage: Coverage) -> bool:
        # A day only counts as present if the FULL region had data that day.
        # Checking n_days_with_data alone (days with *any* value) would accept
        # a window built almost entirely from a sliver of a district's weight -
        # the same silent-shortfall bug this module exists to refuse, wearing
        # thin coverage instead of a missing day. Found by review.
        if sums:
            return coverage.complete
        return coverage.fraction >= MIN_WINDOW_COMPLETENESS and not coverage.partial_dates

    rule = (
        "every day, fully covered,"
        if sums
        else f"{MIN_WINDOW_COMPLETENESS:.0%} of its days, fully covered,"
    )

    series = load_series(spec, region, source, spec.period)
    period_coverage = coverage_of(series, len(region.district_ids))
    period_native, _ = aggregate(base_operation, series)
    if period_native is None or not complete(period_coverage):
        raise EngineError(
            "period_incomplete",
            f"the store holds {period_coverage.n_days_with_data} of {period_coverage.n_days} "
            f"days of {variable.name} for {region.label} over {spec.period.label}"
            + (
                f", and {len(period_coverage.partial_dates)} of those days used only part of "
                f"the region's weight (down to {period_coverage.min_weight_fraction:.0%})"
                if period_coverage.partial_dates
                else ""
            )
            + f". An anomaly needs {rule} of the period, by the same rule as each baseline "
            "window: a partial value set against complete normals would report the missing or "
            "thinly covered days as weather.",
        )

    windows: list[BaselineWindow] = []
    short: list[str] = []
    for year, window in zip(spec.baseline.years, windows_periods, strict=True):
        window_series = load_series(spec, region, source, window)
        coverage = coverage_of(window_series, len(region.district_ids))
        native, _ = aggregate(base_operation, window_series)
        if native is None or not complete(coverage):
            detail = f"{coverage.n_days_with_data}/{coverage.n_days} days"
            if coverage.partial_dates:
                detail += f", {len(coverage.partial_dates)} partially covered"
            short.append(f"{year}: {detail}")
        windows.append(
            BaselineWindow(
                year=year,
                period=window,
                value=to_display_level(native, conversion),
                coverage=coverage,
                version_tokens=tuple(sorted({t for d in window_series for t in d.version_tokens})),
                series=tuple(
                    (d.date, to_display_level(d.value, conversion)) for d in window_series
                ),
            )
        )
    if short:
        raise EngineError(
            "baseline_incomplete",
            f"the store does not cover baseline {spec.baseline.label} for {region.label}: "
            f"{len(short)} window(s) short ({', '.join(short[:6])}"
            + (f" and {len(short) - 6} more" if len(short) > 6 else "")
            + f"). A baseline window must hold {rule}; a normal computed from the windows that "
            "happen to be present, under the full window's label, is the approximation this "
            "product refuses.",
        )

    sample = [w.value for w in windows]
    value = to_display_level(period_native, conversion)
    normal = math.fsum(sample) / len(sample)
    # Both are levels in display units, so the Kelvin offset cancels here; no
    # difference conversion is needed, and none must be applied twice.
    absolute = value - normal

    if not sums:
        percent, withheld = (
            None,
            "a percentage of a temperature level depends on its scale, so none is given",
        )
    elif normal <= 0:
        percent, withheld = None, "the normal is zero, so a percentage of it is undefined"
    else:
        percent, withheld = 100.0 * absolute / normal, ""

    percentile, below, equal, above = mid_rank_percentile(value, sample)

    anomaly = AnomalyResult(
        quantity=base_operation.value,
        value=value,
        normal=normal,
        units=units,
        absolute=absolute,
        percent=percent,
        percent_withheld=withheld,
        percentile=percentile,
        below=below,
        equal=equal,
        above=above,
        std=_sample_std(sample),
        p10=quantile(sample, 0.1),
        p50=quantile(sample, 0.5),
        p90=quantile(sample, 0.9),
        baseline=spec.baseline,
        windows=tuple(windows),
        overlaps_query=spec.baseline_overlaps_query,
        baseline_version_tokens=tuple(sorted({t for w in windows for t in w.version_tokens})),
    )

    # The headline number: percent of normal where it means something, else the
    # absolute difference. Every measure stays available on ``anomaly``.
    headline, headline_units = (percent, "percent") if percent is not None else (absolute, units)
    return AnalysisResult(
        spec=spec,
        region=region,
        product=product.short_name,
        collection_version=product.version,
        run=product.run.value,
        variable=variable.name,
        native_units=variable.units,
        operation=Operation.ANOMALY,
        value=headline,
        units=headline_units,
        when=None,
        series=tuple((d.date, to_display_level(d.value, conversion)) for d in series),
        coverage=period_coverage,
        version_tokens=tuple(sorted({t for d in series for t in d.version_tokens})),
        method=method_for(Operation.ANOMALY, region, metadata.get("method", ""))
        + f"; normal = mean of the {base_operation.value} over the same window in each of "
        f"{spec.baseline.label} ({spec.baseline.kind.value} baseline)",
        store_metadata=metadata,
        anomaly=anomaly,
    )
