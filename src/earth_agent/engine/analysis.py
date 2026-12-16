"""Analysis tools: total, mean, max, min and time series over a region (task P2-03).

Every number an answer states is produced by a function in this module or in
:mod:`earth_agent.engine.anomaly`, from rows the derived store holds. There is
no model call, no network access and no randomness: the same spec over the
same store returns the same result, bit for bit, which is what lets an exported
notebook reproduce it.

**A region's daily value.** For one district it is the stored value. For a
state it is the mean over the union of its district polygons, which - because
districts do not overlap - is exactly::

    state_value = sum(W_d * wf_d * v_d) / sum(W_d * wf_d)    over districts with data

where ``W_d`` is the district's total zonal weight and ``wf_d`` the fraction of
it that had data that day. This is the same renormalisation the zonal pipeline
applies to cells within a district (P1-05), one level up.

**Missing is not zero.** A day the store does not hold, or holds with no data,
is left out of every sum and every mean, and counted in the coverage report. A
rainfall total over a period with three missing days is therefore *short*, and
the result says so - the verifier (P2-07) decides whether that is a caveat or a
refusal. Filling the gap with zeros would make the total look complete and be
wrong; filling it with anything else would be inventing data.

**Sums are exact.** ``math.fsum`` rather than ``sum``: the result is the
correctly rounded sum of the stored values, independent of their order, so a
notebook that reads the same rows in a different order gets the same number.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from earth_agent.engine.regions import Resolution, ResolvedRegion, get_resolver
from earth_agent.engine.source import DailyRow, Source, SourceError
from earth_agent.engine.spec import Operation, Period, QuerySpec, RegionType, parse_spec
from earth_agent.engine.units import (
    conversion_for,
    display_round,
    result_units,
    to_display_level,
)

if TYPE_CHECKING:  # pragma: no cover
    from earth_agent.engine.anomaly import AnomalyResult

__all__ = [
    "FULL_COVERAGE",
    "AnalysisResult",
    "Coverage",
    "DayValue",
    "EngineError",
    "RegionUnresolved",
    "aggregate",
    "analyse",
    "coverage_of",
    "open_source",
    "region_series",
]

#: A day counts as fully covered at or above this weight fraction. The store
#: writes float32, so 1.0 can come back as 0.99999994.
FULL_COVERAGE = 0.999


class EngineError(RuntimeError):
    """The engine cannot compute this answer. ``code`` is stable; ``message`` is for people."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"[{code}] {message}")


class RegionUnresolved(EngineError):
    """The region did not resolve to districts. Carries the resolver's answer, clarification included."""

    def __init__(self, resolution: Resolution) -> None:
        self.resolution = resolution
        super().__init__(resolution.code or resolution.status.value, resolution.message)


@dataclass(frozen=True, slots=True)
class DayValue:
    """One day of a region's series, in native units, with what it rests on."""

    date: dt.date
    #: ``None`` when no district in the region had data that day.
    value: float | None
    #: Fraction of the region's total weight that carried data.
    weight_fraction: float
    #: Grid cells intersecting the region, summed over its districts: a cell on
    #: a boundary between two districts of a state counts once for each.
    n_cells: int
    #: Cells that actually carried data that day.
    n_contributing: int
    #: Districts with a value that day.
    districts_present: int
    version_tokens: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Coverage:
    """How much of what was asked for the answer actually rests on."""

    n_days: int
    n_days_with_data: int
    missing_dates: tuple[dt.date, ...]
    #: Days with data from only part of the region (weight fraction below FULL_COVERAGE).
    partial_dates: tuple[dt.date, ...]
    min_weight_fraction: float | None
    #: Grid cells intersecting the region (per-district counts summed for a
    #: state). One is the MERRA-2 honesty number: a district resting on one
    #: cell must be able to say so.
    n_cells: int
    n_districts: int
    #: Mean of every day's weight fraction over the WHOLE period, missing days
    #: counted as 0 - an area-time-weighted coverage measure, not just a count
    #: of days with any data. A day present at 1% of the region's weight counts
    #: as 1% of a day here, not as a whole day the way ``fraction`` counts it.
    #: Found by review (P2-07): a day-count measure alone cannot tell "half the
    #: days are missing" apart from "every day is 1% covered" even though the
    #: second is the worse answer.
    mean_weight_fraction: float

    @property
    def complete(self) -> bool:
        return not self.missing_dates and not self.partial_dates

    @property
    def fraction(self) -> float:
        return self.n_days_with_data / self.n_days if self.n_days else 0.0


@dataclass(frozen=True)
class AnalysisResult:
    """A computed answer: the number, its units, and everything it rests on."""

    spec: QuerySpec
    region: ResolvedRegion
    product: str
    collection_version: str
    run: str
    #: The variable inside the product's files, e.g. ``T2MMAX``.
    variable: str
    native_units: str
    operation: Operation
    #: Full precision, display units. ``None`` for a time series, or when no day had data.
    value: float | None
    units: str
    #: The date of the extreme, for ``max`` and ``min``.
    when: dt.date | None
    #: The region's daily values over the period, display units, ``None`` where missing.
    series: tuple[tuple[dt.date, float | None], ...]
    coverage: Coverage
    version_tokens: tuple[str, ...]
    method: str
    #: The store's provenance block, shared by every year file the answer read.
    store_metadata: Mapping = field(default_factory=dict)
    anomaly: AnomalyResult | None = None

    @property
    def reported_value(self) -> float | None:
        """The value as an answer states it, rounded at the units' display precision."""
        return display_round(self.value, self.units)


# --- the region's daily series --------------------------------------------------


def region_series(
    rows: Sequence[DailyRow],
    district_ids: Sequence[str],
    period: Period,
    weights: Mapping[str, float] | None = None,
) -> tuple[DayValue, ...]:
    """Collapse district rows into one value per day of ``period``.

    One district needs no weights. Several need every district's total weight,
    and a district without one is an error rather than a silent zero weight.
    """
    if not district_ids:
        raise EngineError("empty_region", "a region with no districts has no value")
    if len(set(district_ids)) != len(district_ids):
        # A resolved region never produces this; caught here anyway, because a
        # duplicate would silently double a district's weight in the state
        # mean below rather than raising.
        raise EngineError("duplicate_district", f"{district_ids!r} names the same district twice")
    single = len(district_ids) == 1
    if not single:
        if weights is None:
            raise EngineError("weights_missing", "a multi-district region needs district weights")
        absent = [d for d in district_ids if d not in weights]
        if absent:
            raise EngineError(
                "weights_missing",
                f"no zonal weight for {len(absent)} district(s), e.g. {absent[:3]}; "
                "re-export them with tools/build_store.py --weights-only",
            )
        region_weight = math.fsum(weights[d] for d in district_ids)

    wanted = set(district_ids)
    by_day: dict[dt.date, list[DailyRow]] = {}
    for row in rows:
        if row.district_id in wanted and period.start <= row.date <= period.end:
            by_day.setdefault(row.date, []).append(row)

    series: list[DayValue] = []
    for day in period.days():
        todays = by_day.get(day, [])
        cells = sum(r.n_cells for r in todays)
        contributing = sum(r.n_contributing for r in todays)
        tokens = tuple(sorted({r.version_token for r in todays if r.version_token}))
        valued = [r for r in todays if r.value is not None]

        if not valued:
            series.append(DayValue(day, None, 0.0, cells, contributing, 0, tokens))
            continue

        if single:
            row = valued[0]
            series.append(
                DayValue(day, row.value, row.weight_fraction, cells, contributing, 1, tokens)
            )
            continue

        effective = [(weights[r.district_id] * r.weight_fraction, r.value) for r in valued]
        denominator = math.fsum(w for w, _ in effective)
        if denominator <= 0:
            series.append(DayValue(day, None, 0.0, cells, contributing, len(valued), tokens))
            continue
        value = math.fsum(w * v for w, v in effective) / denominator
        series.append(
            DayValue(
                day,
                value,
                denominator / region_weight,
                cells,
                contributing,
                len(valued),
                tokens,
            )
        )
    return tuple(series)


def coverage_of(series: Sequence[DayValue], n_districts: int) -> Coverage:
    present = [d for d in series if d.value is not None]
    return Coverage(
        n_days=len(series),
        n_days_with_data=len(present),
        missing_dates=tuple(d.date for d in series if d.value is None),
        partial_dates=tuple(d.date for d in present if d.weight_fraction < FULL_COVERAGE),
        min_weight_fraction=min((d.weight_fraction for d in present), default=None),
        n_cells=max((d.n_cells for d in series), default=0),
        n_districts=n_districts,
        mean_weight_fraction=(math.fsum(d.weight_fraction for d in series) / len(series))
        if series
        else 0.0,
    )


# --- the operations ----------------------------------------------------------------


def aggregate(
    operation: Operation, series: Sequence[DayValue]
) -> tuple[float | None, dt.date | None]:
    """``(value, date_of_extreme)`` in native units, over the days that have data.

    ``max`` and ``min`` report the earliest day on a tie, so the answer does not
    depend on the order rows came back in.
    """
    present = [d for d in series if d.value is not None]
    if not present:
        return None, None
    values = [d.value for d in present]
    if operation is Operation.TOTAL:
        return math.fsum(values), None
    if operation is Operation.MEAN:
        return math.fsum(values) / len(values), None
    if operation is Operation.MAX:
        best = max(values)
        return best, next(d.date for d in present if d.value == best)
    if operation is Operation.MIN:
        best = min(values)
        return best, next(d.date for d in present if d.value == best)
    if operation is Operation.TIMESERIES:
        return None, None
    raise EngineError("operation_unsupported", f"aggregate() does not compute {operation.value}")


_METHOD: dict[Operation, str] = {
    Operation.TOTAL: "sum of the region's daily values over the days with data",
    Operation.MEAN: "mean of the region's daily values over the days with data",
    Operation.MAX: "largest of the region's daily values (earliest day on a tie)",
    Operation.MIN: "smallest of the region's daily values (earliest day on a tie)",
    Operation.TIMESERIES: "the region's daily values, one per day",
    Operation.ANOMALY: "the period's value against the same window in each baseline year",
}


def _region_method(region: ResolvedRegion, store_method: str) -> str:
    if region.type is RegionType.STATE:
        return (
            f"district values ({store_method}) combined over the state as a weighted mean, "
            "weight = district total weight x fraction with data"
        )
    return store_method


def method_for(operation: Operation, region: ResolvedRegion, store_method: str) -> str:
    return f"{_METHOD[operation]}; daily value: {_region_method(region, store_method)}"


# --- the entry point ----------------------------------------------------------------


def open_source(spec: QuerySpec) -> Source:
    """The derived store for the product and variable ``spec`` is answered from."""
    from earth_agent.engine.source import ParquetSource

    return ParquetSource(spec.product().short_name, spec.product_variable().name)


def resolve(spec: QuerySpec, resolver=None) -> ResolvedRegion:
    resolution = (resolver or get_resolver()).resolve(spec.region)
    if not resolution.resolved:
        raise RegionUnresolved(resolution)
    return resolution.region


def load_series(
    spec: QuerySpec, region: ResolvedRegion, source: Source, period: Period
) -> tuple[DayValue, ...]:
    rows = source.daily(region.district_ids, period.start, period.end)
    weights = source.district_weights() if len(region.district_ids) > 1 else None
    return region_series(rows, region.district_ids, period, weights)


def analyse(
    spec: QuerySpec | dict, *, source: Source | None = None, resolver=None
) -> AnalysisResult:
    """Compute the answer to ``spec``. The engine's single entry point.

    Raises :class:`RegionUnresolved` (with the clarification) when the region
    is ambiguous, unknown or refused, and :class:`EngineError` when the store
    cannot serve the request honestly.
    """
    spec = parse_spec(spec)  # re-validates an instance: nothing unchecked gets in
    region = resolve(spec, resolver)
    product = spec.product()
    variable = spec.product_variable()
    source = source or open_source(spec)
    if (source.short_name, source.variable) != (product.short_name, variable.name):
        raise EngineError(
            "source_mismatch",
            f"the spec is answered from {product.short_name}/{variable.name}, "
            f"but the source holds {source.short_name}/{source.variable}",
        )

    if spec.operation is Operation.ANOMALY:
        from earth_agent.engine.anomaly import analyse_anomaly

        return analyse_anomaly(spec, region, source)

    series = load_series(spec, region, source, spec.period)
    try:
        metadata = source.metadata(range(spec.period.start.year, spec.period.end.year + 1))
    except SourceError as error:
        raise EngineError("store_unavailable", str(error)) from None

    conversion = conversion_for(variable)
    native, when = aggregate(spec.operation, series)
    return AnalysisResult(
        spec=spec,
        region=region,
        product=product.short_name,
        collection_version=product.version,
        run=product.run.value,
        variable=variable.name,
        native_units=variable.units,
        operation=spec.operation,
        value=to_display_level(native, conversion),
        units=result_units(spec.operation, variable),
        when=when,
        series=tuple((d.date, to_display_level(d.value, conversion)) for d in series),
        coverage=coverage_of(series, len(region.district_ids)),
        version_tokens=tuple(sorted({t for d in series for t in d.version_tokens})),
        method=method_for(spec.operation, region, metadata.get("method", "")),
        store_metadata=metadata,
    )
