"""Refusal engine v1: the last gate before a question reaches the engine (task P3-04).

Three layers already decide most of what this module names, and it must not
redo any of them:

* :func:`~earth_agent.agent.parser.parse_question` rejects an out-of-scope
  variable or an unsupported run request outright, and converts a parsed
  question through :class:`~earth_agent.agent.schema.Query`, which runs every
  clock-*independent* rule in :func:`~earth_agent.engine.spec.check_spec`
  (sub-grid points, pre-record dates, bad baselines, ...) and reports their
  codes.
* :func:`~earth_agent.engine.regions.resolve_region` decides whether a name
  means one real place, several (ambiguous), or none, and never guesses.
* :func:`~earth_agent.engine.spec.check_spec` (via ``Query.to_spec()``)
  explicitly declines to own anything that depends on "now" - a spec valid
  today must stay valid when re-checked tomorrow (its own docstring says so),
  naming "the refusal engine (P3-04)" as the owner instead.

So the genuinely new work here is narrow: run the clock-dependent checks
(future date, data not yet published) that ``check_spec`` by design does not
own, turn every one of those three layers' raw codes into one coherent
:class:`Decision` - a reason, a human sentence, and a *specific* suggested
alternative, never a generic "try something else" - and decide what happens
to an ambiguous name.

**Clarify is not refuse.** ADR 0010 reserves disambiguating a name that means
more than one real place for the human-in-the-loop interrupt that P3-09's
LangGraph graph adds: "Guessing would produce a confidently wrong number
carrying perfect-looking provenance... The graph must interrupt, ask which
state, and resume." Folding that into a refusal here would either invent a
fourth outcome P3-09 then has to unlearn, or force a guess the whole product
exists to refuse. :class:`Decision` therefore carries a third
:class:`Outcome`, ``CLARIFY``, passing the resolver's own
:class:`~earth_agent.engine.regions.Clarification` through unchanged - not a
paraphrase of it - so P3-09 has exactly what it needs to ask and resume.

**"Terrain flag" is a caveat on the ALLOW path, not a refusal.** The plan
names it alongside four refusal categories, but nothing in the registry
registers a terrain limitation on the rainfall or temperature *products*
themselves - IMERG's and MERRA-2's limitations are about calibration,
version tokens and grid coarseness, not terrain specifically. What *does*
exist is per-district boundary caveats
(:attr:`~earth_agent.engine.regions.ResolvedRegion.caveats`, e.g.
``boundary.leh_unadministered_extent`` for high-altitude Ladakh districts)
and gold item G13's own note that Shimla - genuinely mountainous - "should
carry a reliability caveat" even though it is answerable. Refusing a
mountain district outright would be the quiet-approximation failure this
product exists to avoid, just inverted: mountain rain is real rain, not a
reason to decline. So a resolved region's caveats are carried forward on
:class:`Decision` as ``caveat_codes`` for the composer (P3-05) to surface,
and "terrain flag" is read as "flag it, don't block it."
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
from dataclasses import dataclass, field
from enum import StrEnum

from earth_agent.agent.parser import (
    CODE_COMPARISON_NOT_UNDERSTOOD,
    CODE_DATE_NOT_FOUND,
    CODE_QUERY_INVALID,
    CODE_REGION_NOT_FOUND,
    CODE_RUN_POLICY_UNSUPPORTED,
    CODE_VARIABLE_NOT_FOUND,
    CODE_VARIABLE_OUT_OF_SCOPE,
    near_miss_variable_word,
    parse_question,
)
from earth_agent.agent.parser import _detect_variable as _parser_detect_variable
from earth_agent.data.boundaries import DistrictStatus, get_district_index
from earth_agent.engine.regions import Clarification, Status, resolve_region
from earth_agent.engine.spec import (
    BaselineKind,
    Operation,
    Period,
    QuerySpec,
    Region,
    RegionType,
    SpecError,
    Variable,
    parse_spec,
)
from earth_agent.registry import RunType, get_registry

__all__ = [
    "CODE_FUTURE_DATE",
    "CODE_LATENCY_UNAVAILABLE",
    "CODE_PERIOD_NOT_COMPLETE",
    "Decision",
    "Outcome",
    "decide",
    "decide_spec",
    "resume_clarified",
]

CODE_FUTURE_DATE = "future_date"
#: A period that has not happened yet - distinct from
#: :data:`CODE_LATENCY_UNAVAILABLE`, a period that *has* happened but whose
#: data is not published yet. Conflating the two would tell a user whose
#: period is five days in the past, inside MERRA-2's processing latency, that
#: the product "does not forecast" - true of the other case, false of this one.
CODE_LATENCY_UNAVAILABLE = "latency_unavailable"
#: A period that has started but whose last days are not published yet - most
#: often "in 2026" asked during 2026. Answering the days so far under the
#: period's own name would be a silent substitution, so it is refused, with
#: the days-so-far question offered for the user to ask instead
#: (:attr:`Decision.suggested_question`).
CODE_PERIOD_NOT_COMPLETE = "period_not_complete"

_SUB_GRID_MESSAGE = (
    "a single coordinate or farm/village/field is far finer than this "
    "product's grid resolution; the honest unit is a district, so ask about "
    "the district (or state) it lies in instead"
)

_RUN_SUGGESTION = (
    "ask for the Late run instead, which covers this period; the Final "
    "(gauge-calibrated) run is research-grade and stops at {final_end}"
)

#: Spec-level problem codes (from ``check_spec``/``Query``) that a *parsed*
#: question can still carry, each needing its own alternative. A code not
#: listed here still refuses - with its own message passed through and a
#: generic alternative - rather than being silently allowed; see ``_SPEC_CODE_FALLBACK``.
_SPEC_CODE_ALTERNATIVES: dict[str, str] = {
    "operation_invalid_for_variable": "ask for a mean, maximum, minimum or time series instead of a total",
    "baseline_required": "name a normal to compare against, e.g. 'the 10-year average'",
    "baseline_too_short": "widen the comparison window to at least five years",
    "baseline_reversed": "give the baseline years in order, earliest first",
    "baseline_not_reference": "say how many years the average covers, or compare against 2001-2020",
    "baseline_not_trailing": "ask for 'the N-year average' ending the year before the period starts",
    "baseline_outside_record": "choose baseline years that fall within the product's record",
    "baseline_overlaps_query": "choose baseline years that end before the period being compared",
    "baseline_windows_overlap": "shorten the period so each baseline year's window does not overlap the next",
    "baseline_after_query": "choose baseline years that come before the period being compared",
    "anomaly_period_too_long": "ask about a period shorter than a year, so it can be compared year by year",
    "period_reversed": "check that the start date comes before the end date",
    "state_on_state": "name the state directly, without also naming a district inside it",
    "run_not_offered": "ask for the default run instead; only some products publish more than one",
}
_SPEC_CODE_FALLBACK = "rephrase the question; check the variable, region, dates and operation named"


class Outcome(StrEnum):
    """What a question's translation becomes."""

    ALLOW = "allow"
    REFUSE = "refuse"
    CLARIFY = "clarify"


@dataclass(frozen=True, slots=True)
class Decision:
    """What the refusal engine decided, and everything downstream needs to act on it.

    ``clarification`` is set only for CLARIFY. ``spec`` is set for ALLOW
    (the resolved request) and, as of P3-09, also for CLARIFY (the
    not-yet-resolved request the ambiguous name came from, needed to resume
    via :func:`resume_clarified`). Neither is set for REFUSE.
    """

    outcome: Outcome
    reason_code: str = ""
    message: str = ""
    suggested_alternative: str | None = None
    spec: QuerySpec | None = None
    clarification: Clarification | None = None
    #: Boundary/terrain caveat codes to surface on an ALLOW answer (see the
    #: module docstring's "terrain flag" note). Always empty off the ALLOW path.
    caveat_codes: tuple[str, ...] = field(default=())
    #: Set on ALLOW (and CLARIFY) when the question compares ``spec``'s period
    #: with another one; that other period, already checked the same way.
    compare_period: Period | None = None
    #: A question this product can answer that is the nearest honest version
    #: of the one refused, ready to be asked as written - offered, never
    #: substituted. Set only when it has been checked to parse back to the
    #: intended request.
    suggested_question: str | None = None

    @property
    def allowed(self) -> bool:
        return self.outcome is Outcome.ALLOW

    @property
    def refused(self) -> bool:
        return self.outcome is Outcome.REFUSE

    @property
    def needs_clarification(self) -> bool:
        return self.outcome is Outcome.CLARIFY


def _refuse(code: str, message: str, alternative: str) -> Decision:
    return Decision(
        Outcome.REFUSE, reason_code=code, message=message, suggested_alternative=alternative
    )


def _final_run_end(variable: Variable) -> dt.date | None:
    """When ``variable``'s gauge-calibrated Final run's record ends, read from the registry.

    Only precipitation (IMERG) publishes more than one run; a product with no
    Final alternative (every temperature variable, today) returns ``None``,
    which the caller reads as "this variable has no run distinction" rather
    than silently reusing precipitation's own end date. Not hardcoded: ADR
    0005 names 2025-09-30 today for precipitation, but a value this module
    would silently go stale on is worse than one call to the registry.
    """
    registry = get_registry()
    for product in registry.alternatives_for(variable.value):
        if product.run is RunType.FINAL:
            return product.record.end
    return None


def _on_parser_failure(code: str, message: str, question_lower: str) -> Decision:
    if code == CODE_VARIABLE_OUT_OF_SCOPE:
        return _refuse(
            code,
            message,
            "ask about precipitation (rainfall) or temperature for an Indian district or state instead",
        )
    if code == CODE_VARIABLE_NOT_FOUND:
        near = near_miss_variable_word(question_lower)
        if near is not None:
            written, meant = near
            return _refuse(
                code,
                message,
                f"did you mean '{meant}'? Ask again with '{meant}' in place of '{written}'",
            )
        return _refuse(
            code,
            message,
            "name rainfall or temperature, e.g. 'rainfall in Pune during the 2023 monsoon'",
        )
    if code == CODE_RUN_POLICY_UNSUPPORTED:
        # Which run (Final vs Late) the question names a distinction for
        # depends on the VARIABLE it asks about - the planner failed before
        # building a Query, so there is no parsed variable to read; it is
        # re-detected the same way the parser itself would. Found by
        # adversarial review: this branch used to assume precipitation
        # unconditionally, explaining IMERG's Final/Late split even for a
        # temperature question, which has no such split at all.
        variable_match = _parser_detect_variable(question_lower)
        variable = variable_match[0] if variable_match else None
        final_end = _final_run_end(variable) if variable is not None else None
        if final_end is not None:
            suggestion = _RUN_SUGGESTION.format(final_end=final_end.isoformat())
            message = (
                f"{message} The gauge-calibrated Final run is research-grade and its record "
                f"ends {final_end.isoformat()}; the Late run is what every date, including "
                "this one, is actually answered from."
            )
        else:
            suggestion = "ask the question without naming a specific run; only one is published for this variable"
            named = variable.value.replace("_", " ") if variable is not None else "this variable"
            message = (
                f"{message} {named.capitalize()} has no Final/Late distinction at all - that "
                "choice exists only for precipitation (IMERG)."
            )
        return _refuse("run_unavailable_for_period", message, suggestion)
    if code == CODE_REGION_NOT_FOUND:
        return _refuse(
            code,
            message,
            "name a specific Indian district or state, spelled as it appears officially",
        )
    if code == CODE_DATE_NOT_FOUND:
        return _refuse(
            code,
            message,
            "name a date, month, year or season (e.g. 'the 2023 monsoon') in the question",
        )
    if code == CODE_COMPARISON_NOT_UNDERSTOOD:
        return _refuse(
            code,
            message,
            "compare two periods ('rainfall in Pune in July 2024 compared to July 2023') or "
            "compare with normal ('...compared with the previous 10 years'); comparing two "
            "places is not supported yet",
        )
    # CODE_QUERY_INVALID and anything else: fall through to the generic path below.
    return _refuse(code, message, _SPEC_CODE_FALLBACK)


#: Pydantic wraps the ``[code] message`` text ``Query``/``QuerySpec`` raise
#: inside "N validation error(s) for Query\n  Value error, ... [type=...]".
#: This pulls the human sentence back out so a refusal reads as prose, not as
#: a stack trace with the right words buried in it.
_VALUE_ERROR_RE = re.compile(r"Value error, (.+?)\s*\[type=", re.DOTALL)
#: A ``Problem``'s own ``str()`` is ``"[code] message"`` (several joined by
#: "; " for more than one problem); only the first is shown, per
#: ``_on_spec_codes``'s own reasoning, so only its bracket prefix need be
#: stripped here.
_PROBLEM_PREFIX_RE = re.compile(r"^\[[a-z_]+\]\s*")


def _clean_spec_message(raw: str) -> str:
    match = _VALUE_ERROR_RE.search(raw)
    text = match.group(1).strip() if match else raw
    text = text.split("; ")[0]
    return _PROBLEM_PREFIX_RE.sub("", text)


#: ``check_spec``'s own ``before_record_start``/``after_record_end`` messages
#: always start "{product.short_name} begins/ends on {date}" - read back out
#: here so the alternative names the ACTUAL product and date a refusal was
#: about, instead of a hardcoded string. Found by adversarial review: the
#: alternative used to say "precipitation data begins 1998" unconditionally,
#: which was wrong for every temperature refusal (M2SDNXSLV begins 1980).
_RECORD_DATE_RE = re.compile(r"^(\S+) (?:begins|ends|\([a-z]+ run\) ends) on (\d{4}-\d{2}-\d{2})")


def _record_boundary_alternative(message: str, *, before: bool) -> str:
    match = _RECORD_DATE_RE.match(message)
    if not match:
        return "ask about a period within the product's published record"
    product, date = match.groups()
    return (
        f"ask about a period on or after {date}, when {product}'s record begins"
        if before
        else f"ask about a period on or before {date}, where {product}'s record ends"
    )


def _on_spec_codes(codes: tuple[str, ...], message: str) -> Decision:
    """A parsed question whose ``Query`` -> ``QuerySpec`` conversion itself failed.

    ``codes`` is every code :func:`~earth_agent.agent.parser.parse_question`
    recovered from the validation error, in the order ``check_spec`` raised
    them. The first is reported as the primary reason; a question with more
    than one problem is unusual enough that naming the first and letting a
    corrected question surface the next is the honest sequence, rather than
    composing several alternatives into one confusing sentence.
    """
    primary = codes[0] if codes else CODE_QUERY_INVALID
    if primary == "sub_grid_scale":
        return _refuse(
            primary,
            f"{message}. {_SUB_GRID_MESSAGE}.",
            "ask about the district or state it lies in",
        )
    if primary == "before_record_start":
        return _refuse(primary, message, _record_boundary_alternative(message, before=True))
    if primary in ("after_record_end", "run_unavailable_for_period"):
        return _refuse(primary, message, _record_boundary_alternative(message, before=False))
    alternative = _SPEC_CODE_ALTERNATIVES.get(primary, _SPEC_CODE_FALLBACK)
    return _refuse(primary, message, alternative)


def _expected_latest_published_day(product, now: dt.datetime) -> dt.date:
    """The newest day of ``product`` that should exist by ``now``.

    For a finite-record product (``record.end`` set), that end is
    authoritative, same as :meth:`~earth_agent.registry.Registry.expected_latest_day`.
    For an open-ended, day-rolling product, this does NOT reuse that method's
    bare ``now - nominal_hours`` formula: found by adversarial review, it
    collapses onto the SAME calendar day whenever ``nominal_hours`` is under
    24 (GPM_3IMERGDL's documented 14-hour latency), because subtracting a
    same-day offset from "now" can never cross into yesterday. A day's data
    cannot exist until that whole UTC day has elapsed - so the latency must
    be counted from the day's own end (the next midnight), not from "now"
    directly; without that correction, a rainfall question about today or
    yesterday was silently answered as if already published. Kept local to
    this module rather than changed in the registry's own method, which the
    freshness monitor (P1-09) also depends on and whose own tests pin its
    current formula.
    """
    if product.record.end is not None:
        return product.record.end
    nominal = product.latency.nominal_hours or product.latency.alert_after_hours
    return (now - dt.timedelta(hours=nominal) - dt.timedelta(days=1)).date()


_QUESTION_PREFIX: dict[tuple[Variable, Operation], str] = {
    (Variable.PRECIPITATION, Operation.TOTAL): "Total rainfall",
    (Variable.PRECIPITATION, Operation.MEAN): "Average rainfall",
    (Variable.PRECIPITATION, Operation.MAX): "Maximum rainfall",
    (Variable.PRECIPITATION, Operation.MIN): "Minimum rainfall",
    (Variable.PRECIPITATION, Operation.TIMESERIES): "Daily rainfall",
    (Variable.PRECIPITATION, Operation.ANOMALY): "Rainfall",
    (Variable.TEMPERATURE_MEAN, Operation.MEAN): "Average temperature",
    (Variable.TEMPERATURE_MEAN, Operation.TIMESERIES): "Daily temperature",
    (Variable.TEMPERATURE_MEAN, Operation.ANOMALY): "Temperature",
    (Variable.TEMPERATURE_MAX, Operation.MAX): "Maximum temperature",
    (Variable.TEMPERATURE_MIN, Operation.MIN): "Minimum temperature",
}


def _question_for_period(spec: QuerySpec, end: dt.date, today: dt.date) -> str | None:
    """A question asking ``spec`` up to ``end`` instead, or ``None``.

    Written from a fixed template and then parsed back: it is offered only if
    the parser reads it as exactly ``spec`` with the shorter period - so the
    one click a user makes asks what the message says it asks.
    """
    prefix = _QUESTION_PREFIX.get((spec.variable, spec.operation))
    if prefix is None:
        return None
    suffix = ""
    if spec.operation is Operation.ANOMALY:
        baseline = spec.baseline
        if baseline is None or baseline.kind is BaselineKind.EXPLICIT:
            return None
        suffix = (
            " compared with normal"
            if baseline.kind is BaselineKind.REFERENCE
            else f" compared with the previous {baseline.n_years} years"
        )
    question = (
        f"{prefix} in {spec.region.name} from {spec.period.start.isoformat()} to "
        f"{end.isoformat()}{suffix}"
    )
    parsed = parse_question(question, today=today)
    if not parsed.ok or parsed.compare_period is not None:
        return None
    try:
        got = parsed.query.to_spec()
        want = spec.model_copy(update={"period": Period(start=spec.period.start, end=end)})
    except SpecError:
        return None
    same = (
        got.variable is want.variable
        and got.operation is want.operation
        and got.region.name.lower() == want.region.name.lower()
        and got.region.type is want.region.type
        and got.period == want.period
        and got.baseline == want.baseline
    )
    return question if same else None


def _clock_checks(
    spec: QuerySpec, today: dt.date, *, offer_partial: bool = True
) -> Decision | None:
    """Future-dated and not-yet-published periods. Neither is in ``check_spec``
    by design (its docstring: a spec valid today must stay valid tomorrow)."""
    if spec.period.start > today:
        return _refuse(
            CODE_FUTURE_DATE,
            f"the period starts {spec.period.start.isoformat()}, which has not happened yet; "
            "these are observational and reanalysis products, not a forecast service, so nothing "
            "has been observed for a date that has not occurred",
            "ask about a period that has already happened",
        )

    product = spec.product()
    now = dt.datetime.combine(today, dt.time(23, 59, 59))
    expected_latest = _expected_latest_published_day(product, now)
    if spec.period.start <= expected_latest < spec.period.end:
        latency = product.latency
        hours = latency.nominal_hours or latency.alert_after_hours
        so_far = f"{spec.period.start.isoformat()} to {expected_latest.isoformat()}"
        decision = _refuse(
            CODE_PERIOD_NOT_COMPLETE,
            f"the period runs to {spec.period.end.isoformat()}, but {product.short_name} is "
            f"published about {hours:.0f} hours after each day, so the newest day expected to "
            f"exist today is {expected_latest.isoformat()}. A figure for {so_far} is not a "
            "figure for the whole period, so it is not shown under the whole period's name",
            f"ask about {so_far}, the part of the period that has data",
        )
        suggestion = _question_for_period(spec, expected_latest, today) if offer_partial else None
        return dataclasses.replace(decision, suggested_question=suggestion)
    if spec.period.end > expected_latest:
        latency = product.latency
        hours = latency.nominal_hours or latency.alert_after_hours
        return _refuse(
            CODE_LATENCY_UNAVAILABLE,
            f"{product.short_name} is not yet published for {spec.period.end.isoformat()}; "
            f"its documented production latency is about {hours:.0f} hours, so the newest day "
            f"expected to exist today is {expected_latest.isoformat()}. This is not a forecast "
            "refusal - the period has happened, the data for it has not been produced yet",
            f"ask about a period ending on or before {expected_latest.isoformat()}",
        )
    if spec.operation.value == "anomaly":
        for window in spec.baseline_periods():
            if window.end > expected_latest:
                return _refuse(
                    CODE_LATENCY_UNAVAILABLE,
                    f"the baseline window {window.label} needs data through "
                    f"{window.end.isoformat()}, which {product.short_name} has not published yet "
                    f"(newest expected day: {expected_latest.isoformat()})",
                    f"ask about a baseline that ends on or before {expected_latest.isoformat()}",
                )
    return None


def decide(question: str, today: dt.date | None = None) -> Decision:
    """Decide what happens to ``question``: allow it, refuse it, or ask for clarification.

    ``today`` anchors every clock-dependent check (future dates, the
    latency-tier check, and the relative terms :func:`~earth_agent.agent.parser.parse_question`
    itself resolves) and defaults to the real current date; tests pass a
    fixed value so results do not change with the calendar.
    """
    today = today or dt.date.today()

    parsed = parse_question(question, today=today)
    if not parsed.ok:
        code = parsed.codes[0] if parsed.codes else CODE_QUERY_INVALID
        message = parsed.errors[0] if parsed.errors else "the question could not be translated"
        if code == CODE_QUERY_INVALID or code not in (
            CODE_VARIABLE_OUT_OF_SCOPE,
            CODE_VARIABLE_NOT_FOUND,
            CODE_RUN_POLICY_UNSUPPORTED,
            CODE_REGION_NOT_FOUND,
            CODE_DATE_NOT_FOUND,
            CODE_COMPARISON_NOT_UNDERSTOOD,
        ):
            return _on_spec_codes(parsed.codes, _clean_spec_message(message))
        return _on_parser_failure(code, message, question.lower())

    query = parsed.query
    assert query is not None
    # Query's own validator already ran this once to check every clock-independent
    # rule EXCEPT ``sub_grid_scale`` - Query._check_semantics deliberately lets a
    # point region pass (``PLANNER_PASSTHROUGH``) so it can translate at all; the
    # raw QuerySpec conversion below does not get that exemption, so a point
    # region raises here, same as any other spec-level problem would.
    try:
        spec = query.to_spec()
    except SpecError as error:
        codes = error.codes
        if codes and codes[0] == "sub_grid_scale":
            return _refuse(
                "sub_grid_scale",
                f"{error.problems[0].message}. {_SUB_GRID_MESSAGE}.",
                "ask about the district or state it lies in",
            )
        return _on_spec_codes(codes, error.problems[0].message if error.problems else str(error))

    compare = parsed.compare_period
    clock_refusal = _clock_checks(spec, today, offer_partial=compare is None)
    if clock_refusal is not None:
        return clock_refusal

    compare_period: Period | None = None
    if compare is not None:
        # The other period is checked exactly as the first was: the record,
        # the clock. A comparison is only as answerable as its weaker side.
        compare_period = Period(start=compare[0], end=compare[1])
        try:
            # parse_spec, not model_copy: a copy is not re-validated, and the
            # record checks (before_record_start, ...) must run on this period
            # too - found when "2025 compared to 1990" was allowed.
            other = parse_spec({**spec.model_dump(), "period": compare_period})
        except SpecError as error:
            return _on_spec_codes(
                error.codes, error.problems[0].message if error.problems else str(error)
            )
        other_refusal = _clock_checks(other, today, offer_partial=False)
        if other_refusal is not None:
            return dataclasses.replace(
                other_refusal,
                message=f"the period compared with ({compare_period.label}): {other_refusal.message}",
            )

    return _decide_region(spec, compare_period)


def decide_spec(spec: QuerySpec | dict, today: dt.date | None = None) -> Decision:
    """Decide a request that code built rather than a person typed (ADR 0043).

    The explorer asks every district the same question. It has no sentence to
    parse, but it gets no shortcut either: the spec is validated, the clock
    checks run (no period that has not finished or not been published), and
    the region is resolved exactly as :func:`decide` resolves a typed one, so
    a district this product refuses in a question is refused here too.
    """
    today = today or dt.date.today()
    try:
        spec = parse_spec(spec)
    except SpecError as error:
        return _on_spec_codes(
            error.codes, error.problems[0].message if error.problems else str(error)
        )
    clock_refusal = _clock_checks(spec, today, offer_partial=False)
    if clock_refusal is not None:
        return clock_refusal
    return _decide_region(spec, None)


def _decide_region(spec: QuerySpec, compare_period: Period | None) -> Decision:
    """Resolve ``spec``'s region and turn the resolution into a decision."""
    resolution = resolve_region(spec.region)
    if resolution.status is Status.RESOLVED:
        region = resolution.region
        assert region is not None
        return Decision(
            Outcome.ALLOW, spec=spec, caveat_codes=region.caveats, compare_period=compare_period
        )

    if resolution.status is Status.AMBIGUOUS:
        assert resolution.clarification is not None
        return Decision(
            Outcome.CLARIFY,
            reason_code=resolution.code,
            message=resolution.message,
            clarification=resolution.clarification,
            # Also carried on CLARIFY, as of P3-09: a caller that interrupts
            # here (the whole reason CLARIFY exists, per ADR 0010) needs the
            # spec the ambiguous name came from in order to resume, via
            # :func:`resume_clarified`, once a human has picked a candidate.
            # Without it, resuming would have to re-parse the original
            # question from scratch - redoing work this function already
            # did, and risking a different spec if the clock or the parser's
            # rules changed between the interrupt and the resume.
            spec=spec,
            compare_period=compare_period,
        )

    if resolution.code == "sub_grid_scale":
        return _refuse(
            "sub_grid_scale",
            f"{resolution.message}. {_SUB_GRID_MESSAGE}.",
            "ask about the district or state it lies in",
        )

    message = resolution.message
    if resolution.status is Status.UNANSWERABLE:
        if resolution.code == "state_incomplete":
            # resolution.candidates here is the state's own ANSWERABLE
            # districts (regions.py's _resolve_state), a real alternative,
            # not the unanswerable thing itself.
            alternative = (
                f"ask about one of its answerable districts instead, e.g. {resolution.candidates[0].label}"
                if resolution.candidates
                else "ask about one of its individual districts instead"
            )
            return _refuse(resolution.code, message, alternative)

        # A district-level UNANSWERABLE. The resolver uses one code,
        # "boundary_changed", for every DistrictStatus that is not AVAILABLE -
        # abolished, boundary_cut, missing, key_defect, suspect - so the code
        # alone cannot tell "no polygon exists at all" (MISSING - a brand-new
        # district, genuinely unpublished) from "a polygon exists but is
        # stale or wrong-sized" (BOUNDARY_CUT, the far more common case).
        # Found by adversarial review: a fixed "boundary has not been
        # published" sentence was appended unconditionally and contradicted
        # BOUNDARY_CUT's own message, which says outright that a boundary IS
        # stored, just too small. The real status is looked up because
        # Resolution does not expose it, only the resolver's own uniform code.
        district_id = resolution.candidates[0].district_id if resolution.candidates else None
        status = get_district_index().get(district_id).status if district_id else None
        if status is DistrictStatus.MISSING:
            message = f"{message} This district's boundary has not been published, so no figure can be computed for it."
        # The candidate's own `.state` is tempting as "a real alternative",
        # but is not automatically one: a state with enough affected
        # districts of its own is `state_incomplete` too (confirmed while
        # testing this fix: Jaipur's Rajasthan is exactly this case, with 9
        # abolished and 12 redrawn districts of its own) - suggesting it
        # back would be a dead end. So the state is only offered once it is
        # actually checked to resolve.
        state = resolution.candidates[0].state if resolution.candidates else None
        alternative = "ask about a different, currently answerable district or state instead"
        if state is not None:
            state_resolution = resolve_region(Region(name=state, type=RegionType.STATE))
            alternative = (
                f"ask about {state} as a whole, or a different district within it"
                if state_resolution.resolved
                else f"ask about a different district within {state}, since {state} itself "
                "cannot be answered as a whole either"
            )
        return _refuse(resolution.code or "boundary_changed", message, alternative)

    # NOT_FOUND
    alternative = "name a specific Indian district or state, spelled as it appears officially"
    if resolution.clarification is not None and resolution.clarification.options:
        alternative = "did you mean " + resolution.clarification.options[0].label + "?"
    return _refuse(resolution.code or CODE_REGION_NOT_FOUND, message, alternative)


def resume_clarified(
    spec: QuerySpec, chosen_region: Region, *, compare_period: Period | None = None
) -> Decision:
    """Re-decide ``spec`` with its ambiguous region replaced by one the user picked.

    Exists for P3-09's orchestration layer: a :data:`Outcome.CLARIFY` decision
    carries the original, still-ambiguous :class:`QuerySpec` only inside its
    own :class:`~earth_agent.engine.regions.Clarification` (as the question
    text and candidate list), not as a spec a caller can mutate and resubmit.
    The orchestrator holds the pre-clarification ``spec`` itself (from the
    state it checkpointed before interrupting) and a :class:`~earth_agent.engine.regions.Candidate`
    the human chose; ``chosen_region`` is that candidate's own
    ``.to_region()`` - never hand-typed, so this function can only ever
    resolve to the exact place the candidate names, not a fresh guess.

    Runs every clock-independent rule again (``QuerySpec`` revalidates on
    ``model_copy``) and resolves the new region exactly as :func:`decide`
    would have, including the possibility - unlikely, since the candidate
    came from the resolver's own index, but not impossible if the gazetteer
    changed between the interrupt and the resume - that it is itself
    unresolvable. This function never trusts "the candidate must resolve"
    as an assumption; it re-checks, the same way the first resolution was
    checked.

    **This function does not itself check that ``chosen_region`` was one of
    the places the original clarification actually offered** - it resolves
    whatever region it is given, on that region's own merits. "Never a fresh
    guess" above describes the composition this module's one real caller
    (``orchestrate.decide_node``) builds: it selects ``chosen_region`` from
    ``decision.clarification.options`` by a validated index, so only an
    offered candidate ever reaches here. A caller that invokes this function
    directly, bypassing that selection, is responsible for making the same
    guarantee itself - adversarial review confirmed calling this with an
    unrelated, never-offered district resolves to that district "cleanly",
    which is correct behaviour for an arbitrary ``Region`` but would be a
    silent substitution if the caller's own offered-candidate check were
    missing or wrong. Found by review; recorded here rather than changed,
    because enforcing it inside this function would need it to also accept
    and check against the whole candidate list, which is more coupling than
    "resolve this region" should need - the one caller that exists already
    enforces it, correctly, before calling in.
    """
    new_spec = spec.model_copy(update={"region": chosen_region})
    resolution = resolve_region(new_spec.region)
    if resolution.status is Status.RESOLVED:
        region = resolution.region
        assert region is not None
        return Decision(
            Outcome.ALLOW,
            spec=new_spec,
            caveat_codes=region.caveats,
            compare_period=compare_period,
        )
    if resolution.status is Status.AMBIGUOUS:
        assert resolution.clarification is not None
        return Decision(
            Outcome.CLARIFY,
            reason_code=resolution.code,
            message=resolution.message,
            clarification=resolution.clarification,
        )
    alternative = "name a specific Indian district or state, spelled as it appears officially"
    if resolution.clarification is not None and resolution.clarification.options:
        alternative = "did you mean " + resolution.clarification.options[0].label + "?"
    return _refuse(resolution.code or CODE_REGION_NOT_FOUND, resolution.message, alternative)
