"""The explorer: one question asked of every district, and many asked of one (ADR 0043).

Two pages of the web app are built here:

* **The map** - "how did each district's rainfall (or temperature) over this
  month, monsoon or year compare with its normal?", answered for every district
  the boundary file draws.
* **The district profile** - one district's recent months against normal, its
  year-by-year record, and the normal for each month of the year.

**Nothing here computes a number.** Every figure on both pages comes out of an
:class:`~earth_agent.agent.compose.Answer` from :func:`~earth_agent.agent.compose.compose`,
reached through :func:`~earth_agent.agent.refuse.decide_spec`: the same refusal
checks, the same engine, the same verifier and the same number guard as a typed
question (ADR 0010; ADR 0031's "one door"). Figures are read back out of each
answer's ``facts``, the record of what was computed, never worked out again here.
Picking the wettest of fourteen answered years is choosing among figures
already shown, not making a new one.

A district the product would refuse in a question is shown as refused, with the
same reason. It is never a blank that a reader could take for "no rain".

There is no language model anywhere on this path: there is no question to read
and no report to write.
"""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from earth_agent.agent.compose import Answer, compose
from earth_agent.agent.refuse import Decision, decide, decide_spec
from earth_agent.data.boundaries import District, get_district_index
from earth_agent.engine.analysis import open_source
from earth_agent.engine.source import PreloadedSource, Source
from earth_agent.engine.spec import (
    BaselineSpec,
    Operation,
    Period,
    RegionType,
    Variable,
    parse_spec,
    shift_period,
)

__all__ = [
    "PERIOD_KINDS",
    "PROFILE_VARIABLES",
    "VARIABLES",
    "ExploreError",
    "MapCell",
    "MapLayer",
    "district_profile",
    "map_layer",
    "options",
    "parse_variable",
    "period_for",
    "store_latest_day",
]

#: What the explorer can be asked about, and the name a reader sees.
VARIABLES: dict[Variable, str] = {
    Variable.PRECIPITATION: "Rainfall",
    Variable.TEMPERATURE_MEAN: "Average temperature",
    Variable.TEMPERATURE_MAX: "Daytime high",
    Variable.TEMPERATURE_MIN: "Night-time low",
}

#: The periods the map offers: a calendar month, or the monsoon (June to
#: September, as the India Meteorological Department counts it). Not a whole
#: year: against twenty years of normal that is 785 x 21 x 365 days of work,
#: about nine minutes, which no reader waits for. District pages show years.
PERIOD_KINDS = ("month", "monsoon")

#: What a district page shows.
PROFILE_VARIABLES = (Variable.PRECIPITATION, Variable.TEMPERATURE_MEAN)

#: Years of normal when the store does not reach back to the 2001-2020 reference.
TRAILING_YEARS = 10

#: Most store rows held in memory at once while building a map. A year's map
#: against twenty years of normal is about six million rows for all 785
#: districts, and a serverless function has 2 GB; a month's is about 270,000,
#: which is read in one go.
MAX_ROWS_IN_MEMORY = 600_000

#: Months shown on a district profile.
RECENT_MONTHS = 12


class ExploreError(ValueError):
    """The request itself is malformed. A refusal is not this: refusals are answers."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def parse_variable(value: str) -> Variable:
    try:
        variable = Variable(value)
    except ValueError:
        raise ExploreError(
            "bad_variable", f"the variable must be one of {', '.join(v.value for v in VARIABLES)}"
        ) from None
    return variable


# --- periods ---------------------------------------------------------------------------


def _month_end(year: int, month: int) -> dt.date:
    if month == 12:
        return dt.date(year, 12, 31)
    return dt.date(year, month + 1, 1) - dt.timedelta(days=1)


def _month(year: int, month: int) -> Period:
    return Period(start=dt.date(year, month, 1), end=_month_end(year, month))


def period_for(kind: str, year: int, month: int | None = None) -> Period:
    """The period a map request names."""
    if not 1900 <= year <= 2200:
        raise ExploreError("bad_year", "the year must be a four-digit year")
    if kind == "month":
        if month is None or not 1 <= month <= 12:
            raise ExploreError("bad_month", "a month map needs a month from 1 to 12")
        return _month(year, month)
    if kind == "monsoon":
        return Period(start=dt.date(year, 6, 1), end=dt.date(year, 9, 30))
    raise ExploreError("bad_period_kind", f"the period must be one of {', '.join(PERIOD_KINDS)}")


def _period_label(kind: str, period: Period) -> str:
    if kind == "month":
        return period.start.strftime("%B %Y")
    return f"{period.start.year} monsoon (June to September)"


# --- one district's answer ---------------------------------------------------------------


def _region(district: District) -> dict[str, str]:
    return {"name": district.name, "type": RegionType.DISTRICT.value, "state": district.state}


def _anomaly_spec(
    variable: Variable, district: District, period: Period, baseline: BaselineSpec
) -> dict[str, Any]:
    return {
        "variable": variable.value,
        "region": _region(district),
        "period": {"start": period.start.isoformat(), "end": period.end.isoformat()},
        "operation": Operation.ANOMALY.value,
        "baseline": baseline.model_dump(mode="json"),
    }


def _aggregate_spec(variable: Variable, district: District, period: Period) -> dict[str, Any]:
    operation = Operation.TOTAL if variable is Variable.PRECIPITATION else Operation.MEAN
    return {
        "variable": variable.value,
        "region": _region(district),
        "period": {"start": period.start.isoformat(), "end": period.end.isoformat()},
        "operation": operation.value,
    }


@dataclass(frozen=True, slots=True)
class _Outcome:
    """What the refusal engine decided and, when it allowed it, the composed answer."""

    decision: Decision
    answer: Answer | None

    @property
    def ok(self) -> bool:
        return self.answer is not None and self.answer.ok

    @property
    def status(self) -> str:
        if not self.decision.allowed:
            return "refused"
        return "ok" if self.ok else "no_number"

    @property
    def code(self) -> str:
        if self.answer is not None and not self.answer.ok:
            return self.answer.reason_code
        return self.decision.reason_code

    @property
    def reason(self) -> str:
        if self.answer is not None and not self.answer.ok:
            return self.answer.message
        return self.decision.message

    @property
    def facts(self) -> dict[str, Any]:
        return self.answer.facts if self.ok and self.answer is not None else {}


def _ask(
    spec: dict[str, Any], district: District, today: dt.date, source: Source | None
) -> _Outcome:
    decision = decide_spec(spec, today)
    if not decision.allowed:
        return _Outcome(decision, None)
    answer = compose(decision, source=source)
    # The resolver found the district by name and state. A name resolving to a
    # different district than the one asked about would put one district's
    # figure on another's shape, so it is checked rather than trusted.
    if answer.ok and answer.map_data.get("district_ids") != [district.district_id]:
        raise ExploreError(
            "resolved_elsewhere",
            f"{district.name} ({district.state}) resolved to "
            f"{answer.map_data.get('district_ids')}, not {district.district_id!r}",
        )
    return _Outcome(decision, answer)


def _departure(variable: Variable, facts: dict[str, Any]) -> float | None:
    """The signed departure from normal, as the answer itself states it.

    Rainfall: the answer's signed percent (withheld near a zero normal, e.g. a
    dry month in the desert - then there is no colour, not a zero). Temperature:
    the difference between the two figures as displayed, signed, the rule the
    answer's own sentence follows.
    """
    if variable is Variable.PRECIPITATION:
        return facts.get("anomaly.percent")
    absolute = facts.get("anomaly.absolute_abs")
    value, normal = facts.get("anomaly.value"), facts.get("anomaly.normal")
    if absolute is None or value is None or normal is None:
        return None
    return absolute if value >= normal else -absolute


def _baseline_for(period: Period, store_first_year: int | None) -> BaselineSpec:
    """The 2001-2020 reference normal when the store reaches back to it, else the ten years before."""
    reference = BaselineSpec.reference()
    if store_first_year is not None and store_first_year <= reference.first_year:
        return reference
    return BaselineSpec.trailing(TRAILING_YEARS, period.start)


def _probe_spec(variable: Variable) -> Any:
    """Any valid spec for ``variable``, to ask the registry which store answers it."""
    operation = "total" if variable is Variable.PRECIPITATION else "mean"
    return parse_spec(
        {
            "variable": variable.value,
            "region": {"name": "Pune", "type": "district"},
            "period": {"start": "2020-01-01", "end": "2020-01-31"},
            "operation": operation,
        }
    )


def _store(variable: Variable) -> Source:
    return open_source(_probe_spec(variable))


def _first_year(source: Source) -> int | None:
    first = getattr(source, "first_year", None)
    return first() if callable(first) else None


# --- what can be asked --------------------------------------------------------------------


def store_latest_day(variable: Variable) -> dt.date | None:
    """The newest day the store holds for ``variable``."""
    return _store(variable).latest_day()


def options(today: dt.date | None = None) -> dict[str, Any]:
    """The variables and years the map can show, as the store stands today.

    The first year is the first one whose normal the store can build; the last
    month and monsoon are the newest ones the store holds in full. These are
    dates, not figures - and the refusal engine still decides every request.
    """
    today = today or dt.date.today()
    variables = []
    for variable, label in VARIABLES.items():
        store = _store(variable)
        latest = store.latest_day()
        first = _first_year(store)
        if latest is None or first is None:
            continue
        reference = BaselineSpec.reference()
        first_mappable = first if first <= reference.first_year else first + TRAILING_YEARS
        last_month = _month(latest.year, latest.month)
        if last_month.end > latest:
            year, month = (
                (latest.year, latest.month - 1) if latest.month > 1 else (latest.year - 1, 12)
            )
            last_month = _month(year, month)
        last_monsoon = latest.year if latest >= dt.date(latest.year, 9, 30) else latest.year - 1
        variables.append(
            {
                "value": variable.value,
                "label": label,
                "first_year": first_mappable,
                "latest_day": latest.isoformat(),
                "last_month": {"year": last_month.start.year, "month": last_month.start.month},
                "last_monsoon": last_monsoon,
                "normal": (
                    f"{reference.label} reference normal"
                    if first <= reference.first_year
                    else f"the {TRAILING_YEARS} years before"
                ),
            }
        )
    return {"variables": variables, "kinds": list(PERIOD_KINDS), "today": today.isoformat()}


# --- the map -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MapCell:
    """One district on the map: its answer's figures, or why there are none."""

    district_id: str
    name: str
    state: str
    #: "ok", "refused" (the question would be refused) or "no_number" (allowed,
    #: but the verifier or the store withheld the figure).
    status: str
    code: str = ""
    reason: str = ""
    value: float | None = None
    normal: float | None = None
    departure: float | None = None
    percentile: float | None = None
    confidence: str = ""
    prose: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "district_id": self.district_id,
            "name": self.name,
            "state": self.state,
            "status": self.status,
            "code": self.code,
            "reason": self.reason,
            "value": self.value,
            "normal": self.normal,
            "departure": self.departure,
            "percentile": self.percentile,
            "confidence": self.confidence,
            "prose": self.prose,
        }


def _cell(district: District, outcome: _Outcome, variable: Variable) -> MapCell:
    base = {"district_id": district.district_id, "name": district.name, "state": district.state}
    if outcome.status != "ok":
        return MapCell(**base, status=outcome.status, code=outcome.code, reason=outcome.reason)
    facts = outcome.facts
    assert outcome.answer is not None
    return MapCell(
        **base,
        status="ok",
        value=facts.get("anomaly.value"),
        normal=facts.get("anomaly.normal"),
        departure=_departure(variable, facts),
        percentile=facts.get("anomaly.percentile"),
        confidence=outcome.answer.confidence,
        prose=outcome.answer.prose,
    )


@dataclass(frozen=True, slots=True)
class MapLayer:
    variable: Variable
    kind: str
    period: Period
    period_label: str
    units: str
    #: "percent" for rainfall (percent above or below normal), else the units.
    departure_units: str
    baseline: BaselineSpec
    cells: tuple[MapCell, ...]
    provenance: dict[str, Any]
    computed_on: dt.date
    seconds: float

    @property
    def counts(self) -> dict[str, int]:
        return {
            status: sum(c.status == status for c in self.cells)
            for status in ("ok", "refused", "no_number")
        }

    def to_json(self) -> dict[str, Any]:
        return {
            "variable": self.variable.value,
            "variable_label": VARIABLES[self.variable],
            "kind": self.kind,
            "period": {
                "start": self.period.start.isoformat(),
                "end": self.period.end.isoformat(),
                "label": self.period_label,
            },
            "units": self.units,
            "departure_units": self.departure_units,
            "baseline": {
                "label": self.baseline.label,
                "kind": self.baseline.kind.value,
                "first_year": self.baseline.first_year,
                "last_year": self.baseline.last_year,
            },
            "counts": self.counts,
            "districts": [c.to_json() for c in self.cells],
            "provenance": self.provenance,
            "computed_on": self.computed_on.isoformat(),
            "seconds": round(self.seconds, 2),
        }


def _provenance(answer: Answer | None) -> dict[str, Any]:
    card = answer.provenance if answer is not None else None
    if card is None:
        return {}
    return {
        "short_name": card.short_name,
        "title": card.title,
        "collection_version": card.collection_version,
        "doi": card.doi,
        "run": card.run,
        "citable": card.citable,
        "data_cutoff": card.data_cutoff.isoformat() if card.data_cutoff else None,
        "boundary_vintage": card.boundary_vintage,
        "method": card.method,
    }


def map_layer(
    variable: Variable | str,
    kind: str,
    year: int,
    month: int | None = None,
    *,
    today: dt.date | None = None,
    source: Source | None = None,
    districts: Sequence[District] | None = None,
    chunk: int | None = None,
) -> MapLayer:
    """Every district's answer to "how did this period compare with its normal?"."""
    started = time.perf_counter()
    variable = parse_variable(variable) if isinstance(variable, str) else variable
    if variable not in VARIABLES:
        raise ExploreError("bad_variable", f"{variable.value} cannot be mapped")
    today = today or dt.date.today()
    period = period_for(kind, year, month)
    store = source or _store(variable)
    baseline = _baseline_for(period, _first_year(store))
    everyone = list(districts if districts is not None else get_district_index())
    windows = [(period.start, period.end)] + [
        (w.start, w.end) for w in (shift_period(period, y) for y in baseline.years)
    ]

    days = sum((end - start).days + 1 for start, end in windows)
    chunk = chunk or max(20, MAX_ROWS_IN_MEMORY // days)

    cells: list[MapCell] = []
    first_answer: Answer | None = None
    units = ""
    # A period refused for its dates (not over, not published, before the
    # record) is refused for every district alike: that is said once, as the
    # map's answer, rather than 785 times.
    for start in range(0, len(everyone), chunk):
        group = everyone[start : start + chunk]
        answerable = [d for d in group if d.status.answerable]
        preloaded: Source = (
            PreloadedSource(store, [d.district_id for d in answerable], windows)
            if answerable
            else store
        )
        for district in group:
            outcome = _ask(
                _anomaly_spec(variable, district, period, baseline), district, today, preloaded
            )
            if (
                outcome.status == "refused"
                and district.status.answerable
                and outcome.code
                in (
                    "future_date",
                    "latency_unavailable",
                    "period_not_complete",
                    "before_record_start",
                )
            ):
                raise ExploreError(outcome.code, outcome.reason)
            if outcome.ok and first_answer is None:
                first_answer = outcome.answer
                units = outcome.answer.chart_meta.get("units", "") if outcome.answer else ""
            cells.append(_cell(district, outcome, variable))

    return MapLayer(
        variable=variable,
        kind=kind,
        period=period,
        period_label=_period_label(kind, period),
        units=units,
        departure_units="percent" if variable is Variable.PRECIPITATION else units,
        baseline=baseline,
        cells=tuple(sorted(cells, key=lambda c: (c.state, c.name))),
        provenance=_provenance(first_answer),
        computed_on=today,
        seconds=time.perf_counter() - started,
    )


# --- one district's profile ------------------------------------------------------------------


def _recent_months(today: dt.date, n: int) -> list[Period]:
    """The ``n + 3`` most recent calendar months before this one, newest first.

    Three spare, because the newest one or two are usually not published yet
    (MERRA-2 runs weeks behind); the refusal engine decides which, not this.
    """
    months: list[Period] = []
    year, month = today.year, today.month
    for _ in range(n + 3):
        month -= 1
        if month == 0:
            year, month = year - 1, 12
        months.append(_month(year, month))
    return months


def _section(
    variable: Variable, district: District, today: dt.date, store: Source
) -> dict[str, Any]:
    """Recent months against normal, and every complete year, for one variable."""
    first_year = _first_year(store)
    latest = store.latest_day() or today
    start_year = first_year or latest.year
    # One read for everything this district's section needs.
    preloaded = PreloadedSource(
        store, [district.district_id], [(dt.date(start_year, 1, 1), latest)]
    )

    months: list[dict[str, Any]] = []
    units = ""
    baseline_label = ""
    provenance: dict[str, Any] = {}
    for period in _recent_months(today, RECENT_MONTHS):
        if len(months) == RECENT_MONTHS:
            break
        baseline = _baseline_for(period, first_year)
        if baseline.first_year < start_year:
            break
        outcome = _ask(
            _anomaly_spec(variable, district, period, baseline), district, today, preloaded
        )
        if outcome.status == "refused" and outcome.code in (
            "latency_unavailable",
            "period_not_complete",
            "future_date",
        ):
            continue  # not published yet: the months before it are the recent ones
        facts = outcome.facts
        if outcome.ok and outcome.answer is not None:
            units = units or outcome.answer.chart_meta.get("units", "")
            baseline_label = baseline_label or baseline.label
            provenance = provenance or _provenance(outcome.answer)
        months.append(
            {
                "label": period.start.strftime("%b %Y"),
                "month": period.start.month,
                "start": period.start.isoformat(),
                "end": period.end.isoformat(),
                "status": outcome.status,
                "code": outcome.code,
                "reason": outcome.reason,
                "value": facts.get("anomaly.value"),
                "normal": facts.get("anomaly.normal"),
                "departure": _departure(variable, facts),
                "percentile": facts.get("anomaly.percentile"),
                "baseline_label": baseline.label,
                "prose": outcome.answer.prose if outcome.ok and outcome.answer else "",
            }
        )
    months.reverse()

    years: list[dict[str, Any]] = []
    for year in range(start_year, latest.year + 1):
        period = Period(start=dt.date(year, 1, 1), end=dt.date(year, 12, 31))
        if period.end > latest:
            break
        outcome = _ask(_aggregate_spec(variable, district, period), district, today, preloaded)
        if outcome.ok and outcome.answer is not None:
            units = units or outcome.answer.chart_meta.get("units", "")
            provenance = provenance or _provenance(outcome.answer)
        years.append(
            {
                "year": year,
                "status": outcome.status,
                "code": outcome.code,
                "reason": outcome.reason,
                "value": outcome.facts.get("value"),
            }
        )

    answered = [y for y in years if y["status"] == "ok" and y["value"] is not None]
    highest = max(answered, key=lambda y: y["value"], default=None)
    lowest = min(answered, key=lambda y: y["value"], default=None)
    return {
        "variable": variable.value,
        "variable_label": VARIABLES[variable],
        "units": units,
        "departure_units": "percent" if variable is Variable.PRECIPITATION else units,
        "baseline_label": baseline_label,
        "months": months,
        "years": years,
        "highest_year": highest["year"] if highest else None,
        "lowest_year": lowest["year"] if lowest else None,
        "provenance": provenance,
    }


def _questions(district: District, sections: list[dict[str, Any]], today: dt.date) -> list[str]:
    """Questions about this place that the product answers as written - each one checked."""
    place = district.name
    candidates: list[str] = []
    for section in sections:
        answered = [y["year"] for y in section["years"] if y["status"] == "ok"]
        if not answered:
            continue
        last = answered[-1]
        if section["variable"] == Variable.PRECIPITATION.value:
            candidates += [
                f"How much rain fell in {place} during the {last} monsoon?",
                f"Was the {last} monsoon in {place} wetter or drier than normal?",
                f"Which was the wettest day in {place} in {last}?",
            ]
        else:
            candidates += [
                f"What was the average temperature in {place} in May {last}?",
                f"What was the hottest day in {place} in {last}?",
            ]
    usable = []
    for question in candidates:
        decision = decide(question, today)
        if decision.allowed and decision.spec is not None:
            usable.append(question)
    return usable


def _vintage(vintage: dict[str, Any]) -> dict[str, Any]:
    """The boundary file's vintage, JSON-safe: its dates as ISO text.

    The page is cached as JSON (ADR 0043). A ``date`` here passed every unit
    test and failed on the first live build, when the cache wrote it out.
    """
    return {k: v.isoformat() if isinstance(v, dt.date) else v for k, v in vintage.items()}


def district_profile(
    district_id: str,
    *,
    today: dt.date | None = None,
    sources: dict[Variable, Source] | None = None,
    with_questions: bool = True,
) -> dict[str, Any]:
    """Everything the district page shows, every figure an answer's."""
    today = today or dt.date.today()
    index = get_district_index()
    try:
        district = index.get(district_id)
    except KeyError:
        raise ExploreError("district_not_found", f"there is no district {district_id!r}") from None

    head = {
        "district_id": district.district_id,
        "name": district.name,
        "state": district.state,
        "answerable": district.status.answerable,
        "status": district.status.value,
        "status_reason": district.status_reason,
        "caveats": list(district.caveats),
        "lgd_code": district.dist_lgd,
        "same_name_elsewhere": sorted(
            d.state for d in index.lookup(district.name) if d.district_id != district.district_id
        ),
    }
    if not district.status.answerable:
        # The same refusal a question about it gets, word for word.
        decision = decide_spec(
            _aggregate_spec(Variable.PRECIPITATION, district, _month(2023, 1)), today
        )
        return {
            "district": head,
            "refusal": {"code": decision.reason_code, "message": decision.message},
            "sections": [],
            "questions": [],
            "boundary_vintage": _vintage(index.vintage),
        }

    sections = []
    for variable in PROFILE_VARIABLES:
        store = (sources or {}).get(variable) or _store(variable)
        sections.append(_section(variable, district, today, store))
    return {
        "district": head,
        "refusal": None,
        "sections": sections,
        "questions": _questions(district, sections, today) if with_questions else [],
        "boundary_vintage": _vintage(index.vintage),
    }
