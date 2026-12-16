"""The query spec: the only input the analysis engine accepts (task P2-01).

A :class:`QuerySpec` says *what* to compute - variable, region, period,
operation, baseline, and which run of which product - and nothing about *how*.
Every function in :mod:`earth_agent.engine` takes one, and constructing one runs
every rule below, so an invalid request cannot reach a computation.

**Where the facts come from.** Record bounds, which product serves a variable,
which run is the default and how a variable aggregates over time are all read
from the product registry, never written here. The Phase 0 prototype kept its
own table of record-start dates; two copies of a fact are two chances for them
to disagree, so that table is gone.

**Errors carry codes, not just sentences.** Each problem has a stable ``code``
- several match the refusal reason codes in ``benchmark/gold_v0.yaml``
(``before_record_start``, ``sub_grid_scale``, ``run_unavailable_for_period``) -
so the refusal engine (P3-04) can turn a rejected spec into an honest refusal
without parsing English.

**Three kinds of baseline, because "the baseline must end before the query"
is right for one of them and wrong for the others** (ADR 0013, resolved in
ADR 0016):

``reference``
    The product's fixed normal, 2001-2020. Comparing 2015 against it is
    ordinary climatology even though 2015 lies inside it, so overlap is
    *allowed* - and flagged, because a period inside its own normal pulls the
    normal towards itself and damps the anomaly by about 1/N.
``trailing``
    "The 10-year average", "the previous 20 years". Defined relative to the
    query, so it must end exactly the year before the query starts. This is
    the rule the planner model broke four times in 22 (ADR 0007): it is now a
    definition, not a check.
``explicit``
    A window the user named outright ("compared with 2005-2014"). Honoured as
    asked; overlap is allowed and flagged, exactly as for the reference.

Every kind needs at least :data:`MIN_BASELINE_YEARS` years. A two-year
"baseline" is a comparison between two seasons, not a climatology.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_core import PydanticCustomError

if TYPE_CHECKING:  # pragma: no cover
    from earth_agent.registry import Product, ProductVariable

__all__ = [
    "DEFAULT_BASELINE_YEARS",
    "MIN_BASELINE_YEARS",
    "QUERY_SPEC_JSON_SCHEMA",
    "SCHEMA_PATH",
    "SPEC_VERSION",
    "BaselineKind",
    "BaselineSpec",
    "Operation",
    "Period",
    "Problem",
    "QuerySpec",
    "Region",
    "RegionType",
    "RunPolicy",
    "SpecError",
    "Variable",
    "check_spec",
    "json_schema_text",
    "parse_spec",
    "shift_period",
]

#: Bumped when a field's meaning changes. Stored with every answer, so an
#: answer computed under an older meaning is never silently re-read under a new one.
SPEC_VERSION = 1

#: The reference normal (ADR 0013). Mirrors ``data.climatology.DEFAULT_BASELINE``,
#: which cannot be imported here without pulling numpy into every consumer of the
#: spec; a test pins the two together.
DEFAULT_BASELINE_YEARS: tuple[int, int] = (2001, 2020)

#: Fewer years than this is a comparison, not a climatology.
MIN_BASELINE_YEARS = 5

_MAX_NAME_LENGTH = 120


# --- vocabulary --------------------------------------------------------------


class Variable(StrEnum):
    """What can be asked about. Anything outside this list must be refused."""

    PRECIPITATION = "precipitation"
    TEMPERATURE_MEAN = "temperature_mean"
    TEMPERATURE_MAX = "temperature_max"
    TEMPERATURE_MIN = "temperature_min"


class RegionType(StrEnum):
    """Spatial unit. ``POINT`` exists so the refusal engine can reject it loudly:
    the median Indian district is about one MERRA-2 grid cell, so a point request
    is never honestly answerable from these products."""

    DISTRICT = "district"
    STATE = "state"
    POINT = "point"


class Operation(StrEnum):
    """What to compute. ``ANOMALY`` requires a baseline; the rest forbid one.

    ``TOTAL`` is only meaningful for a variable that sums over time. A "total
    temperature" is not a quantity, and the registry's ``aggregation`` field is
    what says which variables sum.
    """

    TOTAL = "total"
    MEAN = "mean"
    MAX = "max"
    MIN = "min"
    TIMESERIES = "timeseries"
    ANOMALY = "anomaly"


class BaselineKind(StrEnum):
    """Which kind of normal an anomaly is measured against. See the module docstring."""

    REFERENCE = "reference"
    TRAILING = "trailing"
    EXPLICIT = "explicit"


class RunPolicy(StrEnum):
    """Which product run answers the question.

    ``DEFAULT`` is whatever the registry names as the default source for the
    variable - IMERG Late for rainfall at every date, MERRA-2 for temperature.
    ``FINAL`` is the explicit opt-in to the gauge-calibrated research run, and
    is only possible for a period the Final record covers (ADR 0005). There is
    deliberately no "best available" policy: choosing a run by date is the
    silent run-mixing ADR 0005 forbids.
    """

    DEFAULT = "default"
    FINAL = "final"


# --- problems ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Problem:
    """One reason a spec is not executable."""

    code: str
    message: str
    field: str = ""

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


class SpecError(ValueError):
    """Raised by :func:`parse_spec` with every problem found, not just the first."""

    def __init__(self, problems: list[Problem]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(str(p) for p in problems))

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(problem.code for problem in self.problems)


# --- parts ---------------------------------------------------------------------


class _Frozen(BaseModel):
    # str_strip_whitespace: a name of spaces is no name, and " Surat " and
    # "Surat" must be one request with one fingerprint.
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Region(_Frozen):
    """Where, as the user named it. Resolving the name is P2-02's job, not this one's.

    ``state`` narrows a district name that exists in more than one state
    (Aurangabad, Pratapgarh, Bilaspur, Hamirpur, Balrampur). It is ``None``
    until somebody - the user, or a clarification - supplies it.
    """

    name: str = Field(min_length=1, max_length=_MAX_NAME_LENGTH)
    type: RegionType
    state: str | None = Field(default=None, min_length=1, max_length=_MAX_NAME_LENGTH)


class Period(_Frozen):
    """An inclusive range of UTC days. Both ends are counted."""

    start: dt.date
    end: dt.date

    @property
    def n_days(self) -> int:
        return (self.end - self.start).days + 1

    def days(self) -> list[dt.date]:
        return [self.start + dt.timedelta(days=offset) for offset in range(self.n_days)]

    def overlaps(self, other: Period) -> bool:
        return self.start <= other.end and other.start <= self.end

    @property
    def label(self) -> str:
        return f"{self.start.isoformat()} to {self.end.isoformat()}"


def _replace_year(day: dt.date, year: int) -> dt.date:
    """``day`` moved to ``year``; 29 February becomes 28 February in a common year."""
    if day.month == 2 and day.day == 29:
        try:
            return day.replace(year=year)
        except ValueError:
            return dt.date(year, 2, 28)
    return day.replace(year=year)


def shift_period(period: Period, year: int) -> Period:
    """The same calendar window, starting in ``year`` instead.

    A period crossing a year boundary keeps crossing it: rabi 2020
    (2020-10-01 to 2021-03-31) shifted to 2010 is 2010-10-01 to 2011-03-31.
    A baseline year is therefore the year a season *starts* in.

    29 February is the one date that does not exist in every year; it maps to
    28 February. A period that includes 29 February is one day longer than the
    same window in a common year, and for a summed variable that is a real
    (about 1/120 for a season) effect. It is reported, not hidden: the anomaly
    result records the day count of every baseline window.
    """
    span = period.end.year - period.start.year
    return Period(
        start=_replace_year(period.start, year), end=_replace_year(period.end, year + span)
    )


class BaselineSpec(_Frozen):
    """An inclusive window of baseline years, and which kind of normal it is."""

    first_year: int = Field(ge=1900, le=2200)
    last_year: int = Field(ge=1900, le=2200)
    kind: BaselineKind

    @property
    def n_years(self) -> int:
        return self.last_year - self.first_year + 1

    @property
    def years(self) -> tuple[int, ...]:
        return tuple(range(self.first_year, self.last_year + 1))

    @property
    def label(self) -> str:
        return f"{self.first_year}-{self.last_year}"

    @classmethod
    def reference(cls) -> BaselineSpec:
        first, last = DEFAULT_BASELINE_YEARS
        return cls(first_year=first, last_year=last, kind=BaselineKind.REFERENCE)

    @classmethod
    def trailing(cls, n_years: int, query_start: dt.date) -> BaselineSpec:
        """The ``n_years`` ending the year before ``query_start``: "the 10-year average"."""
        last = query_start.year - 1
        return cls(first_year=last - n_years + 1, last_year=last, kind=BaselineKind.TRAILING)


# --- the spec ------------------------------------------------------------------


class QuerySpec(_Frozen):
    """A validated, executable request. The engine accepts nothing else.

    Constructing one runs every rule in :func:`check_spec`; an instance that
    exists is an instance that passed. Use :func:`parse_spec` to get the
    problems as coded :class:`Problem` objects instead of a pydantic error.
    """

    # An instance handed back to parse_spec, or to any engine entry point, is
    # validated again. Without this, model_copy(update=...) would produce a
    # QuerySpec that never ran the rules below.
    model_config = ConfigDict(
        extra="forbid", frozen=True, str_strip_whitespace=True, revalidate_instances="always"
    )

    spec_version: Literal[1] = SPEC_VERSION
    variable: Variable
    region: Region
    period: Period
    operation: Operation
    baseline: BaselineSpec | None = None
    run: RunPolicy = RunPolicy.DEFAULT

    @model_validator(mode="after")
    def _semantics(self) -> Self:
        problems = check_spec(self)
        if problems:
            raise PydanticCustomError(
                "query_spec",
                "{summary}",
                {
                    "summary": "; ".join(str(p) for p in problems),
                    "problems": [
                        {"code": p.code, "message": p.message, "field": p.field} for p in problems
                    ],
                },
            )
        return self

    # --- what the engine needs from a spec -----------------------------------

    def product(self) -> Product:
        """The registry product this spec is answered from."""
        product = _product_for(self.variable, self.run)
        if product is None:  # unreachable for a validated spec
            raise LookupError(f"no {self.run.value} product serves {self.variable.value}")
        return product

    def product_variable(self) -> ProductVariable:
        """The variable inside the product's files, e.g. ``T2MMAX``."""
        return self.product().variable_for(self.variable.value)

    def baseline_periods(self) -> tuple[Period, ...]:
        """The query period moved into each baseline year, in year order."""
        if self.baseline is None:
            return ()
        return tuple(shift_period(self.period, year) for year in self.baseline.years)

    @property
    def baseline_overlaps_query(self) -> bool:
        """True when the period being judged is part of the normal judging it.

        Allowed for a reference or explicit baseline, and always reported,
        because it damps the anomaly by roughly one part in N.
        """
        return any(window.overlaps(self.period) for window in self.baseline_periods())

    def canonical_json(self) -> str:
        """A stable serialisation: sorted keys, no whitespace, ISO dates."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def fingerprint(self) -> str:
        """A short, stable identity for this exact request.

        Two specs with the same fingerprint ask for the same number. Golden
        answers, exported notebooks and stored answers are keyed on it.
        """
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()[:16]


# --- the rules -----------------------------------------------------------------


def _product_for(variable: Variable, run: RunPolicy) -> Product | None:
    from earth_agent.registry import RunType, get_registry

    registry = get_registry()
    if run is RunPolicy.DEFAULT:
        try:
            return registry.default_for(variable.value)
        except KeyError:
            return None
    for product in registry.alternatives_for(variable.value):
        if product.run is RunType.FINAL:
            return product
    return None


def check_spec(spec: QuerySpec) -> list[Problem]:
    """Every reason ``spec`` cannot be executed. Empty means it can.

    Rules that depend on the clock - a date in the future, a day not yet
    published - are deliberately absent. They change answer by answer, and a
    spec that is valid today must stay valid when re-checked tomorrow. The
    refusal engine (P3-04) and the verifier's coverage check (P2-07) own them.
    """
    problems: list[Problem] = []
    add = problems.append

    if spec.period.end < spec.period.start:
        add(
            Problem(
                "period_reversed",
                f"the period ends ({spec.period.end}) before it starts ({spec.period.start})",
                "period",
            )
        )
        # Every later rule reasons about the period; with the ends swapped they
        # would only add noise to a problem already named.
        return problems

    if spec.region.type is RegionType.POINT:
        add(
            Problem(
                "sub_grid_scale",
                "a single point is finer than any registered product resolves; "
                "these products describe grid cells, not places, so the honest "
                "unit is a district or a state",
                "region.type",
            )
        )
    if spec.region.type is RegionType.STATE and spec.region.state is not None:
        add(
            Problem(
                "state_on_state",
                "region.state narrows a district; a state region names its state in region.name",
                "region.state",
            )
        )

    product = _product_for(spec.variable, spec.run)
    if product is None:
        if spec.run is RunPolicy.FINAL:
            add(
                Problem(
                    "run_not_offered",
                    f"the registry offers no Final run for {spec.variable.value}; "
                    "the run choice applies only to products published in more than one run",
                    "run",
                )
            )
        else:
            add(
                Problem(
                    "variable_out_of_scope",
                    f"no registered product serves {spec.variable.value}",
                    "variable",
                )
            )
        return problems

    variable = product.variable_for(spec.variable.value)
    record = product.record

    if spec.period.start < record.start:
        add(
            Problem(
                "before_record_start",
                f"{product.short_name} begins on {record.start}; "
                f"nothing before it exists to compute from (asked for {spec.period.start})",
                "period.start",
            )
        )
    if record.end is not None and spec.period.end > record.end:
        code = "run_unavailable_for_period" if spec.run is RunPolicy.FINAL else "after_record_end"
        add(
            Problem(
                code,
                f"{product.short_name} ({product.run.value} run) ends on {record.end}; "
                f"the period runs to {spec.period.end}",
                "period.end",
            )
        )

    if spec.operation is Operation.TOTAL and variable.aggregation.value != "sum":
        add(
            Problem(
                "operation_invalid_for_variable",
                f"{spec.variable.value} does not add up over time "
                f"(its aggregation is {variable.aggregation.value}); "
                "ask for a mean, max, min or time series instead",
                "operation",
            )
        )

    if spec.operation is Operation.ANOMALY:
        problems.extend(_baseline_problems(spec, product))
    elif spec.baseline is not None:
        add(
            Problem(
                "baseline_forbidden",
                f"operation {spec.operation.value} must not carry a baseline",
                "baseline",
            )
        )

    return problems


def _baseline_problems(spec: QuerySpec, product: Product) -> list[Problem]:
    baseline = spec.baseline
    if baseline is None:
        return [Problem("baseline_required", "operation 'anomaly' requires a baseline", "baseline")]

    problems: list[Problem] = []
    add = problems.append

    if baseline.last_year < baseline.first_year:
        return [
            Problem("baseline_reversed", f"baseline {baseline.label} runs backwards", "baseline")
        ]

    within_a_year = _shorter_than_a_year(spec.period)
    if not within_a_year:
        add(
            Problem(
                "anomaly_period_too_long",
                "an anomaly compares a period with the same period in each baseline year, "
                "so the period must end before the same date one year after it starts "
                f"(asked for {spec.period.label}, {spec.period.n_days} days); a longer one "
                "would overlap itself when moved to the next baseline year",
                "period",
            )
        )

    if baseline.n_years < MIN_BASELINE_YEARS:
        add(
            Problem(
                "baseline_too_short",
                f"baseline {baseline.label} is {baseline.n_years} year(s); a normal needs at "
                f"least {MIN_BASELINE_YEARS}, and fewer is a comparison between seasons",
                "baseline",
            )
        )

    if baseline.kind is BaselineKind.REFERENCE and (
        (baseline.first_year, baseline.last_year) != DEFAULT_BASELINE_YEARS
    ):
        first, last = DEFAULT_BASELINE_YEARS
        add(
            Problem(
                "baseline_not_reference",
                f"the reference normal is {first}-{last}; {baseline.label} is a different "
                "window and must be declared 'explicit' or 'trailing'",
                "baseline.kind",
            )
        )

    if baseline.kind is BaselineKind.TRAILING and baseline.last_year != spec.period.start.year - 1:
        add(
            Problem(
                "baseline_not_trailing",
                f"a trailing baseline ends the year before the query starts "
                f"({spec.period.start.year - 1}); {baseline.label} does not",
                "baseline",
            )
        )

    # The baseline windows themselves must lie inside the record. Checked on
    # the shifted periods, not the bare years, so that a season crossing a year
    # boundary is judged on the dates it actually reads.
    if within_a_year:
        record = product.record
        windows = spec.baseline_periods()
        if windows and windows[0].start < record.start:
            add(
                Problem(
                    "baseline_outside_record",
                    f"baseline {baseline.label} needs data from {windows[0].start}, before "
                    f"{product.short_name} begins on {record.start}",
                    "baseline",
                )
            )
        if windows and record.end is not None and windows[-1].end > record.end:
            # For the opt-in Final run this is the same refusal as a query
            # period past its end, and the refusal engine offers the same
            # alternative (the default run), so it carries the same code.
            add(
                Problem(
                    "run_unavailable_for_period"
                    if spec.run is RunPolicy.FINAL
                    else "baseline_outside_record",
                    f"baseline {baseline.label} needs data to {windows[-1].end}, after "
                    f"{product.short_name} ({product.run.value} run) ends on {record.end}",
                    "baseline",
                )
            )

        # Guards on the shifting itself. Neither can fire for a period shorter
        # than a year; they exist so that a future change to shift_period that
        # breaks either property is refused rather than silently double-counted.
        for earlier, later in itertools.pairwise(windows):
            if earlier.overlaps(later):
                add(
                    Problem(
                        "baseline_windows_overlap",
                        f"baseline windows {earlier.label} and {later.label} share days",
                        "baseline",
                    )
                )
                break
        if (
            baseline.kind is BaselineKind.TRAILING
            and baseline.last_year == spec.period.start.year - 1
            and spec.baseline_overlaps_query
        ):
            add(
                Problem(
                    "baseline_overlaps_query",
                    f"trailing baseline {baseline.label} overlaps the query period",
                    "baseline",
                )
            )

    return problems


def _shorter_than_a_year(period: Period) -> bool:
    """Does ``period`` end before its own start date one year later?

    The calendar test, not a day count. A 366-day period with no 29 February
    in it (2023-01-01 to 2024-01-01) is a day longer than a year and touches
    its own shift; a 366-day period containing one is exactly a year and does
    not. Counting days cannot tell those apart.
    """
    return period.end < _replace_year(period.start, period.start.year + 1)


# --- parsing --------------------------------------------------------------------


def _problems_from(error: ValidationError) -> list[Problem]:
    problems: list[Problem] = []
    for detail in error.errors():
        if detail["type"] == "query_spec":
            for item in detail["ctx"]["problems"]:
                problems.append(Problem(item["code"], item["message"], item["field"]))
        else:
            location = ".".join(str(part) for part in detail["loc"])
            problems.append(Problem("schema", f"{location}: {detail['msg']}", location))
    return problems


def parse_spec(data: Any) -> QuerySpec:
    """Validate ``data`` (a dict, or a JSON string) into a :class:`QuerySpec`.

    Raises :class:`SpecError` carrying every problem with its code. Shape
    errors - a missing field, an unknown variable - all carry the code
    ``schema``; meaning errors carry their own.
    """
    try:
        if isinstance(data, str | bytes):
            return QuerySpec.model_validate_json(data)
        return QuerySpec.model_validate(data)
    except ValidationError as error:
        raise SpecError(_problems_from(error)) from None


SCHEMA_PATH = Path(__file__).resolve().parent / "query_spec.schema.json"


def json_schema_text() -> str:
    """The JSON Schema as committed: sorted keys, two-space indent, final newline.

    Regenerate the committed copy with::

        python -c "from earth_agent.engine.spec import *; SCHEMA_PATH.write_text(json_schema_text(), encoding='utf-8', newline='\\n')"
    """
    return json.dumps(QUERY_SPEC_JSON_SCHEMA, indent=2, sort_keys=True) + "\n"


#: The spec's JSON Schema, for anything outside Python that has to produce one.
#: A copy is committed at ``engine/query_spec.schema.json`` and a test keeps the
#: two identical. It describes shape only - the semantic rules above are not
#: expressible in JSON Schema, which is why :func:`parse_spec` exists.
QUERY_SPEC_JSON_SCHEMA: dict = QuerySpec.model_json_schema()
