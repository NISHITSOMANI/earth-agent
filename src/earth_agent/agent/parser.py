"""Deterministic parser: a plain-English question in, a :class:`Query` out (task P3-03).

**This is the production planner, not a fallback.** ADR 0007 measured
``qwen3.5:2b-q4_K_M`` - the licence-clean model Phase 0 selected - at 50% exact-match
accuracy on all seven planner fields, failing hardest on ``operation`` and
``baseline``: exactly the two fields that are pure arithmetic ("the N-year average
ends the year before the query year") rather than language understanding. ADR 0008
then found that no free hosting tier can run Ollama at all, and Ollama Cloud does
not support structured output. Put together, the model cannot be the primary
planner for either reliability or hosting reasons, so the rules below - not an LLM
call of any kind - are what answers a real question in production. A model, where
one runs at all, is a development aid for phrasings these rules miss.

Three things follow from "arithmetic, not language":

1. **Region names are matched, never guessed.** Every candidate span in the
   question is checked against the real, committed gazetteer -
   :func:`~earth_agent.data.boundaries.get_district_index` and the state name
   table - through the same lookup the resolver itself uses. A span that matches
   nothing is reported as :data:`CODE_REGION_NOT_FOUND`, never invented, which is
   the same promise :mod:`earth_agent.engine.regions` makes about *resolving* a
   name (ADR 0017) extended to *finding* one in a sentence.
2. **Season and baseline years are computed, not pattern-matched against
   examples.** "The 10-year average" for a query starting in 2024 is
   mechanically 2014-2023; there is no way for this module to get that wrong
   the way the model did four times in 22 questions, because there is no
   judgement call involved at all - see :func:`_trailing_baseline`.
3. **Ambiguity is surfaced, not resolved here.** A name that matches more than
   one real place (Aurangabad, Pratapgarh, ...) is not disambiguated by this
   module; the literal name text is passed through to :class:`Query`, and
   :mod:`earth_agent.engine.regions` raises the actual clarification when the
   spec is later resolved. Deciding between two real places from a bare string
   is exactly the kind of judgement call ADR 0010 reserves for a human-in-the-
   loop interrupt (P3-09), not for either the model or this parser.

**What this module deliberately does not do: decide whether a question should
be refused.** A coordinate pair, a point too fine for any registered grid, a
future date, a pre-record date - all of these *parse* successfully into a
well-formed :class:`Query` that carries exactly the information needed to
refuse it correctly, because refusing is the refusal engine's job (P3-04), not
the translation layer's. The one case parsing itself reports a failure for is a
variable genuinely outside the lexicon this module knows (air quality, soil
moisture, ...): there is no :class:`~earth_agent.engine.spec.Variable` member
for that, so there is nothing to carry forward, and that is the sole
occasion a plain-English question fails to become a :class:`Query` at all.
"""

from __future__ import annotations

import calendar
import datetime as dt
import difflib
import re
from dataclasses import dataclass

import pydantic

from earth_agent.agent.schema import BASELINE_NONE, Query
from earth_agent.data.boundaries import get_district_index
from earth_agent.engine.regions import load_state_names, state_key
from earth_agent.engine.spec import DEFAULT_BASELINE_YEARS, Operation, RegionType, Variable

__all__ = [
    "CODE_COMPARISON_NOT_UNDERSTOOD",
    "CODE_DATE_NOT_FOUND",
    "CODE_QUERY_INVALID",
    "CODE_REGION_NOT_FOUND",
    "CODE_RUN_POLICY_UNSUPPORTED",
    "CODE_VARIABLE_NOT_FOUND",
    "CODE_VARIABLE_OUT_OF_SCOPE",
    "OUT_OF_SCOPE_VARIABLES",
    "ParseResult",
    "near_miss_variable_word",
    "parse_question",
]

CODE_VARIABLE_OUT_OF_SCOPE = "variable_out_of_scope"
#: The question names no variable at all - neither one this product carries
#: nor one :data:`OUT_OF_SCOPE_VARIABLES` knows it does not. Kept apart from
#: :data:`CODE_VARIABLE_OUT_OF_SCOPE` because the two need different replies:
#: "we do not measure air quality" is wrong for a typo ("railfall") or a bare
#: "weather", where the honest reply is "we could not find rainfall or
#: temperature in your question".
CODE_VARIABLE_NOT_FOUND = "variable_not_found"
CODE_REGION_NOT_FOUND = "region_not_found"
CODE_DATE_NOT_FOUND = "date_not_found"
CODE_QUERY_INVALID = "query_invalid"
#: Asked for a named *run* (ADR 0005's Final vs Late) in English - "gauge-
#: calibrated", "Final-run" - which the planner's wire format
#: (:class:`~earth_agent.agent.schema.Query`) has no field for at all (P0-07
#: never added one). Silently dropping the word and answering from the
#: default run would hand back a Late-run number the user asked to be told is
#: Final-run, with no way to tell the two apart - a silent substitution of
#: exactly the kind this product exists to refuse. So this module declines to
#: translate the request rather than mistranslate it; extending the wire
#: format to carry a run policy is future work tracked in the ADR, not done
#: here (schema.py is explicitly out of this task's scope).
CODE_RUN_POLICY_UNSUPPORTED = "run_policy_unsupported"
#: The question compares with something, and what it compares with is neither
#: a period the rules can read nor a normal. Before this code existed such a
#: question was answered without its comparison ("drier than the previous 10
#: years" got a plain total; "2025 compared to 2020" got 2025 against the
#: 2001-2020 normal) - a different question, answered silently.
CODE_COMPARISON_NOT_UNDERSTOOD = "comparison_not_understood"

#: ``[code] message`` is exactly how :mod:`earth_agent.engine.spec` formats a
#: :class:`~earth_agent.engine.spec.Problem` (see ``Problem.__str__``), and
#: :class:`~earth_agent.agent.schema.Query` folds every non-passthrough
#: problem's string into the ``ValueError`` it raises. Recovering the codes
#: from the resulting :class:`pydantic.ValidationError` message - rather than
#: reporting only a generic "invalid" - is what lets a refusal reached this
#: way still carry a stable reason the refusal engine (P3-04) can act on.
_PROBLEM_CODE_RE = re.compile(r"\[([a-z_]+)\]")

_FINAL_RUN_WORDS = ("final-run", "final run", "gauge-calibrated", "gauge calibrated")

#: Lexicon of variables this module recognises as named but not carried by any
#: registered product (ADR 0008: rainfall and temperature only, in v1). Kept
#: short and honest on purpose - this module's job is to recognise the gold
#: set's own out-of-scope examples, not to anticipate every variable a user
#: might ever name. A word outside both this list and the in-scope lexicon
#: below fails on :data:`CODE_REGION_NOT_FOUND`/other grounds first, or simply
#: :data:`CODE_VARIABLE_OUT_OF_SCOPE` with a generic reason - never silently
#: becomes rainfall or temperature.
OUT_OF_SCOPE_VARIABLES: frozenset[str] = frozenset(
    {
        "air quality",
        "aqi",
        "pollution",
        "pm2.5",
        "pm 2.5",
        "soil moisture",
        "humidity",
        "wind",
        "wind speed",
        "drought index",
        "groundwater",
        "crop yield",
    }
)

# --- vocabulary ----------------------------------------------------------------

#: Inflections are listed, not stemmed: ``\b`` word matching means "rain" does
#: not match "rains", and a stemmer would also turn "rainbow" into rain.
#: "rainy" is deliberately absent: "rainy days" asks for a count of days, an
#: operation this product does not have, and answering it with a rainfall
#: total would answer a different question.
_PRECIP_WORDS = (
    "rain",
    "rains",
    "rainfall",
    "rainfalls",
    "precipitation",
    "precip",
    "wetter",
    "drier",
    "wettest",
    "driest",
)
_TEMP_WORDS = (
    "temperature",
    "temperatures",
    "heat",
    "hot",
    "hotter",
    "hottest",
    "cold",
    "colder",
    "coldest",
    "warm",
    "warmer",
    "warmest",
    "cool",
    "cooler",
    "coolest",
)
#: Words a misspelling is compared against (:func:`near_miss_variable_word`).
#: Only the long, unambiguous names: a short word like "rain" sits one letter
#: from "train" and "Rajn", so a near miss of it means nothing.
_NEAR_MISS_TARGETS = ("rainfall", "precipitation", "temperature")
_NEAR_MISS_CUTOFF = 0.8
_MAX_WORDS = ("hottest", "warmest", "maximum", "how hot")
_MIN_WORDS = ("coldest", "coolest", "minimum", "how cold")
_MEAN_WORDS = ("average", "mean")
_TOTAL_WORDS = ("total", "how much")
_TIMESERIES_WORDS = ("trend", "over time", "day by day", "daily")
_ANOMALY_WORDS = (
    "compared with",
    "compared to",
    "wetter or drier",
    "drier or wetter",
    "than normal",
    "than the normal",
    "than usual",
    "average year",
    "normal for",
    "the normal",
)
#: "Higher/lower/warmer/... than (the) average/normal/usual" - a comparative
#: phrasing that :data:`_ANOMALY_WORDS`' fixed phrases do not cover, found by
#: the P3-03 adversarial review (see the ADR). A regex, not more fixed
#: phrases, because "than" and "the" are optional and the gap between the two
#: halves varies ("much higher than the seasonal average").
_ANOMALY_COMPARATIVE_RE = re.compile(
    r"\b(higher|lower|warmer|cooler|hotter|colder|wetter|drier)\b"
    r"(?:\s+\w+){0,3}\s+than\b(?:\s+\w+){0,2}\s+\b(average|normal|usual)\b",
    re.IGNORECASE,
)

_SEASON_MONSOON_WORDS = ("monsoon", "kharif")
_SEASON_RABI_WORDS = ("rabi",)

_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}

_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_ISO_RANGE_RE = re.compile(
    r"\b(\d{4})-(\d{2})-(\d{2})\b\s*(?:to|-|through|until)\s*\b(\d{4})-(\d{2})-(\d{2})\b"
)
_MONTH_YEAR_RE = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+((?:19|20)\d{2})\b", re.IGNORECASE)
_PREVIOUS_YEARS_RE = re.compile(r"\b(?:previous|last|past)\s+(\d{1,3})\s+years?\b", re.IGNORECASE)
_TRAILING_YEARS_RE = re.compile(r"\b(\d{1,3})[- ]year(?:s)?\b", re.IGNORECASE)
_COORD_RE = re.compile(
    r"(-?\d{1,3}(?:\.\d+)?)\s*°?\s*([NS])\s*,?\s*(-?\d{1,3}(?:\.\d+)?)\s*°?\s*([EW])",
    re.IGNORECASE,
)
_POINT_CUE_RE = re.compile(
    r"\b(farm|village|hamlet|field|fields|plot|acre|acres|address|homestead|coordinates?)\b",
    re.IGNORECASE,
)

#: Words never offered as a region span on their own: calendar vocabulary,
#: generic question words. Keeps a season or month name from being tried as a
#: one-word "district" before the real season/month extraction gets to see it.
_SPAN_STOPWORDS = frozenset(_MONTHS) | {
    "monsoon",
    "kharif",
    "rabi",
    "the",
    "a",
    "an",
    "in",
    "of",
    "for",
    "at",
    "on",
    "to",
    "and",
    "during",
    "through",
    "near",
    "district",
    "state",
    "what",
    "was",
    "is",
    "did",
    "how",
    "much",
    "rain",
    "rainfall",
    "temperature",
    "average",
    "total",
}

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z.&'-]*")

#: One compiled word-boundary regex per phrase, built once and cached. Plain
#: substring containment ("hot" in "hotel") was the P3-03 adversarial
#: review's main confirmed defect: it misclassified any question naming a
#: place or word that merely *contains* a keyword. ``\b`` anchors a phrase's
#: first and last characters to real word boundaries without needing it to be
#: alphanumeric throughout, so multi-word phrases ("how much", "than normal")
#: and punctuated ones ("pm2.5") both match only as whole words.
_PHRASE_PATTERN_CACHE: dict[str, re.Pattern[str]] = {}


def _contains_phrase(text: str, phrase: str) -> bool:
    pattern = _PHRASE_PATTERN_CACHE.get(phrase)
    if pattern is None:
        pattern = re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE)
        _PHRASE_PATTERN_CACHE[phrase] = pattern
    return pattern.search(text) is not None


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(_contains_phrase(text, phrase) for phrase in phrases)


#: Longest real multi-word region name known to the gazetteer
#: ("Dadra and Nagar Haveli and Daman and Diu") plus a little slack.
_MAX_SPAN_WORDS = 8


# --- result -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParseResult:
    """One parsing attempt. Never raised for a question this module cannot
    translate - :func:`parse_question` reports instead, the same contract
    :class:`~earth_agent.agent.planner.PlanResult` keeps for the model path."""

    query: Query | None
    errors: tuple[str, ...] = ()
    codes: tuple[str, ...] = ()
    #: Set when the question compares its period with another one ("July 2026
    #: compared to July 2022", "was 2023 wetter than 2022"): that other
    #: period's first and last day. ``query`` then describes the first period
    #: only, with a plain (non-anomaly) operation.
    compare_period: tuple[dt.date, dt.date] | None = None

    @property
    def ok(self) -> bool:
        return self.query is not None


def _fail(code: str, message: str) -> ParseResult:
    return ParseResult(None, (message,), (code,))


# --- variable -------------------------------------------------------------------


def _detect_variable(lower: str) -> tuple[Variable, str] | None:
    """The variable and the matched out-of-scope phrase, or ``None`` for out of scope."""
    if _out_of_scope_phrase(lower) is not None:
        return None
    if _contains_any(lower, _TEMP_WORDS):
        if _contains_any(lower, _MAX_WORDS):
            return Variable.TEMPERATURE_MAX, ""
        if _contains_any(lower, _MIN_WORDS):
            return Variable.TEMPERATURE_MIN, ""
        return Variable.TEMPERATURE_MEAN, ""
    if _contains_any(lower, _PRECIP_WORDS):
        return Variable.PRECIPITATION, ""
    return None


def near_miss_variable_word(lower: str) -> tuple[str, str] | None:
    """``(written, meant)`` when a word looks like a misspelt variable name.

    "railfall" -> ("railfall", "rainfall"). Used only to word a refusal's
    "did you mean"; the question is never answered as if the user had written
    the corrected word, for the same reason a near-miss place name is not
    (ADR 0023): a guess would answer a question nobody asked.
    """
    for word in _WORD_RE.findall(lower):
        if len(word) < 5:
            continue
        close = difflib.get_close_matches(word, _NEAR_MISS_TARGETS, n=1, cutoff=_NEAR_MISS_CUTOFF)
        if close:
            return word, close[0]
    return None


def _out_of_scope_phrase(lower: str) -> str | None:
    for phrase in OUT_OF_SCOPE_VARIABLES:
        if _contains_phrase(lower, phrase):
            return phrase
    return None


# --- region --------------------------------------------------------------------


def _state_lookup() -> dict[str, str]:
    """``state_key(spelling) -> display name``, built once per process from the
    committed state table - never a second, hand-maintained list of states."""
    states, by_key = load_state_names()
    display = {s.file: s.name for s in states}
    return {key: display[file_state] for key, file_state in by_key.items()}


_STATE_DISPLAY_BY_KEY: dict[str, str] | None = None


def _states() -> dict[str, str]:
    global _STATE_DISPLAY_BY_KEY
    if _STATE_DISPLAY_BY_KEY is None:
        _STATE_DISPLAY_BY_KEY = _state_lookup()
    return _STATE_DISPLAY_BY_KEY


def _match_span(words: list[str]) -> tuple[RegionType, str] | None:
    """Is ``words`` (joined) a real district or state, per the committed gazetteer?

    Checked against :func:`~earth_agent.data.boundaries.get_district_index` and
    the state name table directly - the same two tables
    :class:`~earth_agent.engine.regions.RegionResolver` is built from - so this
    module cannot drift from what the resolver would actually accept.
    """
    text = " ".join(words)
    if len(text) < 3 or text.lower() in _SPAN_STOPWORDS:
        return None
    index = get_district_index()
    matches = index.lookup(text)
    if matches:
        # Several real districts may share this exact name (Aurangabad,
        # Pratapgarh, ...); that is the resolver's clarification to raise,
        # not this module's guess to make. Any one of them names the span.
        return RegionType.DISTRICT, matches[0].name
    key = state_key(text)
    states = _states()
    if key in states:
        return RegionType.STATE, states[key]
    return None


def _longest_region_span(words: list[str]) -> tuple[RegionType, str, int, int] | None:
    """The longest real region name in ``words``, and the word range it spans.

    Tried longest-first so "Jammu and Kashmir" is not cut short at "Jammu".
    """
    n = len(words)
    for length in range(min(_MAX_SPAN_WORDS, n), 0, -1):
        for start in range(0, n - length + 1):
            span = words[start : start + length]
            found = _match_span(span)
            if found is not None:
                region_type, name = found
                return region_type, name, start, start + length
    return None


def _extract_region(question: str) -> tuple[RegionType, str] | None:
    coord = _COORD_RE.search(question)
    if coord:
        # The coordinate text itself names the point; a real place found
        # elsewhere in the sentence ("near Warangal") is not substituted for
        # it - only used when there is no coordinate to be more precise about.
        return RegionType.POINT, coord.group(0)
    words = _WORD_RE.findall(question)
    found = _longest_region_span(words)
    if found is None:
        return None
    region_type, name, _start, _end = found
    if _POINT_CUE_RE.search(question):
        return RegionType.POINT, name
    return region_type, name


# --- period ---------------------------------------------------------------------


def _month_bounds(year: int, month: int) -> tuple[dt.date, int]:
    last_day = calendar.monthrange(year, month)[1]
    return dt.date(year, month, 1), last_day


def _monsoon(year: int) -> tuple[dt.date, dt.date]:
    return dt.date(year, 6, 1), dt.date(year, 9, 30)


def _rabi(year: int) -> tuple[dt.date, dt.date]:
    return dt.date(year, 10, 1), dt.date(year + 1, 3, 31)


def _last_completed_season(today: dt.date, season_start_month: int) -> int:
    """The year whose instance of a season (starting ``season_start_month``)
    most recently ended on or before ``today``. Used for bare "last monsoon" /
    "last rabi" with no year named.

    Monsoon's instance for year Y starts and ends inside Y, so the candidate
    year is simply ``today.year``. Rabi's instance for year Y starts in Y but
    ends the following March, so when ``today`` itself falls in Jan-Mar the
    *in-progress* rabi instance is the one that started the year *before*
    ``today.year`` - starting the candidate at ``today.year`` there (as a
    first version of this function did) named the season still running, not
    the one most recently completed. Found by the P3-03 adversarial review.
    """
    if season_start_month == 6:
        year = today.year
        end = dt.date(year, 9, 30)
    else:
        year = today.year - 1
        end = dt.date(year + 1, 3, 31)
    if today <= end:
        year -= 1
    return year


def _extract_period(lower: str, today: dt.date) -> tuple[dt.date, dt.date] | None:
    iso_range = _ISO_RANGE_RE.search(lower)
    if iso_range:
        y1, m1, d1, y2, m2, d2 = (int(g) for g in iso_range.groups())
        return dt.date(y1, m1, d1), dt.date(y2, m2, d2)

    iso_single = _ISO_DATE_RE.search(lower)
    if iso_single and "to" not in lower[iso_single.end() : iso_single.end() + 10]:
        y, m, d = (int(g) for g in iso_single.groups())
        return dt.date(y, m, d), dt.date(y, m, d)

    if "yesterday" in lower:
        day = today - dt.timedelta(days=1)
        return day, day
    if "next week" in lower:
        return today + dt.timedelta(days=1), today + dt.timedelta(days=7)
    if "last week" in lower:
        return today - dt.timedelta(days=7), today - dt.timedelta(days=1)

    year_match = _YEAR_RE.search(lower)

    if _contains_any(lower, _SEASON_MONSOON_WORDS):
        year = int(year_match.group(0)) if year_match else _last_completed_season(today, 6)
        return _monsoon(year)
    if _contains_any(lower, _SEASON_RABI_WORDS):
        year = int(year_match.group(0)) if year_match else _last_completed_season(today, 10)
        return _rabi(year)

    if "last year" in lower:
        year = today.year - 1
        return dt.date(year, 1, 1), dt.date(year, 12, 31)
    if "this year" in lower:
        year = today.year
        return dt.date(year, 1, 1), dt.date(year, 12, 31)

    month_match = _MONTH_YEAR_RE.search(lower)
    if month_match:
        month = _MONTHS[month_match.group(1).lower()]
        year = int(month_match.group(2))
        start, last_day = _month_bounds(year, month)
        return start, dt.date(year, month, last_day)

    if year_match:
        year = int(year_match.group(0))
        return dt.date(year, 1, 1), dt.date(year, 12, 31)

    return None


# --- comparisons ----------------------------------------------------------------

#: A phrase that introduces what the question compares against. Text before
#: it names the period asked about; text after it, the comparison.
_COMPARE_MARKER_RE = re.compile(
    r"\b(?:compared\s+(?:to|with)|in\s+comparison\s+(?:to|with)|relative\s+to|"
    r"versus|vs\.?|against)(?=\s|$)",
    re.IGNORECASE,
)
#: "than", when a comparative word comes before it: "wetter ... than",
#: "more rain fell in 2023 than".
_COMPARATIVE_THAN_RE = re.compile(
    r"\b(?:wetter|drier|dryer|hotter|colder|warmer|cooler|higher|lower|more|less)\b"
    r"(?:\s+[\w-]+){0,6}?\s+(than)\b",
    re.IGNORECASE,
)
#: What the comparison side says when it means a normal, not a period.
_BASELINE_TARGET_RE = re.compile(
    r"\b(?:normal|usual|average|typical|norm|mean)\b|\b(?:previous|last|past)\s+\d{1,3}\s+years?\b"
    r"|\b\d{1,3}[- ]years?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _Comparison:
    left: str
    right: str


def _split_comparison(lower: str) -> _Comparison | None:
    """The text before and after the first comparison phrase, if there is one."""
    marker = _COMPARE_MARKER_RE.search(lower)
    than = _COMPARATIVE_THAN_RE.search(lower)
    candidates = []
    if marker:
        candidates.append((marker.start(), marker.end()))
    if than:
        candidates.append((than.start(1), than.end(1)))
    if not candidates:
        return None
    start, end = min(candidates)
    return _Comparison(lower[:start], lower[end:])


def _shift_to_year(period: tuple[dt.date, dt.date], year: int) -> tuple[dt.date, dt.date]:
    """The same calendar window, starting in ``year`` (29 February becomes 28th)."""

    def move(day: dt.date, to: int) -> dt.date:
        try:
            return day.replace(year=to)
        except ValueError:
            return dt.date(to, 2, 28)

    start, end = period
    return move(start, year), move(end, year + (end.year - start.year))


def _names_its_own_window(text: str) -> bool:
    """Whether ``text`` names a month, a season or exact dates - more than a bare year."""
    return bool(
        _MONTH_YEAR_RE.search(text)
        or _ISO_DATE_RE.search(text)
        or _contains_any(text, _SEASON_MONSOON_WORDS + _SEASON_RABI_WORDS)
        or any(_contains_phrase(text, month) for month in _MONTHS)
    )


def _compared_period(
    comparison: _Comparison, period: tuple[dt.date, dt.date], today: dt.date
) -> tuple[dt.date, dt.date] | None:
    """The period the comparison side names, or ``None`` if it names none.

    A bare year means "the same window in that year": "July 2026 compared to
    2022" is July 2022, "the 2023 monsoon vs 2022" is the 2022 monsoon.
    """
    right = comparison.right
    if not _names_its_own_window(right):
        years = _YEAR_RE.findall(right)
        match = _YEAR_RE.search(right)
        if match is None or len(years) != 1:
            return None
        return _shift_to_year(period, int(match.group(0)))
    return _extract_period(right, today)


# --- operation and baseline -----------------------------------------------------


def _detect_operation(lower: str, variable: Variable) -> Operation:
    if _contains_any(lower, _ANOMALY_WORDS) or _ANOMALY_COMPARATIVE_RE.search(lower):
        return Operation.ANOMALY
    if _contains_any(lower, _MAX_WORDS):
        return Operation.MAX
    if _contains_any(lower, _MIN_WORDS):
        return Operation.MIN
    if _contains_any(lower, _MEAN_WORDS):
        return Operation.MEAN
    if _contains_any(lower, _TOTAL_WORDS):
        return Operation.TOTAL
    if _contains_any(lower, _TIMESERIES_WORDS):
        return Operation.TIMESERIES
    return Operation.MEAN if variable != Variable.PRECIPITATION else Operation.TOTAL


def _trailing_baseline(lower: str, query_start_year: int) -> str | None:
    """The baseline wire string for an anomaly, or ``None`` when none is named.

    "The N-year average" and "the previous N years" are both a trailing window
    ending the year *before* the query starts - arithmetic, not a judgement
    call, which is exactly the field the model got wrong four times in 22
    (ADR 0007). Lacking an explicit N, a bare "normal"/"usual"/"average year"
    still names an anomaly, so it falls back to the product's own fixed
    reference normal rather than failing the whole question.
    """
    match = _PREVIOUS_YEARS_RE.search(lower) or _TRAILING_YEARS_RE.search(lower)
    if match:
        n_years = int(match.group(1))
        last = query_start_year - 1
        first = last - n_years + 1
        return f"{first}-{last}"
    first, last = DEFAULT_BASELINE_YEARS
    return f"{first}-{last}"


# --- entry point -----------------------------------------------------------------


def parse_question(question: str, today: dt.date | None = None) -> ParseResult:
    """Translate ``question`` into a :class:`Query` by rule alone.

    ``today`` anchors relative terms ("yesterday", "next week", "last
    monsoon") and defaults to the real current date; tests pass a fixed value
    so results do not change with the calendar.
    """
    today = today or dt.date.today()
    lower = question.lower()

    variable_match = _detect_variable(lower)
    if variable_match is None:
        phrase = _out_of_scope_phrase(lower)
        if phrase:
            return _fail(
                CODE_VARIABLE_OUT_OF_SCOPE,
                f"the question names {phrase!r}; this product covers precipitation and "
                "temperature only",
            )
        near = near_miss_variable_word(lower)
        found = f" ({near[0]!r} looks like {near[1]!r})" if near else ""
        return _fail(
            CODE_VARIABLE_NOT_FOUND,
            f"the question does not name rainfall or temperature{found}",
        )
    variable, _ = variable_match

    if _contains_any(lower, _FINAL_RUN_WORDS):
        return _fail(
            CODE_RUN_POLICY_UNSUPPORTED,
            "the question asks for the Final (gauge-calibrated) run by name, which the "
            "planner's wire format has no field for; translating it anyway would silently "
            "answer from the default run instead",
        )

    region_match = _extract_region(question)
    if region_match is None:
        return _fail(
            CODE_REGION_NOT_FOUND,
            "no district or state name in the question matches the committed gazetteer",
        )
    region_type, region_name = region_match

    comparison = _split_comparison(lower)
    compare_period: tuple[dt.date, dt.date] | None = None
    if comparison is not None and not _BASELINE_TARGET_RE.search(comparison.right):
        # A comparison with another period, not with a normal.
        period = _extract_period(comparison.left, today)
        if period is not None:
            compare_period = _compared_period(comparison, period, today)
        if period is None or compare_period is None:
            what = comparison.right.strip(" ?.!") or "nothing"
            return _fail(
                CODE_COMPARISON_NOT_UNDERSTOOD,
                f"the question compares with {what!r}, which is neither a period the rules can "
                "read (a year, a month and year, or a season and year) nor a normal; answering "
                "without the comparison would answer a different question",
            )
        if compare_period == period:
            return _fail(
                CODE_COMPARISON_NOT_UNDERSTOOD,
                "the question compares a period with itself",
            )
        operation = _detect_operation(comparison.left, variable)
        if operation in (Operation.TIMESERIES, Operation.ANOMALY):
            return _fail(
                CODE_COMPARISON_NOT_UNDERSTOOD,
                f"a {operation.value} cannot be compared between two periods as one number; ask "
                "for the total, the average, the highest or the lowest in each",
            )
    else:
        period = _extract_period(lower, today)
        operation = _detect_operation(lower, variable)
        if comparison is not None:
            # Compared with a normal ("drier than the previous 10 years"): an
            # anomaly, whatever the rest of the wording - the comparative
            # regex alone missed this phrasing and answered a plain total.
            operation = Operation.ANOMALY
    if period is None:
        return _fail(CODE_DATE_NOT_FOUND, "no date, month, year or season found in the question")
    start, end = period

    baseline = BASELINE_NONE
    if operation is Operation.ANOMALY:
        baseline = _trailing_baseline(lower, start.year) or BASELINE_NONE

    try:
        query = Query(
            variable=variable,
            region=region_name,
            region_type=region_type,
            start_date=start,
            end_date=end,
            operation=operation,
            baseline=baseline,
        )
    except pydantic.ValidationError as error:
        codes = tuple(dict.fromkeys(_PROBLEM_CODE_RE.findall(str(error))))
        return ParseResult(None, (str(error),), codes or (CODE_QUERY_INVALID,))

    return ParseResult(query, compare_period=compare_period)
