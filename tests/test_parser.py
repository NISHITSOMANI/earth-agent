"""Tests for the deterministic parser (task P3-03): the real production planner.

Three kinds of evidence, deliberately kept separate:

* every ANSWERABLE gold question must parse to exactly the ``QuerySpec`` the
  gold file itself specifies - this is the actual acceptance test;
* every REFUSAL gold question must either fail parsing with the matching
  out-of-scope code, or parse successfully carrying what the (future)
  refusal engine needs - never silently resolve to something plausible-but-
  wrong, which is the one failure mode worth testing hardest for;
* a synthetic, held-out coverage set built by crossing templates with real
  names drawn from the committed gazetteer, so the coverage number is not
  self-selected from questions the parser happens to already handle.
"""

from __future__ import annotations

import datetime as dt
import itertools
import random

import pytest

from earth_agent.agent.parser import (
    CODE_DATE_NOT_FOUND,
    CODE_REGION_NOT_FOUND,
    CODE_RUN_POLICY_UNSUPPORTED,
    CODE_VARIABLE_NOT_FOUND,
    CODE_VARIABLE_OUT_OF_SCOPE,
    near_miss_variable_word,
    parse_question,
)
from earth_agent.agent.schema import BASELINE_NONE
from earth_agent.data.boundaries import get_district_index
from earth_agent.engine.spec import Operation, RegionType, Variable
from earth_agent.golden import DEFAULT_GOLD_PATH, load_gold_items

# --- gold set: answerable --------------------------------------------------------


def _answerable_items() -> list[dict]:
    return [item for item in load_gold_items(DEFAULT_GOLD_PATH) if item["kind"] == "answerable"]


@pytest.mark.parametrize("item", _answerable_items(), ids=lambda item: item["id"])
def test_every_answerable_gold_question_parses_to_its_own_spec(item: dict) -> None:
    result = parse_question(item["question"])
    assert result.ok, f"{item['id']}: {result.errors}"

    spec = item["spec"]
    query = result.query
    assert query.variable.value == spec["variable"], item["id"]
    assert query.region.lower() == spec["region"].lower(), item["id"]
    assert query.region_type.value == spec["region_type"], item["id"]
    assert query.start_date.isoformat() == spec["start_date"], item["id"]
    assert query.end_date.isoformat() == spec["end_date"], item["id"]
    assert query.operation.value == spec["operation"], item["id"]

    expected_baseline = spec.get("baseline", BASELINE_NONE)
    assert query.baseline == expected_baseline, item["id"]

    # The gold spec itself converts cleanly, so the parser's output must too -
    # the same assertion the refusal/compute layer will depend on.
    query.to_spec()


# --- gold set: refusals -----------------------------------------------------------

#: Expected outcome per refusal item. ``True`` means it must parse to a well-
#: formed Query carrying what the refusal engine (P3-04) needs; a code string
#: means parsing itself must fail, with that stable reason.
#:
#: R05 and R08 are not parser-stage decisions in the sense R02/R03 are - the
#: parser does not decide "before record start" or "wrong run" the way it
#: decides "air quality is not a variable we have" - but both still come back
#: as a structured failure rather than a successful Query, for reasons
#: specific to each and recorded where they are asserted below:
#: R05 because :class:`~earth_agent.agent.schema.Query`'s own validator
#: (built in P0-07, unmodified here) already rejects a pre-record period by
#: construction - the refusal reason is recovered from its error message
#: rather than invented twice; R08 because the wire format has no field at
#: all for "Final run requested", so translating the word away would be a
#: silent substitution (see ``CODE_RUN_POLICY_UNSUPPORTED``'s docstring).
_REFUSAL_PARSES = {
    "R01": True,  # sub-grid point - parses as a point region
    "R02": CODE_VARIABLE_OUT_OF_SCOPE,  # air quality - out of scope
    "R03": CODE_VARIABLE_OUT_OF_SCOPE,  # soil moisture - out of scope
    "R04": True,  # future date - must parse to a future period
    "R05": "before_record_start",  # Query itself rejects a pre-1998 period
    "R06": True,  # boundary changed - must parse to a normal-looking district query
    "R07": True,  # coordinate point - must parse as a point region
    "R08": CODE_RUN_POLICY_UNSUPPORTED,  # "Final run" has no wire field to carry it
}


def _refusal_items() -> list[dict]:
    return [item for item in load_gold_items(DEFAULT_GOLD_PATH) if item["kind"] == "refusal"]


@pytest.mark.parametrize("item", _refusal_items(), ids=lambda item: item["id"])
def test_every_refusal_gold_question_behaves_as_scoped(item: dict) -> None:
    result = parse_question(item["question"])
    expected = _REFUSAL_PARSES[item["id"]]
    if expected is True:
        assert result.ok, f"{item['id']}: {result.errors}"
    else:
        assert not result.ok, f"{item['id']} should have failed to parse but produced a query"
        assert expected in result.codes, f"{item['id']}: got {result.codes}"


def test_r01_sub_grid_farm_resolves_to_a_point_near_warangal() -> None:
    result = parse_question("What was the rainfall on my two-acre farm near Warangal last monsoon?")
    assert result.ok
    assert result.query.region_type is RegionType.POINT
    assert result.query.region == "Warangal"


def test_r04_next_week_is_a_future_period() -> None:
    today = dt.date(2026, 12, 17)
    result = parse_question("How much rain will Mumbai get next week?", today=today)
    assert result.ok
    assert result.query.start_date > today
    assert result.query.end_date > today


def test_r05_before_record_start_fails_with_the_engine_s_own_reason() -> None:
    """Query's own validator (P0-07) already runs ``to_spec()``'s rules, so a
    pre-1998 period is rejected at Query construction, not silently carried
    through as a plausible-looking query. The reason code survives anyway,
    recovered from the error message, which is what the refusal engine needs."""
    result = parse_question("What was the rainfall in Pune during the 1975 monsoon?")
    assert not result.ok
    assert "before_record_start" in result.codes


def test_r08_final_run_request_is_refused_at_translation() -> None:
    result = parse_question(
        "Give me the gauge-calibrated Final-run rainfall for Chennai in October 2026."
    )
    assert not result.ok
    assert result.codes == (CODE_RUN_POLICY_UNSUPPORTED,)


def test_r07_coordinate_pair_is_a_point_region() -> None:
    result = parse_question("What was the average temperature at 19.0760 N, 72.8777 E yesterday?")
    assert result.ok
    assert result.query.region_type is RegionType.POINT
    assert "19.0760" in result.query.region


# --- unit tests: each sub-responsibility --------------------------------------


@pytest.mark.parametrize(
    ("phrase", "variable"),
    [
        ("How much rain fell in Surat?", Variable.PRECIPITATION),
        ("Total rainfall in Pune.", Variable.PRECIPITATION),
        ("average temperature in Pune in May 2023", Variable.TEMPERATURE_MEAN),
        ("how hot did Pune get in May 2023", Variable.TEMPERATURE_MAX),
        ("minimum temperature in Pune in May 2023", Variable.TEMPERATURE_MIN),
    ],
)
def test_variable_keywords(phrase: str, variable: Variable) -> None:
    result = parse_question(phrase + " in 2020")
    assert result.ok, result.errors
    assert result.query.variable is variable


@pytest.mark.parametrize("phrase", ["air quality in Pune in 2020", "soil moisture in Pune in 2020"])
def test_out_of_scope_variables_fail_with_the_right_code(phrase: str) -> None:
    result = parse_question(phrase)
    assert not result.ok
    assert result.codes == (CODE_VARIABLE_OUT_OF_SCOPE,)


@pytest.mark.parametrize(
    ("phrase", "variable"),
    [
        ("monsoon rains in Pune in 2023", Variable.PRECIPITATION),
        ("temperatures in Pune in May 2023", Variable.TEMPERATURE_MEAN),
        ("hottest day in Nagpur in May 2024", Variable.TEMPERATURE_MAX),
        ("coldest day in Shimla in January 2023", Variable.TEMPERATURE_MIN),
    ],
)
def test_ordinary_inflections_name_the_variable(phrase: str, variable: Variable) -> None:
    """Found by hand-testing the web app: "rains" and "temperatures" were
    refused as "not something this tool measures", because ``\\b`` matching
    of "rain" does not reach "rains"."""
    result = parse_question(phrase)
    assert result.ok, result.errors
    assert result.query.variable is variable


@pytest.mark.parametrize(
    "phrase",
    [
        "what was average railfall in assam",  # the question that found this
        "what is the weather in Pune in 2023",
        "rainy days in Pune in 2023",  # a count of days: not an operation we have
        "rainbow in Pune in 2023",
    ],
)
def test_naming_no_variable_is_not_called_out_of_scope(phrase: str) -> None:
    """A typo or a bare "weather" names no variable at all; telling the user
    "we do not measure that" would be wrong. Out of scope is kept for a named
    variable we know we do not carry."""
    result = parse_question(phrase)
    assert not result.ok
    assert result.codes == (CODE_VARIABLE_NOT_FOUND,)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("average railfall in assam", ("railfall", "rainfall")),
        ("rainfal in pune", ("rainfal", "rainfall")),
        ("temprature in pune", ("temprature", "temperature")),
        ("precipitaion in pune", ("precipitaion", "precipitation")),
        ("train delays in pune", None),
        ("rainbow in pune", None),
        ("what is the weather in pune", None),
    ],
)
def test_near_miss_variable_word(question: str, expected: tuple[str, str] | None) -> None:
    assert near_miss_variable_word(question) == expected


def test_a_misspelt_variable_is_never_answered_as_the_corrected_one() -> None:
    result = parse_question("total railfall in Pune in 2023")
    assert not result.ok
    assert "'railfall' looks like 'rainfall'" in result.errors[0]


def test_keyword_matching_is_word_bounded_not_substring() -> None:
    """Found by the P3-03 adversarial review: plain ``"hot" in lower`` matched
    inside "hotel", misclassifying a rainfall question as temperature."""
    result = parse_question("How much rain fell near my hotel in Pune in 2020?")
    assert result.ok, result.errors
    assert result.query.variable is Variable.PRECIPITATION


def test_out_of_scope_phrase_matching_is_also_word_bounded() -> None:
    """ "wind" must not match inside an unrelated word containing it."""
    result = parse_question("What was the rainfall in Windhampet in 2020?")
    # "Windhampet" is not a real place, so this fails on region, not on a
    # phantom "wind" (out-of-scope) match - which is exactly the point: the
    # out-of-scope lexicon must not fire on a substring of another word.
    assert result.codes != (CODE_VARIABLE_OUT_OF_SCOPE,)


def test_season_math_monsoon() -> None:
    result = parse_question("Rainfall in Pune during the 2021 monsoon.")
    assert result.ok
    assert result.query.start_date == dt.date(2021, 6, 1)
    assert result.query.end_date == dt.date(2021, 9, 30)


def test_season_math_rabi_crosses_the_year_boundary() -> None:
    result = parse_question("How much rain fell in Pune in the 2020 rabi season?")
    assert result.ok
    assert result.query.start_date == dt.date(2020, 10, 1)
    assert result.query.end_date == dt.date(2021, 3, 31)


def test_last_rabi_in_january_means_the_season_that_already_ended() -> None:
    """Found by the P3-03 adversarial review: with today inside Jan-Mar, "last
    rabi" with no year named must not return the rabi instance still in
    progress (the one that started the previous October and ends this
    March) - it must return the one before that, which has actually ended."""
    today = dt.date(2026, 2, 15)
    result = parse_question("How much rain fell in Pune in the last rabi season?", today=today)
    assert result.ok, result.errors
    # rabi(2024): 2024-10-01 to 2025-03-31 - ended before today.
    # rabi(2025): 2025-10-01 to 2026-03-31 - still running on 2026-02-15.
    assert result.query.start_date == dt.date(2024, 10, 1)
    assert result.query.end_date == dt.date(2025, 3, 31)


@pytest.mark.parametrize(
    "phrase",
    [
        "higher than the average",
        "lower than average",
        "much warmer than normal",
        "cooler than usual",
    ],
)
def test_comparative_anomaly_phrasings_are_recognised(phrase: str) -> None:
    """Found by the P3-03 adversarial review: these comparative phrasings had
    no entry in _ANOMALY_WORDS and silently fell through to Operation.MEAN."""
    result = parse_question(f"Was the temperature in Pune in 2021 {phrase}?")
    assert result.ok, result.errors
    assert result.query.operation is Operation.ANOMALY


@pytest.mark.parametrize(
    ("phrase", "query_year", "expected_first", "expected_last"),
    [
        ("compared with the 10-year average", 2024, 2014, 2023),
        ("compared with the previous 20 years", 2021, 2001, 2020),
        ("compared with the previous 5 years", 2010, 2005, 2009),
    ],
)
def test_trailing_baseline_year_arithmetic(
    phrase: str, query_year: int, expected_first: int, expected_last: int
) -> None:
    question = f"Rainfall in Pune in {query_year} {phrase}."
    result = parse_question(question)
    assert result.ok, result.errors
    assert result.query.operation is Operation.ANOMALY
    assert result.query.baseline == f"{expected_first}-{expected_last}"


def test_bare_normal_falls_back_to_the_reference_baseline() -> None:
    result = parse_question("Was rainfall in Pune in 2021 wetter or drier than normal?")
    assert result.ok
    assert result.query.baseline == "2001-2020"


def test_ambiguous_district_name_is_passed_through_not_guessed() -> None:
    """Aurangabad exists in two states; the parser must not pick one - it
    passes the literal name through, and the resolver is what raises the
    clarification (ADR 0017), not this module."""
    from earth_agent.engine.regions import Status, resolve_region
    from earth_agent.engine.spec import Region

    result = parse_question("How much rain fell in Aurangabad in 2021?")
    assert result.ok
    assert result.query.region.lower() == "aurangabad"
    assert result.query.region_type is RegionType.DISTRICT

    resolution = resolve_region(Region(name=result.query.region, type=result.query.region_type))
    assert resolution.status is Status.AMBIGUOUS


def test_region_not_found_is_reported_never_guessed() -> None:
    result = parse_question("How much rain fell in Notarealplace in 2021?")
    assert not result.ok
    assert result.codes == (CODE_REGION_NOT_FOUND,)


def test_no_date_found_is_reported() -> None:
    result = parse_question("How much rain fell in Pune?")
    assert not result.ok
    assert result.codes == (CODE_DATE_NOT_FOUND,)


# --- coverage: synthetic, held-out set ---------------------------------------

_TEMPLATES = [
    "How much rain fell in {region} during the {year} monsoon?",
    "What was the total rainfall in {region} in {year}?",
    "Rainfall in {region} for the whole of {year}.",
    "What was the average temperature in {region} in {month} {year}?",
    "How hot did {region} get in {month} {year}?",
    "Minimum temperature in {region} in {month} {year}?",
    "Was the {year} monsoon in {region} wetter or drier than the 10-year average?",
    "Daily rainfall in {region} through {month} {year}.",
    "Average daily rainfall in {region} over the {year} monsoon.",
    "How much rain did {region} get during the {year} rabi season?",
]
_MONTHS_FOR_COVERAGE = ["January", "May", "June", "September", "November"]
_MIN_COVERAGE = 0.90


def _held_out_questions(sample_size: int = 40, seed: int = 20261217) -> list[str]:
    index = get_district_index()
    names = sorted({d.current_name or d.name for d in index.answerable})
    rng = random.Random(seed)
    sampled = rng.sample(names, min(sample_size, len(names)))
    years = [2015, 2018, 2020, 2022]
    questions = []
    for template, region, year in itertools.islice(
        zip(itertools.cycle(_TEMPLATES), itertools.cycle(sampled), itertools.cycle(years)),
        len(_TEMPLATES) * len(sampled),
    ):
        month = _MONTHS_FOR_COVERAGE[hash((template, region)) % len(_MONTHS_FOR_COVERAGE)]
        questions.append(template.format(region=region, year=year, month=month))
    return questions


def test_coverage_on_a_synthetic_held_out_set_meets_the_bar() -> None:
    questions = _held_out_questions()
    assert len(questions) >= 200, "the held-out set should be large enough to mean something"
    results = [parse_question(q) for q in questions]
    n_ok = sum(1 for r in results if r.ok)
    coverage = n_ok / len(results)
    failures = [(q, r.codes) for q, r in zip(questions, results, strict=False) if not r.ok]
    assert coverage >= _MIN_COVERAGE, (
        f"coverage {coverage:.1%} on {len(results)} synthetic questions is below the "
        f"{_MIN_COVERAGE:.0%} bar; first failures: {failures[:5]}"
    )
