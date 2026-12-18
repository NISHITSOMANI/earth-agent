"""Comparing two periods, comparisons the rules cannot read, and periods not over yet (ADR 0039).

Found hand-testing the web app: "rainfall in ahmedabad in 2025 compared to
2020" was answered against the 2001-2020 *normal*, and "drier than the
previous 10 years" got a plain total - both a different question, answered
without saying so. And "rainfall in ahmedabad in 2026", asked in December
2026, was refused with no way forward.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from earth_agent.agent.compose import compose
from earth_agent.agent.guard import check_number_provenance
from earth_agent.agent.orchestrate import build_graph
from earth_agent.agent.parser import CODE_COMPARISON_NOT_UNDERSTOOD, parse_question
from earth_agent.agent.refuse import CODE_PERIOD_NOT_COMPLETE, Outcome, decide, resume_clarified
from earth_agent.agent.report import build_report
from earth_agent.agent.service import AgentRunner, TurnStatus
from earth_agent.engine.spec import Operation, Period

TODAY = dt.date(2026, 12, 19)
D = dt.date


def _parse(question: str):
    return parse_question(question, today=TODAY)


# --- reading a comparison ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "period", "compared", "operation"),
    [
        (
            "rainfall in ahmedabad in july 2026 compared to july 2022",
            (D(2026, 7, 1), D(2026, 7, 31)),
            (D(2022, 7, 1), D(2022, 7, 31)),
            Operation.TOTAL,
        ),
        (
            "rainfall in ahmedabad in 2025 compared to 2020",
            (D(2025, 1, 1), D(2025, 12, 31)),
            (D(2020, 1, 1), D(2020, 12, 31)),
            Operation.TOTAL,
        ),
        (  # a bare year means the same window in that year
            "Rainfall in Surat during the 2023 monsoon vs 2022",
            (D(2023, 6, 1), D(2023, 9, 30)),
            (D(2022, 6, 1), D(2022, 9, 30)),
            Operation.TOTAL,
        ),
        (
            "rainfall in Pune in July 2024 versus 2023",
            (D(2024, 7, 1), D(2024, 7, 31)),
            (D(2023, 7, 1), D(2023, 7, 31)),
            Operation.TOTAL,
        ),
        (
            "Was 2023 wetter than 2022 in Pune?",
            (D(2023, 1, 1), D(2023, 12, 31)),
            (D(2022, 1, 1), D(2022, 12, 31)),
            Operation.TOTAL,
        ),
        (
            "How much more rain fell in Pune in 2023 than in 2022?",
            (D(2023, 1, 1), D(2023, 12, 31)),
            (D(2022, 1, 1), D(2022, 12, 31)),
            Operation.TOTAL,
        ),
        (
            "hottest day in Churu in May 2024 compared to May 2023",
            (D(2024, 5, 1), D(2024, 5, 31)),
            (D(2023, 5, 1), D(2023, 5, 31)),
            Operation.MAX,
        ),
        (
            "Was 2023 hotter than 2022 in Pune?",
            (D(2023, 1, 1), D(2023, 12, 31)),
            (D(2022, 1, 1), D(2022, 12, 31)),
            Operation.MEAN,
        ),
    ],
)
def test_a_comparison_of_two_periods_is_read_as_one(
    question: str, period: tuple, compared: tuple, operation: Operation
) -> None:
    result = _parse(question)
    assert result.ok, result.errors
    assert (result.query.start_date, result.query.end_date) == period
    assert result.compare_period == compared
    assert result.query.operation is operation


@pytest.mark.parametrize(
    ("question", "baseline"),
    [
        # Was a plain total before ADR 0039: the comparison was dropped silently.
        ("Was the 2023 monsoon in Bengaluru drier than the previous 10 years?", "2013-2022"),
        ("Rainfall in Pune in 2023 compared with normal", "2001-2020"),
        # Gold items G03 and G14, unchanged.
        ("Was the 2024 monsoon in Latur wetter or drier than the 10-year average?", "2014-2023"),
        (
            "Rainfall in Cuttack during kharif 2021 compared with the previous 20 years.",
            "2001-2020",
        ),
    ],
)
def test_a_comparison_with_a_normal_is_an_anomaly(question: str, baseline: str) -> None:
    result = _parse(question)
    assert result.ok, result.errors
    assert result.query.operation is Operation.ANOMALY
    assert result.query.baseline == baseline
    assert result.compare_period is None


@pytest.mark.parametrize(
    "question",
    [
        "rainfall in pune compared to mumbai in 2023",  # two places
        "How many days had more than 100 mm of rain in Pune in 2023",  # a threshold count
        "Daily rainfall in Pune in July 2023 vs July 2022",  # a series is not one number
        "rainfall in Pune in 2023 compared to 2023",  # a period with itself
        "rainfall in Pune in 2023 compared to 2021 and 2022",  # two years: which?
    ],
)
def test_a_comparison_the_rules_cannot_read_is_refused_not_dropped(question: str) -> None:
    result = _parse(question)
    assert not result.ok
    assert result.codes == (CODE_COMPARISON_NOT_UNDERSTOOD,)
    decision = decide(question, today=TODAY)
    assert decision.outcome is Outcome.REFUSE
    assert decision.reason_code == CODE_COMPARISON_NOT_UNDERSTOOD
    assert "compare two periods" in decision.suggested_alternative


# --- deciding a comparison ----------------------------------------------------------------


def test_the_compared_period_is_carried_on_the_decision() -> None:
    decision = decide("rainfall in ahmedabad in july 2026 compared to july 2022", today=TODAY)
    assert decision.outcome is Outcome.ALLOW
    assert decision.compare_period == Period(start=D(2022, 7, 1), end=D(2022, 7, 31))


@pytest.mark.parametrize(
    ("question", "code"),
    [
        ("rainfall in ahmedabad in 2025 compared to 1990", "before_record_start"),  # IMERG: 1998
        ("rainfall in Pune in 2025 compared to 2027", "future_date"),
    ],
)
def test_the_compared_period_is_checked_like_the_first(question: str, code: str) -> None:
    decision = decide(question, today=TODAY)
    assert decision.outcome is Outcome.REFUSE
    assert decision.reason_code == code


def test_temperature_reaches_back_further_than_rainfall() -> None:
    decision = decide("temperature in Pune in 2025 compared to 1990", today=TODAY)
    assert decision.outcome is Outcome.ALLOW  # MERRA-2 begins in 1980


def test_a_clarified_place_keeps_its_comparison() -> None:
    decision = decide("Rainfall in Aurangabad in 2023 vs 2022", today=TODAY)
    assert decision.outcome is Outcome.CLARIFY
    assert decision.compare_period is not None
    chosen = decision.clarification.options[0].to_region()
    resumed = resume_clarified(decision.spec, chosen, compare_period=decision.compare_period)
    assert resumed.outcome is Outcome.ALLOW
    assert resumed.compare_period == decision.compare_period


# --- a period not over yet ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "suggested"),
    [
        (
            "rainfall in ahmedabad in 2026",
            "Total rainfall in Ahmadabad from 2026-01-01 to 2026-12-18",
        ),
        (
            "average temperature in Pune in 2026",
            "Average temperature in Pune from 2026-01-01 to 2026-12-04",
        ),
        (
            "Rainfall in Pune in 2026 compared with the previous 10 years",
            "Rainfall in Pune from 2026-01-01 to 2026-12-18 compared with the previous 10 years",
        ),
    ],
)
def test_a_period_not_over_yet_offers_the_days_so_far(question: str, suggested: str) -> None:
    decision = decide(question, today=TODAY)
    assert decision.outcome is Outcome.REFUSE
    assert decision.reason_code == CODE_PERIOD_NOT_COMPLETE
    assert decision.suggested_question == suggested
    # The offered question is answerable as written.
    assert decide(suggested, today=TODAY).outcome is Outcome.ALLOW


def test_the_offered_question_parses_back_to_the_same_request() -> None:
    original = decide("rainfall in ahmedabad in 2026", today=TODAY)
    offered = decide(original.suggested_question, today=TODAY)
    assert offered.outcome is Outcome.ALLOW
    assert offered.spec.variable.value == "precipitation"
    assert offered.spec.operation is Operation.TOTAL
    assert offered.spec.period == Period(start=D(2026, 1, 1), end=D(2026, 12, 18))


def test_a_comparison_not_over_yet_offers_nothing_it_cannot_keep() -> None:
    decision = decide("rainfall in ahmedabad in 2026 compared to 2020", today=TODAY)
    assert decision.reason_code == CODE_PERIOD_NOT_COMPLETE
    assert decision.suggested_question is None  # would drop the comparison


def test_a_period_wholly_unpublished_is_still_latency() -> None:
    decision = decide("rainfall in Pune on 2026-12-19", today=TODAY)
    assert decision.reason_code in ("latency_unavailable", "future_date")
    assert decision.suggested_question is None


# --- computing a comparison (real store) --------------------------------------------------


@pytest.mark.store
class TestComposeWithTheStore:
    def test_a_rainfall_comparison_states_both_values_and_the_gap(self) -> None:
        answer = compose(
            decide("How much more rain fell in Pune in 2023 than in 2022?", today=TODAY)
        )
        assert answer.ok, answer.message
        facts = answer.facts
        assert set(facts) >= {
            "value",
            "compare.value",
            "compare.difference_abs",
            "compare.percent_abs",
        }
        assert facts["compare.difference_abs"] == round(
            abs(facts["value"] - facts["compare.value"]), 2
        )
        word = "more" if facts["value"] > facts["compare.value"] else "less"
        assert f"{facts['compare.difference_abs']:g} mm {word}" in answer.prose
        assert "over 2022-01-01 to 2022-12-31" in answer.prose
        assert check_number_provenance(answer).ok
        assert len(answer.compare_chart_data) == 365
        assert answer.chart_meta["compare_period_label"] == "2022-01-01 to 2022-12-31"

    def test_a_temperature_comparison_gives_no_percentage(self) -> None:
        answer = compose(
            decide("hottest day in Churu in May 2024 compared to May 2023", today=TODAY)
        )
        assert answer.ok, answer.message
        assert "compare.percent_abs" not in answer.facts
        assert "%" not in answer.prose
        assert {"when", "compare.when"} <= set(answer.facts)
        assert "higher" in answer.prose or "lower" in answer.prose

    def test_a_compared_period_the_store_lacks_withholds_the_whole_answer(self) -> None:
        # Rainfall is published from 1998, but this store holds 2012 onward.
        answer = compose(decide("rainfall in Pune in 2023 compared to 2005", today=TODAY))
        if answer.ok:
            pytest.skip("this store holds 2005")
        assert "the period compared with (2005-01-01 to 2005-12-31)" in answer.message

    def test_the_report_gets_a_comparison_slot(self) -> None:
        question = "rainfall in ahmedabad in july 2026 compared to july 2022"
        decision = decide(question, today=TODAY)
        answer = compose(decision)

        class Model:
            name = "fake"

            def plan(self, brief: dict[str, Any]) -> list[str]:
                return ["wettest_day", "daily_average"]

            def write(self, brief: dict[str, Any]) -> dict[str, Any]:
                assert "{{comparison}}" in [slot["slot"] for slot in brief["slots"]]
                return {
                    "headline": "{{place}} got {{answer}}, {{comparison}}.",
                    "key_points": [],
                    "summary": "",
                }

        report = build_report(question, decision.spec, (), answer, Model())
        assert report is not None
        assert "than the 416.61 mm of 1 Jul 2022 to 31 Jul 2022" in report["headline"]

    def test_the_service_carries_a_comparison_end_to_end(self) -> None:
        runner = AgentRunner(InMemorySaver())
        result = runner.ask(
            "rainfall in ahmedabad in july 2026 compared to july 2022", thread_id="t", today=TODAY
        )
        assert result.status is TurnStatus.ANSWERED
        assert len(result.answer["compare_chart_data"]) == 31
        assert "compared with" in result.answer["prose"]


def test_the_service_returns_the_offered_question() -> None:
    runner = AgentRunner(InMemorySaver())
    result = runner.ask("rainfall in ahmedabad in 2026", thread_id="t", today=TODAY)
    assert result.status is TurnStatus.REFUSED
    assert result.reason_code == CODE_PERIOD_NOT_COMPLETE
    assert result.suggested_question == "Total rainfall in Ahmadabad from 2026-01-01 to 2026-12-18"
    assert result.to_json()["suggested_question"] == result.suggested_question


def test_a_clarification_resumed_in_the_graph_keeps_its_comparison() -> None:
    from langgraph.types import Command

    graph = build_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "t"}}
    graph.invoke(
        {"question": "Rainfall in Aurangabad in 2023 vs 2022", "today": TODAY.isoformat()}, config
    )
    assert graph.get_state(config).next == ("decide",)  # paused on the place
    graph.invoke(Command(resume=0), config)
    state = graph.get_state(config).values
    assert state["compare_period"] == {"start": "2022-01-01", "end": "2022-12-31"}
