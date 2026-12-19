"""An AI-written report around a computed answer (ADR 0038).

The rule-based answer says one thing ("Total rainfall in Wayanad ... was
1289.14 mm."). A person usually wants the context around it: how that compares
with normal, the wettest day, the month-by-month split. This module lets a
local language model decide which of those belong in the answer, has the
engine compute each one, and lets the model write the result up - **without
the model ever writing a number** (ADR 0010, kept as it stands).

How, in four steps:

1. **Plan (model).** The model is shown the question, how it was read, and a
   fixed menu of extra analyses that make sense for it (:func:`options_for`).
   It picks up to :data:`MAX_EXTRAS`. It cannot ask for anything off the menu
   - the reply's JSON schema enumerates exactly the names offered - and a
   choice shorter than :data:`MIN_EXTRAS` is topped up from a fixed default
   order, so a model failure costs the extras' *selection*, never the answer.
2. **Compute (code).** Each chosen analysis becomes an ordinary
   :class:`~earth_agent.engine.spec.QuerySpec` and goes through
   :func:`~earth_agent.agent.compose.compose` - the same compute, verify and
   number-guard path as every answer. One that cannot be computed (a baseline
   year the store does not hold yet) is listed as unavailable, with the
   reason, rather than dropped silently.
3. **Write (model).** The model gets the question and a list of *slots* -
   ``{{answer}}``, ``{{wettest_day_date}}``, ``{{vs_normal}}`` - each with a
   description of what it stands for, **but not its value**, plus one worked
   example. It writes a headline, key points and a short summary using the
   slots. A slot is an amount, a date, or - where a bare number would invite
   a misreading - a whole phrase the app writes ("232.9 mm (21.7%) above the
   2013-2022 normal of 1,073.11 mm"), so the direction of a difference is
   always the app's word, never the model's.
4. **Check and fill (code).** Every sentence the model wrote is checked
   before any value goes in. A sentence is dropped if it contains a digit (a
   number the model typed), a slot that was not offered, the same slot twice,
   no figure at all (filler such as "this data covers the period"), or a
   judgement word (:data:`_JUDGEMENT_WORDS`: "above", "wetter", "heavy", ...):
   the model never saw a value, so any judgement of one is a guess. The slots
   are then filled, and the filled text - with every row of the figures table
   - is run through the same number guard
   (:func:`~earth_agent.agent.guard.check_number_provenance`) every composed
   answer passes. If the guard rejects it there is no report: the plain
   answer stands alone.

What this cannot check: whether a sentence's *wording* fits the figure the app
puts into it (the model could write "{{wettest_day}} fell over the whole
month"). Slot descriptions are written to make that rare, the report is
labelled as written by a small local model, and the computed figures are
listed beneath it in a table the model has no hand in.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

import httpx

from earth_agent.agent.compose import Answer, ChartPoint, canonical_fact_text, compose
from earth_agent.agent.model_http import auth_headers
from earth_agent.agent.refuse import Decision, Outcome
from earth_agent.engine.spec import BaselineSpec, Operation, QuerySpec, Variable

__all__ = [
    "MAX_EXTRAS",
    "MIN_EXTRAS",
    "OPTIONS",
    "ReportModel",
    "build_report",
    "clean_text",
    "ollama_report_model",
    "options_for",
]

#: At most this many extra analyses on top of the answer itself: enough for
#: context, few enough that the report stays short and the compute stays fast.
MAX_EXTRAS = 4
#: A plan shorter than this is topped up from the default order. The first
#: live trial's model chose a single extra for every question, which left the
#: report with nothing to tie together.
MIN_EXTRAS = 2

#: A month-by-month split only for a period of 2 to this many months.
_MAX_MONTHS = 12


# --- the menu --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Option:
    """One extra analysis the model may ask for."""

    name: str
    label: str
    #: What the model is told the option is for.
    purpose: str
    variable: Variable
    operation: Operation


_PRECIP_OPTIONS = (
    Option(
        "total",
        "Total rainfall",
        "total rainfall over the whole period",
        Variable.PRECIPITATION,
        Operation.TOTAL,
    ),
    Option(
        "daily_average",
        "Average daily rainfall",
        "average rainfall per day over the period",
        Variable.PRECIPITATION,
        Operation.MEAN,
    ),
    Option(
        "wettest_day",
        "Wettest day",
        "the single day with the most rain, and how much fell",
        Variable.PRECIPITATION,
        Operation.MAX,
    ),
    Option(
        "vs_normal",
        "Compared with normal",
        "how the period's total compares with the normal for the same dates in other years",
        Variable.PRECIPITATION,
        Operation.ANOMALY,
    ),
    Option(
        "by_month",
        "Month by month",
        "total rainfall in each calendar month of the period",
        Variable.PRECIPITATION,
        Operation.TOTAL,
    ),
)

_TEMP_OPTIONS = (
    Option(
        "average",
        "Average temperature",
        "average daily mean temperature over the period",
        Variable.TEMPERATURE_MEAN,
        Operation.MEAN,
    ),
    Option(
        "hottest_day",
        "Hottest day",
        "the hottest daytime maximum temperature in the period, and its date",
        Variable.TEMPERATURE_MAX,
        Operation.MAX,
    ),
    Option(
        "coldest_night",
        "Coldest night",
        "the coldest night-time minimum temperature in the period, and its date",
        Variable.TEMPERATURE_MIN,
        Operation.MIN,
    ),
    Option(
        "vs_normal",
        "Compared with normal",
        "how the period's average temperature compares with the normal for the same dates",
        Variable.TEMPERATURE_MEAN,
        Operation.ANOMALY,
    ),
    Option(
        "by_month",
        "Month by month",
        "average temperature in each calendar month of the period",
        Variable.TEMPERATURE_MEAN,
        Operation.MEAN,
    ),
)

OPTIONS: dict[str, tuple[Option, ...]] = {
    "precipitation": _PRECIP_OPTIONS,
    "temperature": _TEMP_OPTIONS,
}

#: What a failed or empty plan falls back to, in order, before filtering to
#: what applies. Chosen for a general reader: the size of it, its peak, and
#: whether it was unusual.
_DEFAULT_PLAN = {
    "precipitation": ("total", "wettest_day", "vs_normal", "by_month"),
    "temperature": ("average", "hottest_day", "coldest_night", "vs_normal"),
}


def _family(variable: Variable) -> str:
    return "precipitation" if variable is Variable.PRECIPITATION else "temperature"


def _months(start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date]]:
    """Each calendar month touching ``start..end``, clipped to it."""
    out = []
    first = start.replace(day=1)
    while first <= end:
        nxt = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        out.append((max(start, first), min(end, nxt - dt.timedelta(days=1))))
        first = nxt
    return out


def options_for(spec: QuerySpec) -> tuple[Option, ...]:
    """The extras worth offering for ``spec``: none that repeats the answer itself."""
    offered = []
    n_months = len(_months(spec.period.start, spec.period.end))
    for option in OPTIONS[_family(spec.variable)]:
        if option.name == "by_month":
            if 2 <= n_months <= _MAX_MONTHS:
                offered.append(option)
            continue
        if option.operation is Operation.ANOMALY and spec.operation is Operation.ANOMALY:
            continue
        if option.variable is spec.variable and option.operation is spec.operation:
            continue
        offered.append(option)
    return tuple(offered)


# --- phrases the app writes: one shown, one audited --------------------------------------


@dataclass(frozen=True, slots=True)
class Phrase:
    """Text for one placeholder, in two forms built from the same values.

    ``display`` is what the reader sees (``1,289.14 mm``, ``30 Jul 2024``).
    ``audit`` is the same phrase with every number in the exact form
    :func:`~earth_agent.agent.compose.canonical_fact_text` gives it and every
    date in ISO form - the form the number guard checks against the facts.
    Both come from the same value through a fixed formatting function, so a
    phrase whose audit form passes the guard shows the reader the same number.
    """

    display: str
    audit: str

    def __add__(self, other: Phrase | str) -> Phrase:
        if isinstance(other, str):
            return Phrase(self.display + other, self.audit + other)
        return Phrase(self.display + other.display, self.audit + other.audit)

    def __radd__(self, other: str) -> Phrase:
        return Phrase(other + self.display, other + self.audit)


_UNIT_LABELS = {"mm": "mm", "mm/day": "mm per day", "degC": "°C"}


def _unit(units: str) -> str:
    return _UNIT_LABELS.get(units, units)


def _num(value: Any) -> Phrase:
    canonical = canonical_fact_text(value)
    shown = (
        format(value, ",g")
        if isinstance(value, float | int) and not isinstance(value, bool)
        else canonical
    )
    return Phrase(shown, canonical)


def _amount(value: Any, units: str) -> Phrase:
    return _num(value) + f" {_unit(units)}"


def _day(iso: str) -> Phrase:
    day = dt.date.fromisoformat(iso)
    return Phrase(f"{day.day} {day:%b %Y}", iso)


def _span(start: dt.date, end: dt.date) -> Phrase:
    if start == end:
        return _day(start.isoformat())
    return _day(start.isoformat()) + " to " + _day(end.isoformat())


def _year_range(years: list[int]) -> Phrase:
    first, last = min(years), max(years)
    return Phrase(f"{first}\u2013{last}", f"{first}-{last}")  # an en dash for the reader


def _baseline_years(answer: Answer) -> list[int]:
    return sorted(int(year) for year in answer.baseline_values)


def _vs_normal_phrase(answer: Answer, units: str) -> Phrase:
    """``232.9 mm (21.7%) above the 2013-2022 normal of 1,073.11 mm``.

    The direction word is decided here, from the computed facts - the one
    place a judgement of a value reaches the report.
    """
    facts = answer.facts
    value, normal = facts["anomaly.value"], facts["anomaly.normal"]
    years = _year_range(_baseline_years(answer))
    if facts.get("anomaly.absolute_abs") == 0 or value == normal:
        return "about equal to the " + years + " normal of " + _amount(normal, units)
    direction = "above" if value > normal else "below"
    gap = _amount(facts["anomaly.absolute_abs"], units)
    if "anomaly.percent_abs" in facts:
        gap = gap + " (" + _num(facts["anomaly.percent_abs"]) + "%)"
    return gap + f" {direction} the " + years + " normal of " + _amount(normal, units)


def _rank_phrase(answer: Answer) -> Phrase:
    """``higher than 9 of the 10 years in 2013-2022`` - complete, since the
    years not named are the ones above it."""
    facts = answer.facts
    below, equal, above, n = (
        facts["anomaly.below"],
        facts["anomaly.equal"],
        facts["anomaly.above"],
        facts["anomaly.n_years"],
    )
    years = _year_range(_baseline_years(answer))
    if below == n:
        return "higher than all " + _num(n) + " years in " + years
    if above == n:
        return "lower than all " + _num(n) + " years in " + years
    phrase = "higher than " + _num(below)
    if equal:
        phrase = phrase + " and equal to " + _num(equal)
    return phrase + " of the " + _num(n) + " years in " + years


# --- figures ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Slot:
    """One placeholder the model may use: what it means, and what fills it."""

    #: What the model is told this slot stands for (never its value).
    meaning: str
    phrase: Phrase
    #: ``False`` for ``{{place}}``/``{{period}}``: a sentence naming only
    #: those states no figure, and is dropped as filler.
    is_figure: bool = True


@dataclass(frozen=True, slots=True)
class Computed:
    """One analysis' result: its slots, its row in the figures table, and the
    answers behind it (for the number guard)."""

    label: str
    row: Phrase
    slots: dict[str, Slot]
    answers: tuple[Answer, ...]


def _units(answer: Answer) -> str:
    return answer.chart_meta.get("units", "")


def _value_slots(name: str, purpose: str, answer: Answer) -> tuple[Phrase, dict[str, Slot]]:
    """An amount, and - for a max/min - its date, as separate slots."""
    amount = _amount(answer.facts["value"], _units(answer))
    slots = {name: Slot(purpose, amount)}
    if "when" not in answer.facts:
        return amount, slots
    day = _day(str(answer.facts["when"]))
    slots[f"{name}_date"] = Slot(f"the date of {purpose}", day)
    return amount + " on " + day, slots


def _main(spec: QuerySpec, answer: Answer) -> Computed:
    variable = answer.chart_meta.get("variable_label", spec.variable.value)
    op = spec.operation
    if op is Operation.ANOMALY:
        units = _units(answer)
        value = _amount(answer.facts["anomaly.value"], units)
        gap = _vs_normal_phrase(answer, units)
        return Computed(
            f"{variable[:1].upper()}{variable[1:]} compared with normal",
            value + ", " + gap,
            {
                "answer": Slot(f"the {variable} in the period (the direct answer)", value),
                "vs_normal": Slot(
                    "how far the period was from normal, with direction, e.g. "
                    "'X mm (Y%) above the 2001-2020 normal of Z mm'",
                    gap,
                ),
                "vs_normal_rank": Slot(
                    "how the period ranks against the baseline years, e.g. "
                    "'higher than 9 of the 10 years in 2013-2022'",
                    _rank_phrase(answer),
                ),
            },
            (answer,),
        )
    if op is Operation.TIMESERIES:
        phrase = (
            _num(answer.facts["coverage.n_days_with_data"])
            + " of "
            + _num(answer.facts["coverage.n_days"])
            + " days"
        )
        return Computed(
            "Days with data",
            phrase,
            {"answer": Slot(f"how many days of daily {variable} values the chart shows", phrase)},
            (answer,),
        )
    if "compare.value" in answer.facts:
        return _comparison(spec, answer, variable)
    word = {
        Operation.TOTAL: "total",
        Operation.MEAN: "average",
        Operation.MAX: "highest daily",
        Operation.MIN: "lowest daily",
    }[op]
    row, slots = _value_slots("answer", f"the {word} {variable} (the direct answer)", answer)
    return Computed(f"{word[:1].upper()}{word[1:]} {variable}", row, slots, (answer,))


def _comparison(spec: QuerySpec, answer: Answer, variable: str) -> Computed:
    """Slots for a two-period comparison (ADR 0039): the answer, the other
    period's value, and the difference with its direction - decided here,
    from the computed values."""
    facts, units = answer.facts, _units(answer)
    meta = answer.chart_meta
    other_span = _span(
        dt.date.fromisoformat(meta["compare_period_start"]),
        dt.date.fromisoformat(meta["compare_period_end"]),
    )
    answer_slots = _value_slots("answer", f"the {variable} in the period asked about", answer)[1]
    other = _amount(facts["compare.value"], units)
    if "compare.when" in facts:
        other = other + " on " + _day(str(facts["compare.when"]))
    a, b = facts["value"], facts["compare.value"]
    if facts.get("compare.difference_abs") == 0:
        gap = "the same as the " + other + " of " + other_span
    else:
        rain = spec.variable is Variable.PRECIPITATION
        word = ("more" if a > b else "less") if rain else ("higher" if a > b else "lower")
        gap = _amount(facts["compare.difference_abs"], units)
        if "compare.percent_abs" in facts:
            gap = gap + " (" + _num(facts["compare.percent_abs"]) + "%)"
        gap = gap + f" {word} than the " + other + " of " + other_span
    slots = {
        **answer_slots,
        "comparison": Slot(
            "how the period compares with the other period asked about, with the difference "
            "and its direction, e.g. 'X mm (Y%) less than the Z mm of 1 Jul 2022 to 31 Jul 2022'",
            gap,
        ),
    }
    row = answer_slots["answer"].phrase
    if "answer_date" in answer_slots:
        row = row + " on " + answer_slots["answer_date"].phrase
    return Computed(
        f"{variable[:1].upper()}{variable[1:]}, compared",
        row + "; " + gap,
        slots,
        (answer,),
    )


def _decision(spec: QuerySpec, caveat_codes: tuple[str, ...]) -> Decision:
    return Decision(Outcome.ALLOW, spec=spec, caveat_codes=caveat_codes)


def _compute(spec_args: dict[str, Any], caveat_codes: tuple[str, ...]) -> Answer | str:
    """The composed answer for ``spec_args``, or why it could not be computed."""
    try:
        spec = QuerySpec(**spec_args)
    except ValueError as error:
        return _readable(str(error).splitlines()[0])
    answer = compose(_decision(spec, caveat_codes))
    return answer if answer.ok else _readable(answer.message)


def _readable(reason: str) -> str:
    """``reason`` without a leading ``[code]`` tag: the reader gets the sentence."""
    return re.sub(r"^\[[a-z_]+\]\s*", "", reason)


@dataclass(frozen=True, slots=True)
class Unavailable:
    label: str
    reason: str


def _extra(
    option: Option, spec: QuerySpec, caveat_codes: tuple[str, ...]
) -> Computed | Unavailable:
    base = {"variable": option.variable, "region": spec.region, "run": spec.run}

    if option.name == "by_month":
        rows: list[Phrase] = []
        answers: list[Answer] = []
        for start, end in _months(spec.period.start, spec.period.end):
            got = _compute(
                {**base, "period": {"start": start, "end": end}, "operation": option.operation},
                caveat_codes,
            )
            if isinstance(got, str):
                return Unavailable(option.label, got)
            answers.append(got)
            month = Phrase(f"{start:%b %Y}", f"{start.isoformat()} to {end.isoformat()}")
            rows.append(month + ": " + _amount(got.facts["value"], _units(got)))
        row = rows[0]
        for more in rows[1:]:
            row = row + "; " + more
        slot = Slot(f"a list with {option.purpose}, e.g. 'Jun: X mm; Jul: Y mm'", row)
        return Computed(option.label, row, {"by_month": slot}, tuple(answers))

    if option.operation is Operation.ANOMALY:
        got: Answer | str = ""
        for baseline in (BaselineSpec.reference(), BaselineSpec.trailing(10, spec.period.start)):
            got = _compute(
                {
                    **base,
                    "period": spec.period,
                    "operation": option.operation,
                    "baseline": baseline,
                },
                caveat_codes,
            )
            if not isinstance(got, str):
                break
        if isinstance(got, str):
            return Unavailable(option.label, got)
        gap = _vs_normal_phrase(got, _units(got))
        rank = _rank_phrase(got)
        return Computed(
            option.label,
            gap + "; " + rank,
            {
                "vs_normal": Slot(
                    "how far the period was from normal, with direction, e.g. "
                    "'X mm (Y%) above the 2001-2020 normal of Z mm'",
                    gap,
                ),
                "vs_normal_rank": Slot(
                    "how the period ranks against the baseline years, e.g. "
                    "'higher than 9 of the 10 years in 2013-2022'",
                    rank,
                ),
            },
            (got,),
        )

    got = _compute({**base, "period": spec.period, "operation": option.operation}, caveat_codes)
    if isinstance(got, str):
        return Unavailable(option.label, got)
    row, slots = _value_slots(option.name, option.purpose, got)
    return Computed(option.label, row, slots, (got,))


def _merge(answers: Iterable[Answer]) -> Answer:
    """One :class:`Answer` whose facts and dates are every given answer's, for the guard."""
    answers = list(answers)
    facts: dict[str, Any] = {}
    chart: list[ChartPoint] = []
    baseline: dict[int, tuple[ChartPoint, ...]] = {}
    baseline_values: dict[int, float | None] = {}
    for index, answer in enumerate(answers):
        facts.update({f"{index}.{key}": value for key, value in answer.facts.items()})
        chart.extend(answer.chart_data)
        chart.extend(answer.compare_chart_data)
        baseline.update(answer.baseline_chart_data)
        baseline_values.update(answer.baseline_values)
    return replace(
        answers[0],
        facts=facts,
        chart_data=tuple(chart),
        baseline_chart_data=baseline,
        baseline_values=baseline_values,
        caveats=(),
        limitation_texts=(),
    )


# --- checking what the model wrote -------------------------------------------------------

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_]+)\s*\}\}")
#: A small model sometimes writes ``{total}`` for ``{{total}}``.
_SINGLE_BRACE_RE = re.compile(r"(?<!\{)\{\s*([A-Za-z_]+)\s*\}(?!\})")
#: A unit written after a slot, which already carries its own. Includes units
#: the slot is *not* in: the first live run wrote "{{wettest_day}} inches".
_UNIT_AFTER_RE = (
    r"\s*(?:mm\b|millimet(?:re|er)s?\b|cm\b|centimet(?:re|er)s?\b|inch(?:es)?\b|°\s?[CF]\b"
    r"|degC\b|degF\b|degrees?(?:\s+(?:celsius|fahrenheit|c|f))?\b|celsius\b|fahrenheit\b|%)"
)
_DIGIT_RE = re.compile(r"\d")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")

#: Words that judge a value the model never saw. A sentence containing one
#: outside a placeholder is dropped: the app's own phrases already carry the
#: direction ("above the normal"), so the model never needs these.
_JUDGEMENT_WORDS = (
    "above",
    "below",
    "wetter",
    "drier",
    "dryer",
    "hotter",
    "colder",
    "warmer",
    "cooler",
    "higher",
    "lower",
    "surplus",
    "deficit",
    "deficient",
    "excess",
    "excessive",
    "record",
    "exceeded",
    "exceeding",
    "heavy",
    "heavier",
    "extreme",
    "severe",
    "unusual",
    "unusually",
    "significant",
    "significantly",
    "substantial",
    "substantially",
    "scanty",
    "abundant",
    "dry",
    "wet",
    "mild",
    "intense",
    # Found by the second live run ("a slight increase of {{vs_normal}}").
    "slight",
    "slightly",
    "increase",
    "increased",
    "decrease",
    "decreased",
    "rise",
    "rose",
    "drop",
    "dropped",
    "marginal",
    "marginally",
    "considerable",
    "considerably",
    "notable",
    "notably",
    "remarkable",
    "remarkably",
    "exceptional",
    "exceptionally",
    "high",
    "low",
)
#: Claims about time the model cannot know: found by the first comparison
#: report, which called July 2022 "the previous year" of July 2026 and a
#: 10-year normal "the long-term average".
_TIME_CLAIMS = (
    "previous year",
    "last year",
    "this year",
    "next year",
    "long-term",
    "long term",
    "decade",
    "decades",
    "century",
    "ever",
    "all-time",
    "historic",
    "historical",
)
_JUDGEMENT_RE = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in (*_JUDGEMENT_WORDS, *_TIME_CLAIMS)) + r")\b",
    re.IGNORECASE,
)


def _normalise(text: str, slots: dict[str, Slot]) -> str:
    text = _SINGLE_BRACE_RE.sub(
        lambda m: "{{" + m.group(1) + "}}" if m.group(1) in slots else m.group(0), text
    )
    # A slot already carries its unit; drop a unit the model repeats after it.
    text = re.sub(r"(\{\{\s*[A-Za-z_]+\s*\}\})" + _UNIT_AFTER_RE, r"\1", text, flags=re.IGNORECASE)

    # And a word that repeats the slot's own last word: "{{answer}} days"
    # where the slot ends "... 31 days" (found by the second live run).
    def drop_echo(match: re.Match[str]) -> str:
        slot = slots.get(match.group(2))
        last = slot.phrase.display.split()[-1].lower() if slot and slot.phrase.display else ""
        return match.group(1) if match.group(3).lower() == last else match.group(0)

    return re.sub(r"(\{\{\s*([A-Za-z_]+)\s*\}\})\s+([A-Za-z]+)\b", drop_echo, text)


def _sentence_ok(sentence: str, slots: dict[str, Slot]) -> bool:
    names = _PLACEHOLDER_RE.findall(sentence)
    if any(name not in slots for name in names):
        return False
    if len(names) != len(set(names)):
        return False
    if not any(slots[name].is_figure for name in names):
        return False
    bare = _PLACEHOLDER_RE.sub(" ", sentence)
    if "{" in bare or "}" in bare:
        return False
    return not _DIGIT_RE.search(bare) and not _JUDGEMENT_RE.search(bare)


def clean_text(text: Any, slots: dict[str, Slot]) -> tuple[str, int]:
    """``text`` with every sentence that fails a check removed, and how many were.

    A sentence survives only if it names at least one figure slot, names no
    slot twice and none that was not offered, and - outside its slots - has
    no digit and no judgement word. See the module docstring, step 4.
    """
    if not isinstance(text, str):
        return "", 0
    text = " ".join(_normalise(text, slots).split())
    kept, dropped = [], 0
    for sentence in _SENTENCE_RE.split(text):
        if not sentence:
            continue
        if _sentence_ok(sentence, slots):
            kept.append(sentence)
        else:
            dropped += 1
    return " ".join(kept), dropped


def _fill(text: str, slots: dict[str, Slot], form: str) -> str:
    return _PLACEHOLDER_RE.sub(lambda m: getattr(slots[m.group(1)].phrase, form), text)


# --- the model -----------------------------------------------------------------------------


class ReportModel(Protocol):
    """What :func:`build_report` needs from a language model."""

    #: Shown with the report, so a reader knows what wrote it.
    name: str

    def plan(self, brief: dict[str, Any]) -> list[str] | None: ...

    def write(self, brief: dict[str, Any]) -> dict[str, Any] | None: ...


PLAN_PROMPT = """You help answer questions about rainfall and temperature in Indian districts and states.
The user's question has already been read and its direct answer computed.
Choose the extra analyses, from the options offered, that would best help this user understand the answer.
Choose between {min_extras} and {max_extras}. Reply only with JSON: {{"analyses": [names]}}."""

WRITE_PROMPT = """You write short, clear reports about rainfall and temperature in India for non-experts.
You get the user's question and a list of slots like {{answer}}. Each slot has a description of what it stands for.
You do NOT know the values. The app replaces each slot with the real amount, date or phrase, including units.

Rules:
- Never write a digit (0-9). Every number, date and year must come from a slot.
- Never judge the values: do not write above, below, wetter, drier, hotter, colder, higher, lower, heavy, extreme, unusual or record. The slots already say this.
- Do not write units after a slot.
- Use each slot at most once per sentence, and only slots from the list.
- Do not mention causes or events that are not in the slots (no floods, cyclones, El Nino).
- headline: one sentence that directly answers the question, using {{answer}}.
- key_points: two to four short sentences, each about one slot that is not place or period.
- summary: two or three sentences that tie the figures together.

Example (for a different question, with different slots):
{"headline": "{{place}} received {{answer}} of rain during {{period}}.",
 "key_points": ["The wettest day was {{wettest_day_date}}, with {{wettest_day}}.",
                "Compared with normal, the total was {{vs_normal}}.",
                "It was {{vs_normal_rank}}."],
 "summary": "Over {{period}}, {{place}} received {{answer}} of rain, {{vs_normal}}. The single wettest day, {{wettest_day_date}}, brought {{wettest_day}}."}"""

_WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "key_points": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["headline", "key_points", "summary"],
}


def _ollama_json(
    base_url: str,
    model: str,
    system: str,
    payload: dict[str, Any],
    schema: dict[str, Any],
    *,
    num_predict: int,
    timeout_s: float,
    transport: httpx.BaseTransport | None,
    api_key: str | None = None,
) -> dict[str, Any] | None:
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "keep_alive": -1,
        "format": schema,
        "options": {"temperature": 0, "num_predict": num_predict},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, indent=1)},
        ],
    }
    try:
        # InsecureModelURL is a ValueError: refused like any other failure.
        headers = auth_headers(base_url, api_key)
        with httpx.Client(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_s, connect=3.0),
            transport=transport,
            headers=headers,
        ) as client:
            response = client.post("/api/chat", json=body)
            response.raise_for_status()
            content = json.loads(response.json()["message"]["content"])
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None
    return content if isinstance(content, dict) else None


@dataclass(frozen=True, slots=True)
class _OllamaReportModel:
    base_url: str
    model: str
    timeout_s: float
    transport: httpx.BaseTransport | None = None
    name: str = field(default="")
    api_key: str | None = field(default=None, repr=False)

    def plan(self, brief: dict[str, Any]) -> list[str] | None:
        names = [option["name"] for option in brief["options"]]
        schema = {
            "type": "object",
            "properties": {
                "analyses": {"type": "array", "items": {"type": "string", "enum": names}}
            },
            "required": ["analyses"],
        }
        reply = _ollama_json(
            self.base_url,
            self.model,
            PLAN_PROMPT.format(min_extras=MIN_EXTRAS, max_extras=MAX_EXTRAS),
            brief,
            schema,
            num_predict=60,
            timeout_s=self.timeout_s,
            transport=self.transport,
            api_key=self.api_key,
        )
        chosen = (reply or {}).get("analyses")
        return (
            [name for name in chosen if isinstance(name, str)] if isinstance(chosen, list) else None
        )

    def write(self, brief: dict[str, Any]) -> dict[str, Any] | None:
        return _ollama_json(
            self.base_url,
            self.model,
            WRITE_PROMPT,
            brief,
            _WRITE_SCHEMA,
            num_predict=450,
            timeout_s=self.timeout_s,
            transport=self.transport,
            api_key=self.api_key,
        )


def ollama_report_model(
    base_url: str,
    model: str,
    *,
    timeout_s: float = 120.0,
    transport: httpx.BaseTransport | None = None,
    api_key: str | None = None,
) -> ReportModel:
    """A :class:`ReportModel` backed by an Ollama server (ADR 0007's runtime settings):
    the local one, or the project's own remote one with its token (ADR 0041)."""
    return _OllamaReportModel(base_url, model, timeout_s, transport, name=model, api_key=api_key)


# --- the entry point -------------------------------------------------------------------------


def _choose(
    planned: list[str] | None, offered: dict[str, Option], family: str
) -> tuple[list[str], str]:
    """The model's choice, restricted to what was offered and topped up to
    :data:`MIN_EXTRAS` from the default order; and who chose."""
    chosen = [name for name in dict.fromkeys(planned or []) if name in offered][:MAX_EXTRAS]
    by = "ai" if chosen else "default"
    for name in _DEFAULT_PLAN[family]:
        if len(chosen) >= min(MIN_EXTRAS, len(offered)):
            break
        if name in offered and name not in chosen:
            chosen.append(name)
            by = "ai+default" if by == "ai" else by
    return chosen, by


def build_report(
    question: str,
    spec: QuerySpec,
    caveat_codes: tuple[str, ...],
    answer: Answer,
    model: ReportModel,
) -> dict[str, Any] | None:
    """An AI-written report around ``answer``, or ``None`` if none passed the checks.

    ``answer`` must be the ``ok`` answer :func:`compose` already produced for
    ``spec``; the caller shows it beneath the report unchanged either way.
    """
    if not answer.ok:
        return None
    family = _family(spec.variable)
    offered = {option.name: option for option in options_for(spec)}
    variable = answer.chart_meta.get("variable_label", spec.variable.value)
    place = answer.map_data.get("label", spec.region.name)
    period = _span(spec.period.start, spec.period.end)

    # 1. Plan.
    planned = model.plan(
        {
            "question": question,
            "read_as": {"variable": variable, "place": place, "period": period.display},
            "options": [{"name": o.name, "what": o.purpose} for o in offered.values()],
        }
    )
    chosen, planned_by = _choose(planned, offered, family)

    # 2. Compute.
    computed = [_main(spec, answer)]
    unavailable: list[Unavailable] = []
    for name in chosen:
        result = _extra(offered[name], spec, caveat_codes)
        (unavailable if isinstance(result, Unavailable) else computed).append(result)
    slots: dict[str, Slot] = {}
    for item in computed:
        slots.update(item.slots)
    slots["place"] = Slot("the district or state", Phrase(place, place), is_figure=False)
    slots["period"] = Slot("the period asked about", period, is_figure=False)

    # 3. Write.
    written = model.write(
        {
            "question": question,
            "slots": [
                {"slot": "{{" + name + "}}", "stands_for": slot.meaning}
                for name, slot in slots.items()
            ],
        }
    )
    if not isinstance(written, dict):
        return None

    # 4. Check and fill.
    headline, dropped = clean_text(written.get("headline"), slots)
    if "{{answer}}" not in headline:
        dropped += bool(headline)
        headline = ""
    points: list[str] = []
    raw_points = written.get("key_points")
    for raw in raw_points if isinstance(raw_points, list) else []:
        point, n = clean_text(raw, slots)
        dropped += n
        if point and point not in points:
            points.append(point)
    summary, n = clean_text(written.get("summary"), slots)
    dropped += n
    headline_by = "ai"
    if not headline:
        # Every headline the model wrote failed a check: the app writes one.
        headline_by = "app"
        if spec.operation is Operation.TIMESERIES:
            headline = "Daily " + variable + " in {{place}}, {{period}}: {{answer}} with data."
        else:
            headline = (
                variable[:1].upper() + variable[1:] + " in {{place}}, {{period}}: {{answer}}."
            )

    texts = [text for text in (headline, *points, summary) if text]
    audit = " ".join(_fill(text, slots, "audit") for text in texts)
    for item in computed:  # the figures table is shown too: guard it alike
        audit += f" {item.label}: {item.row.audit}."

    from earth_agent.agent.guard import check_number_provenance

    every_answer = [a for item in computed for a in item.answers]
    if not check_number_provenance(replace(_merge(every_answer), prose=audit)).ok:
        return None

    return {
        "model": model.name,
        "headline": _fill(headline, slots, "display"),
        "headline_by": headline_by,
        "key_points": [_fill(point, slots, "display") for point in points],
        "summary": _fill(summary, slots, "display"),
        "figures": [{"label": item.label, "value": item.row.display} for item in computed],
        "unavailable": [{"label": u.label, "reason": u.reason} for u in unavailable],
        "analyses": chosen,
        "planned_by": planned_by,
        "sentences_dropped": dropped,
    }
