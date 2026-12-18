"""The AI-written report around a computed answer (ADR 0038).

No test here calls a real model: each passes a scripted :class:`FakeModel`,
or a mocked HTTP transport for the Ollama client itself. What is pinned is the
part that must not depend on the model: what is offered, what is computed,
which sentences survive the checks, and that every number shown is the app's.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, ClassVar

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from earth_agent.agent import report as report_module
from earth_agent.agent.compose import Answer, ChartPoint, compose
from earth_agent.agent.orchestrate import build_graph
from earth_agent.agent.refuse import decide
from earth_agent.agent.report import (
    MAX_EXTRAS,
    MIN_EXTRAS,
    Phrase,
    Slot,
    Unavailable,
    build_report,
    clean_text,
    ollama_report_model,
    options_for,
)
from earth_agent.agent.service import AgentRunner, TurnStatus, default_reporter
from earth_agent.engine.spec import BaselineSpec, Operation, QuerySpec, Variable

TODAY = dt.date(2026, 12, 18)
PUNE = {"name": "Pune", "type": "district", "state": "Maharashtra"}
MONSOON_2023 = {"start": dt.date(2023, 6, 1), "end": dt.date(2023, 9, 30)}
PUNE_QUESTION = "How much rain fell in Pune during the 2023 monsoon?"


def _spec(variable: Variable, operation: Operation, period=MONSOON_2023, **extra) -> QuerySpec:
    return QuerySpec(variable=variable, region=PUNE, period=period, operation=operation, **extra)


class FakeModel:
    """A scripted :class:`~earth_agent.agent.report.ReportModel` that records its briefs."""

    name = "fake-model"

    def __init__(self, plan: list[str] | None = None, write: dict[str, Any] | None = None):
        self._plan = plan
        self._write = write
        self.plan_briefs: list[dict[str, Any]] = []
        self.write_briefs: list[dict[str, Any]] = []

    def plan(self, brief: dict[str, Any]) -> list[str] | None:
        self.plan_briefs.append(brief)
        return self._plan

    def write(self, brief: dict[str, Any]) -> dict[str, Any] | None:
        self.write_briefs.append(brief)
        return self._write


GOOD_WRITE = {
    "headline": "{{place}} received {{answer}} of rain during {{period}}.",
    "key_points": [
        "The wettest day was {{wettest_day_date}}, with {{wettest_day}}.",
        "Compared with normal, the total was {{vs_normal}}.",
    ],
    "summary": "It was {{vs_normal_rank}}.",
}


# --- what is offered --------------------------------------------------------------------


class TestOptions:
    def test_a_seasonal_total_is_offered_context_not_itself(self) -> None:
        names = [o.name for o in options_for(_spec(Variable.PRECIPITATION, Operation.TOTAL))]
        assert names == ["daily_average", "wettest_day", "vs_normal", "by_month"]

    def test_a_single_month_has_no_month_by_month_split(self) -> None:
        july = {"start": dt.date(2023, 7, 1), "end": dt.date(2023, 7, 31)}
        names = [o.name for o in options_for(_spec(Variable.PRECIPITATION, Operation.TOTAL, july))]
        assert "by_month" not in names

    def test_more_than_a_year_has_no_month_by_month_split(self) -> None:
        long = {"start": dt.date(2022, 1, 1), "end": dt.date(2023, 6, 30)}
        names = [o.name for o in options_for(_spec(Variable.PRECIPITATION, Operation.TOTAL, long))]
        assert "by_month" not in names

    def test_an_anomaly_question_is_not_offered_its_own_comparison(self) -> None:
        spec = _spec(
            Variable.PRECIPITATION,
            Operation.ANOMALY,
            baseline=BaselineSpec.trailing(10, MONSOON_2023["start"]),
        )
        assert "vs_normal" not in [o.name for o in options_for(spec)]

    def test_a_hottest_day_question_is_offered_temperature_context(self) -> None:
        names = [o.name for o in options_for(_spec(Variable.TEMPERATURE_MAX, Operation.MAX))]
        assert names == ["average", "coldest_night", "vs_normal", "by_month"]


class TestChoose:
    OFFERED: ClassVar = {
        o.name: o for o in options_for(_spec(Variable.PRECIPITATION, Operation.TOTAL))
    }

    def test_no_plan_falls_back_to_the_default_order(self) -> None:
        chosen, by = report_module._choose(None, self.OFFERED, "precipitation")
        assert (chosen, by) == (["wettest_day", "vs_normal"], "default")

    def test_a_short_plan_is_topped_up(self) -> None:
        chosen, by = report_module._choose(["by_month"], self.OFFERED, "precipitation")
        assert chosen == ["by_month", "wettest_day"]
        assert by == "ai+default"
        assert len(chosen) == MIN_EXTRAS

    def test_names_never_offered_are_ignored_and_the_plan_is_capped(self) -> None:
        planned = ["soil_moisture", "total", *self.OFFERED, "vs_normal"]
        chosen, by = report_module._choose(planned, self.OFFERED, "precipitation")
        assert chosen == list(self.OFFERED)[:MAX_EXTRAS]
        assert by == "ai"


# --- the app's own phrases ---------------------------------------------------------------


def _anomaly_answer(value: float, normal: float, **facts: Any) -> Answer:
    base = {
        "anomaly.value": value,
        "anomaly.normal": normal,
        "anomaly.absolute_abs": round(abs(value - normal), 2),
        "anomaly.below": 9,
        "anomaly.equal": 0,
        "anomaly.above": 1,
        "anomaly.n_years": 10,
    }
    base.update(facts)
    return Answer(ok=True, facts=base, baseline_values={year: 1.0 for year in range(2013, 2023)})


class TestPhrases:
    def test_the_direction_is_decided_from_the_facts(self) -> None:
        above = report_module._vs_normal_phrase(
            _anomaly_answer(1306.01, 1073.11, **{"anomaly.percent_abs": 21.7}), "mm"
        )
        assert above.display == "232.9 mm (21.7%) above the 2013\u20132022 normal of 1,073.11 mm"
        assert above.audit == "232.9 mm (21.7%) above the 2013-2022 normal of 1073.11 mm"
        below = report_module._vs_normal_phrase(_anomaly_answer(20.0, 25.5), "degC")
        assert below.display == "5.5 °C below the 2013\u20132022 normal of 25.5 °C"

    def test_equal_says_so_without_a_direction(self) -> None:
        phrase = report_module._vs_normal_phrase(_anomaly_answer(30.0, 30.0), "mm")
        assert phrase.display.startswith("about equal to the 2013")

    def test_rank_phrases(self) -> None:
        assert report_module._rank_phrase(_anomaly_answer(1, 0)).display == (
            "higher than 9 of the 10 years in 2013\u20132022"
        )
        top = _anomaly_answer(1, 0, **{"anomaly.below": 10, "anomaly.above": 0})
        assert (
            report_module._rank_phrase(top).display == "higher than all 10 years in 2013\u20132022"
        )
        bottom = _anomaly_answer(1, 0, **{"anomaly.below": 0, "anomaly.above": 10})
        assert (
            report_module._rank_phrase(bottom).display
            == "lower than all 10 years in 2013\u20132022"
        )


# --- checking what the model wrote -----------------------------------------------------

SLOTS = {
    "answer": Slot("the total", Phrase("862.11 mm", "862.11 mm")),
    "wettest_day": Slot("the wettest day", Phrase("40 mm", "40 mm")),
    "place": Slot("the place", Phrase("Pune", "Pune"), is_figure=False),
    "period": Slot("the period", Phrase("x", "x"), is_figure=False),
}


class TestCleanText:
    def test_a_good_sentence_survives(self) -> None:
        assert clean_text("{{place}} got {{answer}} of rain.", SLOTS) == (
            "{{place}} got {{answer}} of rain.",
            0,
        )

    @pytest.mark.parametrize(
        "sentence",
        [
            "It rained on 12 days, giving {{answer}}.",  # a number the model typed
            "The total was {{total}}.",  # a slot never offered
            "It was a wet season with {{answer}}.",  # a judgement of an unseen value
            "Rainfall was above normal at {{answer}}.",
            "{{answer}} fell, and {{answer}} is a lot.",  # the same slot twice
            "This covers {{place}} over {{period}}.",  # no figure at all: filler
            "No placeholders here.",
            "Broken {{answer} slot.",
        ],
    )
    def test_a_failing_sentence_is_dropped(self, sentence: str) -> None:
        kept, dropped = clean_text(f"{sentence} {{{{place}}}} got {{{{answer}}}}.", SLOTS)
        assert kept == "{{place}} got {{answer}}."
        assert dropped == 1

    def test_single_braces_and_repeated_units_are_mended(self) -> None:
        kept, dropped = clean_text(
            "The total was {answer} mm. Peak: {{wettest_day}} millimetres.", SLOTS
        )
        assert (kept, dropped) == ("The total was {{answer}}. Peak: {{wettest_day}}.", 0)

    def test_a_wrong_unit_and_an_echoed_word_are_removed(self) -> None:
        slots = {**SLOTS, "days": Slot("days with data", Phrase("31 of 31 days", "31 of 31 days"))}
        kept, dropped = clean_text(
            "On that day {{wettest_day}} inches fell. Data covers {{days}} days.", slots
        )
        assert (kept, dropped) == ("On that day {{wettest_day}} fell. Data covers {{days}}.", 0)

    def test_a_slight_judgement_is_still_a_judgement(self) -> None:
        kept, dropped = clean_text("There was a slight increase of {{answer}}.", SLOTS)
        assert (kept, dropped) == ("", 1)

    def test_an_unavailable_reason_loses_its_code_tag(self) -> None:
        assert report_module._readable("[baseline_incomplete] the store does not cover") == (
            "the store does not cover"
        )

    @pytest.mark.parametrize("text", [None, 3, ["a"], {"a": 1}])
    def test_non_text_is_nothing(self, text: Any) -> None:
        assert clean_text(text, SLOTS) == ("", 0)


# --- build_report without the store ------------------------------------------------------


def _synthetic_answer() -> Answer:
    days = [MONSOON_2023["start"] + dt.timedelta(days=i) for i in range(122)]
    return Answer(
        ok=True,
        prose="Total rainfall in Pune, Maharashtra over 2023-06-01 to 2023-09-30 was 862.11 mm.",
        facts={"value": 862.11},
        chart_data=tuple(ChartPoint(day, 1.0) for day in days),
        chart_meta={"units": "mm", "variable_label": "rainfall"},
        map_data={"label": "Pune, Maharashtra"},
    )


class TestBuildReportUnit:
    @pytest.fixture(autouse=True)
    def _nothing_extra_computes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            report_module,
            "_extra",
            lambda option, spec, codes: Unavailable(option.label, "no data"),
        )

    def _build(self, model: FakeModel) -> dict[str, Any] | None:
        spec = _spec(Variable.PRECIPITATION, Operation.TOTAL)
        return build_report(PUNE_QUESTION, spec, (), _synthetic_answer(), model)

    def test_slots_are_filled_by_the_app(self) -> None:
        model = FakeModel(
            write={
                "headline": "{{place}} got {{answer}} over {{period}}.",
                "key_points": [],
                "summary": "",
            }
        )
        report = self._build(model)
        assert report is not None
        assert (
            report["headline"] == "Pune, Maharashtra got 862.11 mm over 1 Jun 2023 to 30 Sep 2023."
        )
        assert report["headline_by"] == "ai"
        assert report["figures"] == [{"label": "Total rainfall", "value": "862.11 mm"}]
        assert report["unavailable"] == [
            {"label": "Wettest day", "reason": "no data"},
            {"label": "Compared with normal", "reason": "no data"},
        ]

    def test_the_model_never_sees_a_value(self) -> None:
        model = FakeModel(write={"headline": "{{answer}}.", "key_points": [], "summary": ""})
        self._build(model)
        briefs = json.dumps([*model.plan_briefs, *model.write_briefs])
        assert "862" not in briefs
        # The period the plan brief names is the question's, not a computed value.
        assert not re.search(r"\d+\.\d+", briefs)

    def test_a_headline_that_fails_is_replaced_by_the_apps(self) -> None:
        model = FakeModel(
            write={"headline": "A record 900 mm fell.", "key_points": [], "summary": ""}
        )
        report = self._build(model)
        assert report is not None
        assert (
            report["headline"]
            == "Rainfall in Pune, Maharashtra, 1 Jun 2023 to 30 Sep 2023: 862.11 mm."
        )
        assert report["headline_by"] == "app"
        assert report["sentences_dropped"] == 1

    def test_a_headline_without_the_answer_is_replaced(self) -> None:
        model = FakeModel(
            write={
                "headline": "The wettest day was {{wettest_day}}.",
                "key_points": [],
                "summary": "",
            }
        )
        report = self._build(model)
        assert report is not None and report["headline_by"] == "app"

    @pytest.mark.parametrize("written", [None, "text", ["list"]])
    def test_no_usable_writing_means_no_report(self, written: Any) -> None:
        assert self._build(FakeModel(write=written)) is None

    def test_a_guard_rejection_means_no_report(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from earth_agent.agent import guard

        monkeypatch.setattr(
            guard,
            "check_number_provenance",
            lambda answer: guard.GuardResult(ok=False, untraceable=("1",)),
        )
        model = FakeModel(write={"headline": "{{answer}}.", "key_points": [], "summary": ""})
        assert self._build(model) is None

    def test_a_refused_answer_gets_no_report(self) -> None:
        spec = _spec(Variable.PRECIPITATION, Operation.TOTAL)
        model = FakeModel()
        assert build_report(PUNE_QUESTION, spec, (), Answer(ok=False), model) is None
        assert model.plan_briefs == []


# --- the Ollama client -------------------------------------------------------------------


def _ollama(reply: Any, seen: list[dict[str, Any]], status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return httpx.Response(status, json={"message": {"content": content}})

    return httpx.MockTransport(handler)


class TestOllamaClient:
    BRIEF: ClassVar = {"question": "q", "options": [{"name": "wettest_day"}, {"name": "by_month"}]}

    def test_the_plan_request_allows_only_the_offered_names(self) -> None:
        seen: list[dict[str, Any]] = []
        model = ollama_report_model(
            "http://ollama", "m", transport=_ollama({"analyses": ["by_month", 3]}, seen)
        )
        assert model.plan(self.BRIEF) == ["by_month"]
        body = seen[0]
        assert body["format"]["properties"]["analyses"]["items"]["enum"] == [
            "wettest_day",
            "by_month",
        ]
        assert body["think"] is False and body["keep_alive"] == -1
        assert body["options"]["temperature"] == 0

    def test_the_write_request_returns_the_object(self) -> None:
        seen: list[dict[str, Any]] = []
        model = ollama_report_model("http://ollama", "m", transport=_ollama(GOOD_WRITE, seen))
        assert model.write({"question": "q", "slots": []}) == GOOD_WRITE
        assert model.name == "m"

    @pytest.mark.parametrize(
        ("reply", "status"), [("not json", 200), ({"a": 1}, 500), ("[1, 2]", 200)]
    )
    def test_a_failed_call_is_none(self, reply: Any, status: int) -> None:
        model = ollama_report_model("http://ollama", "m", transport=_ollama(reply, [], status))
        assert model.write({"question": "q", "slots": []}) is None
        assert model.plan(self.BRIEF) is None

    def test_it_is_off_unless_configured(self) -> None:
        assert default_reporter() is None


# --- with the real store ----------------------------------------------------------------


@pytest.mark.store
class TestWithTheStore:
    def _pune(self) -> tuple[QuerySpec, Answer]:
        decision = decide(PUNE_QUESTION, today=TODAY)
        answer = compose(decision)
        assert answer.ok
        return decision.spec, answer

    def test_extras_are_computed_and_every_shown_number_is_a_figure(self) -> None:
        spec, answer = self._pune()
        model = FakeModel(plan=["wettest_day", "vs_normal"], write=GOOD_WRITE)
        report = build_report(PUNE_QUESTION, spec, (), answer, model)
        assert report is not None
        assert report["analyses"] == ["wettest_day", "vs_normal"]
        assert report["planned_by"] == "ai"
        assert report["headline"].startswith(
            "Pune, Maharashtra received 862.11 mm of rain during 1 Jun 2023"
        )
        labels = [figure["label"] for figure in report["figures"]]
        assert labels == ["Total rainfall", "Wettest day", "Compared with normal"]
        figures_text = " ".join(figure["value"] for figure in report["figures"])
        for text in [report["headline"], *report["key_points"], report["summary"]]:
            for number in re.findall(r"\d+(?:[.,]\d+)*", text):
                assert number in figures_text or number in "1 Jun 2023 30 Sep 2023", number
        assert report["sentences_dropped"] == 0
        # The slot list the model wrote from had descriptions only.
        assert "862" not in json.dumps(model.write_briefs)

    def test_month_by_month_lists_each_month(self) -> None:
        spec, answer = self._pune()
        model = FakeModel(
            plan=["by_month", "wettest_day"],
            write={
                "headline": "{{place}} got {{answer}}.",
                "key_points": ["By month: {{by_month}}."],
                "summary": "",
            },
        )
        report = build_report(PUNE_QUESTION, spec, (), answer, model)
        assert report is not None
        point = report["key_points"][0]
        assert [month in point for month in ("Jun 2023", "Jul 2023", "Aug 2023", "Sep 2023")] == [
            True
        ] * 4

    def test_a_comparison_the_store_cannot_make_is_listed_not_dropped(self) -> None:
        question = "How much rain fell in Pune during the 2012 monsoon?"
        decision = decide(question, today=TODAY)
        answer = compose(decision)
        if not answer.ok:
            pytest.skip("this store does not hold the 2012 monsoon")
        model = FakeModel(
            plan=["vs_normal", "wettest_day"],
            write={"headline": "{{answer}}.", "key_points": [], "summary": ""},
        )
        report = build_report(question, decision.spec, (), answer, model)
        assert report is not None
        assert [u["label"] for u in report["unavailable"]] == ["Compared with normal"]
        assert report["unavailable"][0]["reason"]

    def test_the_graph_adds_a_report_step_only_with_a_reporter(self) -> None:
        plain = build_graph(InMemorySaver())
        assert "report" not in plain.get_graph().nodes
        model = FakeModel(plan=["wettest_day"], write=GOOD_WRITE)
        graph = build_graph(InMemorySaver(), reporter=model)
        config = {"configurable": {"thread_id": "t"}}
        state = graph.invoke({"question": PUNE_QUESTION, "today": TODAY.isoformat()}, config)
        assert state["answer_ok"] is True
        assert state["answer_report"]["headline"].startswith("Pune, Maharashtra received 862.11 mm")

    def test_a_reporter_that_crashes_costs_only_the_report(self) -> None:
        class Broken(FakeModel):
            def plan(self, brief: dict[str, Any]) -> list[str] | None:
                raise RuntimeError("model fell over")

        graph = build_graph(InMemorySaver(), reporter=Broken())
        config = {"configurable": {"thread_id": "t"}}
        state = graph.invoke({"question": PUNE_QUESTION, "today": TODAY.isoformat()}, config)
        assert state["answer_ok"] is True
        assert state["answer_report"] is None

    def test_the_service_reports_the_step_and_returns_the_report(self) -> None:
        runner = AgentRunner(
            InMemorySaver(), reporter=FakeModel(plan=["wettest_day"], write=GOOD_WRITE)
        )
        steps: list[tuple[str, str]] = []
        result = runner.ask(
            PUNE_QUESTION, thread_id="t", today=TODAY, on_step=lambda *s: steps.append(s)
        )
        assert result.status is TurnStatus.ANSWERED
        assert ("report", "running") in steps and ("report", "done") in steps
        assert result.answer["report"]["model"] == "fake-model"


def test_a_refusal_never_reaches_the_reporter() -> None:
    model = FakeModel()
    graph = build_graph(InMemorySaver(), reporter=model)
    config = {"configurable": {"thread_id": "t"}}
    state = graph.invoke(
        {"question": "What was the air quality in Delhi in 2023?", "today": TODAY.isoformat()},
        config,
    )
    assert state["outcome"] == "refuse"
    assert model.plan_briefs == []
