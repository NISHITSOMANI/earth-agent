"""Tests for the LangGraph orchestration layer (task P3-09)."""

from __future__ import annotations

import datetime as dt
import tempfile
from pathlib import Path

import pytest
import yaml
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from earth_agent.agent.compose import compose
from earth_agent.agent.orchestrate import build_graph, open_checkpointer
from earth_agent.agent.refuse import Outcome, decide
from earth_agent.golden import DEFAULT_GOLD_PATH

TODAY = dt.date(2026, 12, 17)


def _load_items(kind: str) -> list[dict]:
    raw = yaml.safe_load(DEFAULT_GOLD_PATH.read_text(encoding="utf-8"))
    return raw[kind]


ANSWERABLE = _load_items("answerable")
REFUSALS = _load_items("refusals")
_KNOWN_STALE_ANSWERABLE = {"G06", "G07"}  # see tests/test_refuse.py's own note


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


class TestGraphVsDirectCallEquivalence:
    """The graph must be a faithful orchestration of decide()/compose(), not a
    second implementation with its own bugs - checked against every gold item,
    not spot-checked."""

    @pytest.mark.parametrize("item", ANSWERABLE, ids=[i["id"] for i in ANSWERABLE])
    def test_answerable_items_match(self, item: dict) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        result = graph.invoke(
            {"question": item["question"], "today": TODAY.isoformat()},
            config=_config(f"answerable-{item['id']}"),
        )

        direct_decision = decide(item["question"], today=TODAY)

        if direct_decision.outcome is Outcome.ALLOW:
            direct_answer = compose(direct_decision)
            if direct_answer.ok:
                # The graph's outcome stays "allow" only when compose()
                # actually succeeds; a verify/guard failure takes the
                # structural repair/refuse edge and relabels it "refuse" -
                # see TestVerifyFailureRoutesToRefuse. That is not a
                # graph-vs-direct mismatch, it IS the documented behaviour.
                assert result["outcome"] == Outcome.ALLOW.value, item["id"]
                assert result.get("answer_ok") is True, item["id"]
                assert result["answer_prose"] == direct_answer.prose, item["id"]
                assert result["answer_facts"] == direct_answer.facts, item["id"]
            else:
                assert result["outcome"] == Outcome.REFUSE.value, item["id"]
                assert result.get("answer_ok") is False, item["id"]
                assert result["reason_code"] == direct_answer.reason_code, item["id"]
        elif direct_decision.outcome is Outcome.REFUSE:
            assert result["outcome"] == Outcome.REFUSE.value, item["id"]
            assert result["reason_code"] == direct_decision.reason_code, item["id"]

    @pytest.mark.parametrize("item", REFUSALS, ids=[i["id"] for i in REFUSALS])
    def test_refusal_items_match(self, item: dict) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        result = graph.invoke(
            {"question": item["question"], "today": TODAY.isoformat()},
            config=_config(f"refusal-{item['id']}"),
        )
        direct_decision = decide(item["question"], today=TODAY)
        assert result["outcome"] == Outcome.REFUSE.value == direct_decision.outcome.value, item[
            "id"
        ]
        assert result["reason_code"] == direct_decision.reason_code, item["id"]


class TestAllowReachesAComposedAnswer:
    @pytest.mark.store
    def test_a_clean_question_composes_through_the_graph(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        result = graph.invoke(
            {
                "question": "How much rain fell in Surat district during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=_config("surat-g01"),
        )
        assert result["outcome"] == Outcome.ALLOW.value
        assert result["answer_ok"] is True
        assert "1333.26" in result["answer_prose"] or "1333.3" in result["answer_prose"]
        assert result["answer_facts"]


class TestRefuseTerminal:
    def test_an_out_of_scope_variable_refuses_through_the_graph(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        result = graph.invoke(
            {
                "question": "What was the air quality in Delhi in November 2025?",
                "today": TODAY.isoformat(),
            },
            config=_config("aqi-refuse"),
        )
        assert result["outcome"] == Outcome.REFUSE.value
        assert result["reason_code"] == "variable_out_of_scope"
        assert result.get("answer_ok") is None


class TestVerifyFailureRoutesToRefuse:
    """The structural "failed check -> repair/refuse" edge, forced since no
    gold item naturally hits a guard/verify rejection today."""

    def test_a_forced_compose_failure_is_rendered_as_a_refusal(self, monkeypatch) -> None:
        from earth_agent.agent import orchestrate as orch_module
        from earth_agent.agent.compose import Answer

        def _fake_compose(decision):
            return Answer(ok=False, reason_code="forced_test_failure", message="forced for a test")

        monkeypatch.setattr(orch_module, "compose", _fake_compose)
        graph = build_graph(checkpointer=InMemorySaver())
        result = graph.invoke(
            {
                "question": "How much rain fell in Surat district during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=_config("forced-failure"),
        )
        assert result["outcome"] == Outcome.REFUSE.value
        assert result["answer_ok"] is False
        assert result["reason_code"] == "forced_test_failure"
        assert result["suggested_alternative"]


class TestClarifyInterruptAndResume:
    def test_an_ambiguous_district_interrupts_with_the_real_clarification(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        result = graph.invoke(
            {
                "question": "What was the rainfall in Aurangabad during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=_config("aurangabad-interrupt"),
        )
        assert "__interrupt__" in result
        payload = result["__interrupt__"][0].value
        assert "Aurangabad" in payload["clarification_question"]
        labels = {opt["label"] for opt in payload["options"]}
        assert any("Bihar" in label for label in labels)
        assert any("Maharashtra" in label for label in labels)

    @pytest.mark.store
    def test_resuming_with_a_real_candidate_reaches_a_composed_answer(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        config = _config("aurangabad-resume")
        first = graph.invoke(
            {
                "question": "What was the rainfall in Aurangabad during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=config,
        )
        payload = first["__interrupt__"][0].value
        maharashtra_index = next(
            opt["index"] for opt in payload["options"] if "Maharashtra" in opt["label"]
        )

        final = graph.invoke(Command(resume=maharashtra_index), config=config)
        assert "__interrupt__" not in final
        assert final["outcome"] == Outcome.ALLOW.value
        assert final["answer_ok"] is True
        assert "Maharashtra" in final["answer_prose"]

    def test_resuming_with_an_option_not_offered_fails_safely(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        config = _config("aurangabad-bad-resume")
        first = graph.invoke(
            {
                "question": "What was the rainfall in Aurangabad during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=config,
        )
        assert "__interrupt__" in first

        final = graph.invoke(Command(resume=999), config=config)
        assert "__interrupt__" not in final
        assert final["outcome"] == Outcome.REFUSE.value
        assert final["reason_code"] == "clarification_invalid_choice"
        assert final.get("answer_ok") is None

    def test_a_non_integer_resume_value_fails_safely_not_silently(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        config = _config("aurangabad-garbage-resume")
        first = graph.invoke(
            {
                "question": "What was the rainfall in Aurangabad during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=config,
        )
        assert "__interrupt__" in first
        final = graph.invoke(Command(resume="not an index"), config=config)
        assert final["outcome"] == Outcome.REFUSE.value
        assert final["reason_code"] == "clarification_invalid_choice"

    def test_a_bool_resume_value_is_not_silently_treated_as_an_index(self) -> None:
        """Found by adversarial review: bool is a subclass of int in Python, so
        Command(resume=True) used to pass the old "isinstance(x, int)" check
        and land on whichever option sat at index 1 - a real, silent
        wrong-district risk, not a theoretical one."""
        graph = build_graph(checkpointer=InMemorySaver())
        config = _config("aurangabad-bool-resume")
        first = graph.invoke(
            {
                "question": "What was the rainfall in Aurangabad during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=config,
        )
        assert "__interrupt__" in first
        final = graph.invoke(Command(resume=True), config=config)
        assert final["outcome"] == Outcome.REFUSE.value
        assert final["reason_code"] == "clarification_invalid_choice"

    def test_resuming_a_thread_with_no_prior_turn_fails_as_a_refusal_not_a_crash(self) -> None:
        """Found by adversarial review: this used to raise a bare KeyError on
        state["today"], propagating out of graph.invoke uncaught."""
        graph = build_graph(checkpointer=InMemorySaver())
        final = graph.invoke(Command(resume=0), config=_config("never-started-thread"))
        assert final["outcome"] == Outcome.REFUSE.value
        assert final["reason_code"] == "no_prior_state"

    @pytest.mark.store
    def test_resuming_the_same_thread_twice_is_a_documented_no_op_not_a_hybrid_answer(self) -> None:
        """Confirmed by adversarial review: a second resume on an already-resumed
        thread returns the same final state as the first, rather than
        re-processing or silently blending the two choices into something
        neither option actually offered."""
        graph = build_graph(checkpointer=InMemorySaver())
        config = _config("aurangabad-double-resume")
        graph.invoke(
            {
                "question": "What was the rainfall in Aurangabad during the 2023 monsoon?",
                "today": TODAY.isoformat(),
            },
            config=config,
        )
        first_resume = graph.invoke(Command(resume=1), config=config)
        second_resume = graph.invoke(Command(resume=0), config=config)
        assert first_resume == second_resume
        assert "Maharashtra" in first_resume["answer_prose"]


class TestSqliteCheckpointerCrossProcess:
    """The checkpointer must let a SEPARATE call - a fresh graph, a fresh
    SqliteSaver, nothing held in memory from before - resume from just a
    thread id and the persisted file. This is what a real multi-turn UI
    needs, and is not proven by any test that keeps Python objects alive
    across the interrupt."""

    @pytest.mark.store
    def test_resume_works_from_a_freshly_opened_checkpointer_on_the_same_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "checkpoints.sqlite3"
            thread_id = "cross-process-aurangabad"

            with open_checkpointer(db_path) as checkpointer_a:
                graph_a = build_graph(checkpointer=checkpointer_a)
                first = graph_a.invoke(
                    {
                        "question": "What was the rainfall in Aurangabad during the 2023 monsoon?",
                        "today": TODAY.isoformat(),
                    },
                    config=_config(thread_id),
                )
                assert "__interrupt__" in first
                payload = first["__interrupt__"][0].value
                maharashtra_index = next(
                    opt["index"] for opt in payload["options"] if "Maharashtra" in opt["label"]
                )
            # graph_a and checkpointer_a are gone; nothing survives but the file.

            with open_checkpointer(db_path) as checkpointer_b:
                graph_b = build_graph(checkpointer=checkpointer_b)
                final = graph_b.invoke(Command(resume=maharashtra_index), config=_config(thread_id))
            assert final["outcome"] == Outcome.ALLOW.value
            assert final["answer_ok"] is True
            assert "Maharashtra" in final["answer_prose"]

    def test_open_checkpointer_creates_its_parent_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            nested = Path(tmp) / "a" / "b" / "checkpoints.sqlite3"
            assert not nested.parent.exists()
            with open_checkpointer(nested) as checkpointer:
                assert isinstance(checkpointer, SqliteSaver)
            assert nested.exists()
