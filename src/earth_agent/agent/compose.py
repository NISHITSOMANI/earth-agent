"""Answer composer: computed results in, prose and a renderable answer out (task P3-05).

Four design calls, each forced by something already decided upstream rather
than chosen freely here:

**Templates, not a model.** ADR 0008 settled that no number reaching a user
may pass through a language model, and the implementation plan names
"templates first; LLM paraphrase optional/secondary" for this task. There is
no LLM path in this module at all - it is not merely unused, it does not
exist, so there is nothing for a future change to accidentally route a number
through. Every sentence below is built by a template function reading
display-rounded fields off :class:`~earth_agent.engine.analysis.AnalysisResult`,
:class:`~earth_agent.engine.anomaly.AnomalyResult` and
:class:`~earth_agent.engine.verify.VerifyReport`, through :func:`_record`,
which is also the one place a number enters :class:`Answer.facts` - the small,
auditable map that P3-06's number guard checks every composed number against.
A template that formatted a number without going through :func:`_record` would
produce a number :data:`Answer.facts` cannot vouch for, which is exactly what
P3-06 is built to catch; keeping the single choke point here is what makes
that check well-defined rather than a best-effort scan. P3-06's
:func:`~earth_agent.agent.guard.check_number_provenance` runs inside
:func:`compose` itself, on every ``ok=True`` result, before it is returned -
not as an optional check a caller might forget to run.

**A stale provenance store does not withhold the number.** :func:`~earth_agent.engine.provenance.build_provenance`
raises :class:`~earth_agent.engine.provenance.ProvenanceError` when the
derived store's embedded metadata disagrees with the current registry entry -
a mismatch in *labelling*, not in the arithmetic that produced ``result.value``.
Refusing to show a correctly computed number because its citation panel could
not be assembled would be its own kind of dishonesty - hiding a true answer
behind an unrelated bookkeeping problem. So this module still composes the
numeric answer and attaches an explicit ``provenance_note`` explaining the
citation panel is missing and why, rather than silently dropping the citation
or refusing the whole answer.

**Chart data and map data are identifiers, not geometry.** The plan asks for
"chart data, map data and provenance block." Chart data is unambiguous: the
query period's own series, and - for an anomaly - every baseline window's
series, in a plain ``{date, value}`` shape a client can plot directly, no
prose involved. Map data is scoped narrower than it might sound: this module
has no polygon geometry to hand back (that lives in the boundary file
:mod:`earth_agent.data.boundaries` reads, not in anything an
:class:`AnalysisResult` carries), so "map data" here is the region's type,
label, state and district id(s) - enough for a later rendering layer to look
the geometry up by id, not a GeoJSON payload. Inventing placeholder geometry
here would be the exact silent-substitution failure this product exists to
refuse, just moved into a new field.

**A verifier REJECT is not the same kind of "no" as a P3-04 refusal, and this
module owns only the second.** :mod:`earth_agent.agent.refuse` decides
whether a *question* is answerable at all - out of scope, sub-grid, before
the record, not yet published - entirely from the spec and the clock, before
any data is read. Its ``Decision.ALLOW`` is a promise that the question is
well-formed and in scope, not a promise that today's store happens to hold
enough of the relevant data to compute it. Two further things can still go
wrong once computation is attempted, and both are this module's to turn into
an honest "cannot be answered" rather than a composed number:
:func:`~earth_agent.engine.analysis.analyse` can raise
:class:`~earth_agent.engine.analysis.EngineError` (e.g. ``baseline_incomplete``
when the backfill has not reached a baseline year yet - see gold item G14,
whose committed golden answer is exactly this refusal, computed against
today's actual store rather than assumed complete), and
:func:`~earth_agent.engine.verify.verify` can return ``report.ok is False``
(e.g. a fill-value leak or coverage below the trust floor). Both end in the
same shape of result here - :class:`Answer` with ``ok=False`` - because from
a user's perspective "not enough data has arrived yet" and "the data that
arrived failed a sanity check" are both "no number today," but they are kept
on separate codes so a caller can tell a question that will answer itself
once ingestion catches up from one that needs a person to look at it.
``compose()`` therefore accepts only an ``ALLOW`` :class:`~earth_agent.agent.refuse.Decision`;
a ``REFUSE`` or ``CLARIFY`` decision already carries everything needed to
render it (``.message``/``.suggested_alternative``/``.clarification``), with
nothing left for this module to compose.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from earth_agent.agent.refuse import Decision, Outcome
from earth_agent.data.store import StoreError
from earth_agent.engine.analysis import AnalysisResult, EngineError, RegionUnresolved, analyse
from earth_agent.engine.provenance import ProvenanceCard, ProvenanceError, build_provenance
from earth_agent.engine.source import Source
from earth_agent.engine.spec import BaselineKind, Operation, Period, Variable
from earth_agent.engine.units import display_round
from earth_agent.engine.verify import ConfidenceLevel, VerifyReport, verify

__all__ = ["Answer", "ChartPoint", "compose"]

#: Human phrasing for each in-scope variable. Keyed on the enum, not its bare
#: string, so a renamed member fails loudly at import time instead of
#: silently falling back to a code.
_VARIABLE_LABELS: dict[Variable, str] = {
    Variable.PRECIPITATION: "rainfall",
    Variable.TEMPERATURE_MEAN: "mean temperature",
    Variable.TEMPERATURE_MAX: "maximum temperature",
    Variable.TEMPERATURE_MIN: "minimum temperature",
}

_BASELINE_KIND_LABELS: dict[BaselineKind, str] = {
    BaselineKind.REFERENCE: "the reference normal",
    BaselineKind.TRAILING: "a trailing baseline",
    BaselineKind.EXPLICIT: "an explicit baseline",
}

#: Plain-language text for a district boundary caveat code. Deliberately
#: small and explicit, not a generic "see documentation" - a code with no
#: entry here still surfaces, with the bare code named, rather than being
#: dropped; see :func:`_caveat_texts`.
_CAVEAT_TEXT: dict[str, str] = {
    "boundary.leh_unadministered_extent": (
        "this district's boundary includes a high-altitude extent India does not administer; "
        "the figure averages terrain that may not reflect conditions in its settled areas"
    ),
}


@dataclass(frozen=True, slots=True)
class ChartPoint:
    """One point of a plottable series. Values are already display-rounded."""

    date: dt.date
    value: float | None


@dataclass(frozen=True, slots=True)
class Answer:
    """What the composer produced, or why it could not.

    Exactly one of the two shapes is populated: ``ok=False`` carries only
    ``reason_code``/``message``, no numbers at all; ``ok=True`` carries
    ``prose`` and everything behind it. ``facts`` is the auditable map
    :func:`_record` built while composing ``prose`` - every number named in
    the prose appears here under some label, which is what lets a caller (or
    P3-06's number guard) check the one against the other mechanically.
    """

    ok: bool
    reason_code: str = ""
    message: str = ""
    prose: str = ""
    facts: dict[str, Any] = field(default_factory=dict)
    confidence: str = ""
    caveats: tuple[str, ...] = ()
    limitation_texts: tuple[str, ...] = ()
    chart_data: tuple[ChartPoint, ...] = ()
    #: Baseline year -> that window's own series. Empty outside an anomaly.
    baseline_chart_data: dict[int, tuple[ChartPoint, ...]] = field(default_factory=dict)
    #: Baseline year -> that window's aggregate (the same quantity as
    #: ``anomaly.value``), display-rounded the way the anomaly sentence rounds
    #: its own figures. Added for P4-08's anomaly chart: the engine computed
    #: these (``AnomalyResult.windows``) but nothing exposed them, and a client
    #: summing ``baseline_chart_data`` itself would be computing a number
    #: outside the engine (ADR 0010). Empty outside an anomaly.
    baseline_values: dict[int, float | None] = field(default_factory=dict)
    #: What ``chart_data`` and ``baseline_values`` *are*: the variable, the
    #: units its values are in, and the period it covers. Found by looking at
    #: P4-08's first rendered charts: a client guessing these from the
    #: provenance card labelled an anomaly's millimetres "percent" (the card's
    #: ``display_units`` is the *headline's* unit) and titled a temperature
    #: chart with the product's internal name ("T2MMIN").
    chart_meta: dict[str, str] = field(default_factory=dict)
    #: The compared period's own daily series, when the question compared two
    #: periods ("July 2026 compared to July 2022"). Empty otherwise.
    compare_chart_data: tuple[ChartPoint, ...] = ()
    map_data: dict[str, Any] = field(default_factory=dict)
    provenance: ProvenanceCard | None = None
    #: Set only when ``provenance`` is ``None`` despite ``ok=True`` - see the
    #: module docstring's "a stale provenance store does not withhold the number".
    provenance_note: str | None = None
    #: A pointer, not a copy: P2-09's exporter already does this job.
    notebook_note: str = (
        "a reproducible Jupyter notebook and script for this exact answer are available via "
        "earth_agent.engine.notebook.export_notebook()/export_script()"
    )


def canonical_fact_text(value: Any) -> str:
    """The exact text a fact value renders as in prose - shared with the number
    guard (P3-06) so "is this prose number traceable" means "does it equal
    this function applied to some fact," checked the same way on both sides.
    """
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _record(facts: dict[str, Any], label: str, value: Any) -> str:
    """Store ``value`` under ``label`` in ``facts`` and return it formatted for prose.

    The one place a number is allowed to enter composed text. A template that
    interpolates a number without going through this function puts a number
    in the prose that :data:`Answer.facts` cannot vouch for - the exact defect
    P3-06's number guard exists to catch.
    """
    facts[label] = value
    return canonical_fact_text(value)


# --- prose, one function per operation ------------------------------------------------


def _variable_label(variable: Variable) -> str:
    return _VARIABLE_LABELS[variable]


def _compose_timeseries(
    result: AnalysisResult, variable_label: str, region_label: str, period_label: str, facts: dict
) -> str:
    n_days = _record(facts, "coverage.n_days", result.coverage.n_days)
    n_with_data = _record(facts, "coverage.n_days_with_data", result.coverage.n_days_with_data)
    return (
        f"Day-by-day {variable_label} for {region_label} over {period_label}: "
        f"{n_with_data} of {n_days} days have data. See the chart data for the full series."
    )


def _compose_scalar(
    result: AnalysisResult, variable_label: str, region_label: str, period_label: str, facts: dict
) -> str:
    value = _record(facts, "value", result.reported_value)
    units = result.units
    op = result.operation
    if op is Operation.TOTAL:
        return f"Total {variable_label} in {region_label} over {period_label} was {value} {units}."
    if op is Operation.MEAN:
        return (
            f"Average {variable_label} in {region_label} over {period_label} was {value} {units}."
        )
    when = _record(facts, "when", result.when.isoformat() if result.when is not None else "unknown")
    superlative = "highest" if op is Operation.MAX else "lowest"
    return (
        f"The {superlative} {variable_label} in {region_label} during {period_label} was "
        f"{value} {units}, on {when}."
    )


def _compose_anomaly(
    result: AnalysisResult, variable_label: str, region_label: str, period_label: str, facts: dict
) -> str:
    anomaly = result.anomaly
    assert anomaly is not None
    value_raw = anomaly.reported("value")
    normal_raw = anomaly.reported("normal")
    value = _record(facts, "anomaly.value", value_raw)
    normal = _record(facts, "anomaly.normal", normal_raw)
    # The displayed absolute is derived from the two numbers just displayed,
    # not read independently off anomaly.absolute - found by adversarial
    # review: value=10.004/normal=9.996 (raw absolute 0.008) independently
    # rounded to "10 degC" / "10 degC" / "0.01 degC above", which states a
    # difference the two displayed figures contradict (10 - 10 = 0). Deriving
    # the absolute from the already-rounded value and normal is itself a
    # legitimate re-aggregation of what is already shown, not a new computed
    # fact - the invariant this module protects is "every number traces to a
    # result field", not "no arithmetic ever touches a displayed number".
    absolute = display_round(value_raw - normal_raw, anomaly.units)
    kind = _BASELINE_KIND_LABELS[anomaly.baseline.kind]

    if absolute == 0:
        sentence = (
            f"The {anomaly.quantity} {variable_label} in {region_label} over {period_label} was "
            f"{value} {anomaly.units}, about equal to the {anomaly.baseline.label} normal of "
            f"{normal} {anomaly.units} ({kind})."
        )
        _record(facts, "anomaly.absolute_abs", 0.0)
    else:
        direction = "above" if absolute > 0 else "below"
        absolute_abs = _record(facts, "anomaly.absolute_abs", abs(absolute))
        sentence = (
            f"The {anomaly.quantity} {variable_label} in {region_label} over {period_label} was "
            f"{value} {anomaly.units}, {absolute_abs} {anomaly.units} {direction} the "
            f"{anomaly.baseline.label} normal of {normal} {anomaly.units} ({kind})."
        )
    if anomaly.percent is not None:
        # ``anomaly.percent`` is the *departure* from normal
        # (100 * absolute / normal, engine/anomaly.py), signed: +12 means 12%
        # above normal. Found in P4-06, reading a real answer through the web
        # app: this sentence used to say "That is 12% of normal", which reads
        # as a deep drought for a season that was 12% wetter than normal (and
        # as a negative share for a drier one). The signed value stays a fact
        # - the gold harness grades it - but the prose states its magnitude
        # with a direction, both traceable, and states no direction at all
        # when the displayed difference above already rounds to zero, so the
        # two sentences can never disagree.
        percent_raw = anomaly.reported("percent")
        _record(facts, "anomaly.percent", percent_raw)
        if absolute == 0 or percent_raw == 0:
            sentence += (
                " The difference rounds to zero at the precision shown, so no percentage "
                "departure is stated."
            )
        else:
            percent_abs = _record(facts, "anomaly.percent_abs", abs(percent_raw))
            percent_direction = "above" if percent_raw > 0 else "below"
            sentence += f" That is {percent_abs}% {percent_direction} normal."
    else:
        sentence += f" A percentage of normal is not given: {anomaly.percent_withheld}."

    percentile = _record(facts, "anomaly.percentile", anomaly.reported("percentile"))
    below = _record(facts, "anomaly.below", anomaly.below)
    equal = _record(facts, "anomaly.equal", anomaly.equal)
    above = _record(facts, "anomaly.above", anomaly.above)
    n_years = _record(facts, "anomaly.n_years", anomaly.n_years)
    sentence += (
        f" This period ranks at the {percentile}th percentile among the {n_years} baseline "
        f"years ({below} below, {equal} equal, {above} above)."
    )
    if anomaly.overlaps_query:
        sentence += (
            " Note: the period being judged is part of its own baseline, which damps the "
            "anomaly somewhat."
        )
    return sentence


_COMPARE_OPENING = {
    Operation.TOTAL: "Total {variable} in {region} over {period}",
    Operation.MEAN: "Average {variable} in {region} over {period}",
    Operation.MAX: "The highest {variable} in {region} during {period}",
    Operation.MIN: "The lowest {variable} in {region} during {period}",
}


def _compose_comparison(result: AnalysisResult, other: AnalysisResult, facts: dict) -> str:
    """One period against another, both computed by the engine (ADR 0039).

    The difference is taken between the two values *as displayed*, the same
    rule the anomaly sentence follows, so the stated gap always equals the
    gap between the two figures the reader sees. A percentage is given only
    for rainfall, and only against a non-zero amount: a percentage of a
    temperature level depends on its scale (the anomaly rule, again).
    """
    variable = _variable_label(result.spec.variable)
    units = result.units
    a_raw, b_raw = result.reported_value, other.reported_value
    a = _record(facts, "value", a_raw)
    b = _record(facts, "compare.value", b_raw)
    opening = _COMPARE_OPENING[result.operation].format(
        variable=variable, region=result.region.label, period=result.spec.period.label
    )
    a_when = b_when = ""
    if result.operation in (Operation.MAX, Operation.MIN):
        a_when = " (on " + _record(facts, "when", result.when.isoformat()) + ")"
        b_when = " (on " + _record(facts, "compare.when", other.when.isoformat()) + ")"
    sentence = (
        f"{opening} was {a} {units}{a_when}, compared with {b} {units}{b_when} over "
        f"{other.spec.period.label}"
    )
    difference = display_round(a_raw - b_raw, units)
    is_rain = result.spec.variable is Variable.PRECIPITATION
    if difference == 0:
        _record(facts, "compare.difference_abs", 0.0)
        return sentence + ": the same, at the precision shown."
    more, less = ("more", "less") if is_rain else ("higher", "lower")
    direction = more if difference > 0 else less
    gap = _record(facts, "compare.difference_abs", abs(difference))
    sentence += f": {gap} {units} {direction}"
    if is_rain and b_raw != 0:
        percent = display_round(100 * (a_raw - b_raw) / b_raw, "percent")
        if percent != 0:
            sentence += f" ({_record(facts, 'compare.percent_abs', abs(percent))}% {direction})"
    return sentence + "."


def _compose_prose(result: AnalysisResult, facts: dict) -> str:
    variable_label = _variable_label(result.spec.variable)
    region_label = result.region.label
    period_label = result.spec.period.label
    op = result.operation
    if op is Operation.ANOMALY:
        return _compose_anomaly(result, variable_label, region_label, period_label, facts)
    if op is Operation.TIMESERIES:
        return _compose_timeseries(result, variable_label, region_label, period_label, facts)
    return _compose_scalar(result, variable_label, region_label, period_label, facts)


# --- caveats and limitations, surfaced plainly -----------------------------------------


def _caveat_texts(
    decision: Decision, report: VerifyReport, result: AnalysisResult
) -> tuple[str, ...]:
    district_caveats = tuple(
        _CAVEAT_TEXT.get(code, f"a boundary caveat applies to this region (code: {code})")
        for code in decision.caveat_codes
    )
    verify_caveats = tuple(issue.message for issue in report.caveats)
    # An anomaly that withholds its percent carries a real, structural reason
    # (percent_withheld) that was previously only in the prose string, not in
    # Answer.caveats - found by adversarial review: a caller that renders
    # caveats structurally, without re-parsing prose, missed it entirely.
    anomaly_caveats = (
        (result.anomaly.percent_withheld,)
        if result.anomaly is not None and result.anomaly.percent is None
        else ()
    )
    return (*result.region.notes, *district_caveats, *verify_caveats, *anomaly_caveats)


def _limitation_texts(result: AnalysisResult, codes: tuple[str, ...]) -> tuple[str, ...]:
    if not codes:
        return ()
    from earth_agent.registry import get_registry

    product = get_registry().get(result.product)
    by_code = {limitation.code: limitation.summary for limitation in product.limitations}
    return tuple(by_code.get(code, code) for code in codes)


def _confidence_note(result: AnalysisResult, report: VerifyReport, facts: dict[str, Any]) -> str:
    """Explain a non-HIGH confidence in words, even when nothing in ``report.caveats``
    does.

    ``verify._confidence_factors`` downgrades confidence for a single-cell
    region or a boundary-caveat district without ever emitting a
    :class:`~earth_agent.engine.verify.VerifyIssue` for either - found by
    adversarial review: a region resting on exactly one grid cell, with
    otherwise complete coverage, reported ``confidence: medium`` with
    ``caveats: ()`` and prose that could only say "see the limitations
    listed", which listed nothing relevant. The two conditions are checked
    again here, directly off the same public fields ``verify.py`` reads
    (:attr:`Coverage.n_cells`, :attr:`ResolvedRegion.caveats`), rather than
    importing its private ``_confidence_factors`` - a small, deliberate
    duplication of two field checks, not of the confidence *policy* itself.

    ``facts`` is threaded through (not just read) because this function states
    ``result.coverage.n_cells`` in prose - found by P3-06's number guard while
    it was first exercised against this module: the number was interpolated
    directly, not through :func:`_record`, which is exactly the defect the
    guard exists to catch, caught here before the guard ever had to reject a
    real answer for it.
    """
    reasons = [issue.message for issue in report.caveats]
    if result.coverage.n_cells <= 1:
        n_cells = _record(facts, "coverage.n_cells", result.coverage.n_cells)
        reasons.append(
            f"this figure rests on a single grid cell ({n_cells}), not several averaged together"
        )
    if result.region.caveats:
        reasons.append(
            "this region carries a boundary caveat (see the caveats listed with this answer)"
        )
    if result.anomaly is not None and any(w.coverage.n_cells <= 1 for w in result.anomaly.windows):
        reasons.append("at least one baseline year also rests on a single grid cell")
    if not reasons:
        reasons.append("see the limitations listed with this answer")
    return f" Confidence: {report.confidence.value} ({'; '.join(reasons)})."


# --- no-number outcomes -----------------------------------------------------------------


def _no_number(code: str, message: str) -> Answer:
    return Answer(ok=False, reason_code=code, message=message, confidence=ConfidenceLevel.LOW.value)


# --- the entry point ---------------------------------------------------------------------


_CONFIDENCE_ORDER = (ConfidenceLevel.LOW, ConfidenceLevel.MEDIUM, ConfidenceLevel.HIGH)


def _compare_side(
    spec: Any, period: Period, source: Source | None = None
) -> tuple[AnalysisResult, VerifyReport] | Answer:
    """The compared period's result and verification, or the no-number Answer
    that says why it could not be computed - for which the whole comparison
    is withheld: half a comparison is not an answer to it."""
    other_spec = spec.model_copy(update={"period": period})
    try:
        other = analyse(other_spec) if source is None else analyse(other_spec, source=source)
    except (RegionUnresolved, EngineError) as error:
        return _no_number(error.code, f"the period compared with ({period.label}): {error}")
    except StoreError as error:
        return _no_number("store_broken", f"the derived store itself could not be read: {error}")
    other_report = verify(other)
    if not other_report.ok:
        rejection = other_report.rejections[0]
        return _no_number(
            rejection.code, f"the period compared with ({period.label}): {rejection.message}"
        )
    return other, other_report


def compose(decision: Decision, *, source: Source | None = None) -> Answer:
    """Turn an ``ALLOW`` :class:`~earth_agent.agent.refuse.Decision` into an :class:`Answer`.

    ``source`` is where the engine reads from; the default is the store. The
    explorer (ADR 0043) passes a :class:`~earth_agent.engine.source.PreloadedSource`
    so it can compose one answer per district without one store read per
    window. It changes where rows come from, never what is done with them:
    the verifier and the number guard below run either way.

    Raises :class:`ValueError` for a ``REFUSE``/``CLARIFY`` decision: those
    already carry everything needed to render them, with nothing left to
    compose - see the module docstring's last design call.
    """
    if decision.outcome is not Outcome.ALLOW:
        raise ValueError(
            "compose() only composes an ALLOW decision; render a REFUSE or CLARIFY Decision "
            "directly from its own .message/.suggested_alternative/.clarification fields"
        )
    spec = decision.spec
    assert spec is not None

    try:
        result = analyse(spec) if source is None else analyse(spec, source=source)
    except RegionUnresolved as error:
        return _no_number(error.code, str(error))
    except EngineError as error:
        return _no_number(error.code, str(error))
    except StoreError as error:
        # Distinct from EngineError's own "store_unavailable" (missing years,
        # disagreeing provenance between files - a question about how much
        # data exists). This is the store itself failing to read at all
        # (district_weights()/read_metadata() raise bare StoreError, not
        # wrapped) - an operational problem, not a coverage one. Found by
        # adversarial review: uncaught, this crashed compose() instead of
        # producing an honest no-number Answer.
        return _no_number(
            "store_broken",
            f"the derived store itself could not be read: {error}. This is an operational "
            "problem with the store, not a question about how much data it holds for this period.",
        )

    report = verify(result)
    if not report.ok:
        rejection = report.rejections[0]
        return _no_number(rejection.code, rejection.message)

    other: AnalysisResult | None = None
    other_report: VerifyReport | None = None
    if decision.compare_period is not None:
        compared = _compare_side(spec, decision.compare_period, source)
        if isinstance(compared, Answer):
            return compared
        other, other_report = compared

    try:
        provenance: ProvenanceCard | None = (
            build_provenance(result) if source is None else build_provenance(result, source)
        )
        provenance_note = None
    except ProvenanceError as error:
        provenance = None
        provenance_note = (
            "a provenance/citation panel could not be built for this answer "
            f"({error}). This is a mismatch between the derived store's embedded metadata and "
            "the current product registry, not a problem with the computation - the number "
            "above does not depend on it - so the answer is still shown, without a citation."
        )

    facts: dict[str, Any] = {}
    if other is not None:
        prose = _compose_comparison(result, other, facts)
    else:
        prose = _compose_prose(result, facts)
    if report.confidence is not ConfidenceLevel.HIGH:
        prose += _confidence_note(result, report, facts)
    confidence = report.confidence
    caveats = _caveat_texts(decision, report, result)
    if other is not None and other_report is not None:
        if other_report.confidence is not ConfidenceLevel.HIGH:
            prose += " The period compared with:" + _confidence_note(other, other_report, facts)
        confidence = min((report.confidence, other_report.confidence), key=_CONFIDENCE_ORDER.index)
        extra = _caveat_texts(decision, other_report, other)
        caveats = tuple(dict.fromkeys((*caveats, *extra)))

    chart_data = tuple(ChartPoint(d, v) for d, v in result.series)
    baseline_chart_data = (
        {
            window.year: tuple(ChartPoint(d, v) for d, v in window.series)
            for window in result.anomaly.windows
        }
        if result.anomaly is not None
        else {}
    )
    baseline_values = (
        {
            window.year: display_round(window.value, result.anomaly.units)
            for window in result.anomaly.windows
        }
        if result.anomaly is not None
        else {}
    )
    chart_meta = {
        "variable": result.spec.variable.value,
        "variable_label": _variable_label(result.spec.variable),
        "units": result.anomaly.units if result.anomaly is not None else result.units,
        "period_label": result.spec.period.label,
    }
    compare_chart_data: tuple[ChartPoint, ...] = ()
    if other is not None:
        chart_meta["compare_period_label"] = other.spec.period.label
        chart_meta["compare_period_start"] = other.spec.period.start.isoformat()
        chart_meta["compare_period_end"] = other.spec.period.end.isoformat()
        compare_chart_data = tuple(ChartPoint(d, v) for d, v in other.series)
    map_data = {
        "region_type": result.region.type.value,
        "label": result.region.label,
        "state": result.region.state,
        "district_ids": list(result.region.district_ids),
    }

    answer = Answer(
        ok=True,
        prose=prose,
        facts=facts,
        confidence=confidence.value,
        caveats=caveats,
        limitation_texts=_limitation_texts(result, report.limitation_codes),
        chart_data=chart_data,
        baseline_chart_data=baseline_chart_data,
        baseline_values=baseline_values,
        chart_meta=chart_meta,
        compare_chart_data=compare_chart_data,
        map_data=map_data,
        provenance=provenance,
        provenance_note=provenance_note,
    )

    # The number guard (P3-06, ADR 0010) is mandatory, not opt-in: it runs
    # here, inside compose() itself, so there is no route to a user-facing
    # Answer that skips it. An easily-skipped check is not an enforced
    # invariant - see docs/decisions/0026-number-guard.md.
    from earth_agent.agent.guard import check_number_provenance

    guard_result = check_number_provenance(answer)
    if not guard_result.ok:
        return _no_number(
            "number_not_traceable",
            "an internal consistency check rejected this answer before it was shown: "
            f"the composed text stated {guard_result.untraceable!r} with no matching entry in "
            "the computed facts behind it. This is a bug in the composer, not a property of the "
            "data, and the answer is withheld rather than shown with an unverified number.",
        )
    return answer
