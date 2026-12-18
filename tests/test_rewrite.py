"""ADR 0037: a local model rewords a question the rule parser could not read,
and the user confirms the rewording before anything is computed.

No test here calls a model: the Ollama client is exercised through an httpx
mock transport, and the graph through plain-function fake rewriters, so every
test is deterministic and runs in CI. tests/conftest.py also forces the rewrite
step off for every other test, whatever a developer's .env says.
"""

from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from earth_agent.agent.orchestrate import build_graph
from earth_agent.agent.refuse import Outcome
from earth_agent.agent.rewrite import REWRITABLE_CODES, accept_rewrite, ollama_rewriter
from earth_agent.agent.service import AgentRunner, TurnStatus, default_rewriter

TODAY = dt.date(2026, 12, 18)

#: Fails the parser on wording (a misspelt place), and its rewrite is a real
#: ambiguous district - so the confirm -> decide -> place-clarification chain
#: runs end to end with no data store at all.
MISSPELT_AMBIGUOUS = "What was the rainfall in Aurangbad during the 2023 monsoon?"
AMBIGUOUS = "What was the rainfall in Aurangabad during the 2023 monsoon?"


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def _start(question: str) -> dict:
    return {"question": question, "today": TODAY.isoformat()}


class _Fake:
    """A rewriter that records what it was asked, returning a fixed rewrite."""

    def __init__(self, rewrite: str | None) -> None:
        self.rewrite = rewrite
        self.calls: list[str] = []

    def __call__(self, question: str) -> str | None:
        self.calls.append(question)
        return self.rewrite


# --- the guard on a model's output ---------------------------------------------------


class TestAcceptRewrite:
    def test_a_plain_rewording_is_accepted_and_tidied(self) -> None:
        assert (
            accept_rewrite(
                "what was average railfall in assam", "  What was the average\nrainfall in Assam? "
            )
            == "What was the average rainfall in Assam?"
        )

    @pytest.mark.parametrize(
        ("original", "rewrite"),
        [
            # The ADR 0010 rule: a year, a date or a window can only come from the user.
            ("average railfall in assam", "What was the average rainfall in Assam in 2023?"),
            ("rain in pune last monsoon", "Rainfall in Pune during the 2026 monsoon"),
            (
                "was pune wetter than normal in 2023",
                "Was Pune wetter than the 10-year average in 2023?",
            ),
        ],
    )
    def test_a_rewrite_that_invents_a_number_is_rejected(self, original: str, rewrite: str) -> None:
        assert accept_rewrite(original, rewrite) is None

    def test_numbers_the_user_wrote_may_be_kept(self) -> None:
        rewrite = "Was the 2023 monsoon in Latur wetter than the 10-year average?"
        assert (
            accept_rewrite("was 2023 monsoon in latur weter than the 10 year avarage", rewrite)
            == rewrite
        )

    @pytest.mark.parametrize("rewrite", [None, "", "   ", "x" * 301])
    def test_empty_or_oversized_output_is_rejected(self, rewrite: str | None) -> None:
        assert accept_rewrite("rain in pune", rewrite) is None

    def test_an_unchanged_question_is_not_offered(self) -> None:
        # Nothing to confirm: the rewrite would read exactly as the original did.
        assert accept_rewrite("tell me about delhi", "Tell me about Delhi?") is None

    def test_out_of_scope_is_never_a_rewritable_failure(self) -> None:
        assert "variable_out_of_scope" not in REWRITABLE_CODES


# --- the Ollama client ------------------------------------------------------------------


def _ollama(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


class TestOllamaRewriter:
    def test_sends_adr_0007_settings_and_returns_the_checked_rewrite(self) -> None:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content)
            content = json.dumps({"question": "What was the average rainfall in Assam?"})
            return httpx.Response(200, json={"message": {"content": content}})

        rewrite = ollama_rewriter("http://ollama:11434/", "m", transport=_ollama(handler))
        assert (
            rewrite("what was average railfall in assam")
            == "What was the average rainfall in Assam?"
        )
        assert seen["url"] == "http://ollama:11434/api/chat"
        body = seen["body"]
        assert body["model"] == "m"
        assert body["think"] is False
        assert body["keep_alive"] == -1
        assert body["stream"] is False
        assert body["options"]["temperature"] == 0
        assert body["format"]["required"] == ["question"]
        assert body["messages"][-1] == {
            "role": "user",
            "content": "what was average railfall in assam",
        }

    def test_a_server_that_is_down_means_no_rewrite_not_an_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused", request=request)

        assert ollama_rewriter("http://x", "m", transport=_ollama(handler))("rain in pune") is None

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(500, text="boom"),
            httpx.Response(200, json={"message": {"content": "not json"}}),
            httpx.Response(200, json={"message": {"content": json.dumps({"other": "x"})}}),
            httpx.Response(200, json={"message": {"content": json.dumps({"question": 7})}}),
            httpx.Response(200, json={"unexpected": True}),
        ],
    )
    def test_a_malformed_reply_means_no_rewrite(self, response: httpx.Response) -> None:
        rewrite = ollama_rewriter("http://x", "m", transport=_ollama(lambda request: response))
        assert rewrite("rain in pune") is None

    def test_an_invented_year_is_rejected_inside_the_client_too(self) -> None:
        content = json.dumps({"question": "Rainfall in Pune in 2023"})
        transport = _ollama(
            lambda request: httpx.Response(200, json={"message": {"content": content}})
        )
        assert ollama_rewriter("http://x", "m", transport=transport)("rainfal in pune") is None


class TestDefaultRewriter:
    def test_off_unless_a_model_is_configured(self) -> None:
        # tests/conftest.py forces EARTH_AGENT_REWRITE_MODEL to "".
        assert default_rewriter() is None


# --- the graph --------------------------------------------------------------------------


class TestGraphWithoutARewriter:
    def test_the_graph_is_unchanged_with_no_rewriter(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver())
        assert set(graph.get_graph().nodes) == {"__start__", "decide", "compose", "__end__"}
        result = graph.invoke(_start("what was average railfall in assam"), config=_config("a"))
        assert result["reason_code"] == "variable_not_found"
        assert "__interrupt__" not in result


class TestGraphWithARewriter:
    def test_a_real_refusal_is_never_sent_to_the_model(self) -> None:
        fake = _Fake("What was the rainfall in Delhi in November 2025?")
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=fake)
        result = graph.invoke(
            _start("What was the air quality in Delhi in November 2025?"), config=_config("aqi")
        )
        assert fake.calls == []
        assert result["reason_code"] == "variable_out_of_scope"

    def test_a_question_the_parser_reads_is_never_sent_to_the_model(self) -> None:
        fake = _Fake("anything")
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=fake)
        graph.invoke(_start(AMBIGUOUS), config=_config("clean"))
        assert fake.calls == []

    def test_no_rewrite_leaves_the_original_refusal(self) -> None:
        fake = _Fake(None)
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=fake)
        result = graph.invoke(_start("what was average railfall in assam"), config=_config("none"))
        assert fake.calls == ["what was average railfall in assam"]
        assert "__interrupt__" not in result
        assert result["reason_code"] == "variable_not_found"
        assert result.get("rewritten_question") is None

    def test_a_rewrite_with_an_invented_year_is_never_offered(self) -> None:
        # The fake does not check its own output; the graph does.
        fake = _Fake("What was the average rainfall in Assam in 2023?")
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=fake)
        result = graph.invoke(_start("what was average railfall in assam"), config=_config("year"))
        assert "__interrupt__" not in result
        assert result["reason_code"] == "variable_not_found"

    def test_a_rewrite_that_is_still_refused_is_shown_as_that_refusal_without_asking(self) -> None:
        fake = _Fake("What was the average rainfall in Assam?")
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=fake)
        result = graph.invoke(_start("what was average railfall in assam"), config=_config("date"))
        assert "__interrupt__" not in result
        assert result["outcome"] == Outcome.REFUSE.value
        assert result["reason_code"] == "date_not_found"
        assert result["message"].startswith('Read as "What was the average rainfall in Assam?"')

    def test_an_answerable_rewrite_pauses_for_confirmation_before_anything_is_computed(
        self,
    ) -> None:
        fake = _Fake(AMBIGUOUS)
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=fake)
        result = graph.invoke(_start(MISSPELT_AMBIGUOUS), config=_config("confirm"))
        payload = result["__interrupt__"][0].value
        assert payload["kind"] == "rewrite"
        assert payload["rewritten_question"] == AMBIGUOUS
        assert [option["label"] for option in payload["options"]] == [
            "Yes, answer this",
            "No, I'll rephrase",
        ]
        assert result.get("answer_ok") is None

    def test_no_ends_on_the_original_refusal(self) -> None:
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=_Fake(AMBIGUOUS))
        config = _config("no")
        first = graph.invoke(_start(MISSPELT_AMBIGUOUS), config=config)
        original_code = graph.get_state(config).values["reason_code"]
        assert "__interrupt__" in first

        final = graph.invoke(Command(resume=1), config=config)
        assert "__interrupt__" not in final
        assert final["outcome"] == Outcome.REFUSE.value
        assert final["reason_code"] == original_code == "region_not_found"
        assert final["rewrite_confirmed"] is False

    def test_yes_reads_the_rewrite_through_the_same_decide_and_its_own_clarification(self) -> None:
        fake = _Fake(AMBIGUOUS)
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=fake)
        config = _config("yes")
        graph.invoke(_start(MISSPELT_AMBIGUOUS), config=config)

        second = graph.invoke(Command(resume=0), config=config)
        # The rewrite names an ambiguous district: decide asks which, exactly
        # as it would have for the user typing the rewrite themselves.
        payload = second["__interrupt__"][0].value
        assert payload.get("kind", "region") == "region"
        assert any("Maharashtra" in option["label"] for option in payload["options"])
        # The model was asked once, not again on resume.
        assert len(fake.calls) == 1

    @pytest.mark.parametrize("choice", [2, -1, True, "yes"])
    def test_a_confirmation_that_is_not_an_offered_option_is_refused(self, choice) -> None:
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=_Fake(AMBIGUOUS))
        config = _config(f"bad-{choice!r}")
        graph.invoke(_start(MISSPELT_AMBIGUOUS), config=config)
        final = graph.invoke(Command(resume=choice), config=config)
        assert final["reason_code"] == "clarification_invalid_choice"
        assert final.get("answer_ok") is None

    @pytest.mark.store
    def test_yes_reaches_a_composed_answer(self) -> None:
        rewrite = "What was the rainfall in Pune during the 2023 monsoon?"
        graph = build_graph(checkpointer=InMemorySaver(), rewriter=_Fake(rewrite))
        config = _config("answer")
        graph.invoke(_start("what was the railfall in pune during the 2023 monsoon"), config=config)
        final = graph.invoke(Command(resume=0), config=config)
        assert final["answer_ok"] is True
        assert final["rewritten_question"] == rewrite


# --- the service: what the API and the web app see ---------------------------------------


class TestServiceReportsTheRewrite:
    def test_the_pause_is_a_rewrite_confirmation_on_the_rewrite_step(self) -> None:
        steps: list[tuple[str, str]] = []
        runner = AgentRunner(InMemorySaver(), rewriter=_Fake(AMBIGUOUS))
        result = runner.ask(
            MISSPELT_AMBIGUOUS,
            thread_id="svc",
            today=TODAY,
            on_step=lambda name, state: steps.append((name, state)),
        )
        assert result.status is TurnStatus.NEEDS_CLARIFICATION
        assert result.reason_code == "confirm_rewrite"
        assert result.clarification["kind"] == "rewrite"
        assert result.clarification["rewritten_question"] == AMBIGUOUS
        assert result.rewritten_question is None  # not confirmed yet
        assert steps == [
            ("decide", "running"),
            ("decide", "done"),
            ("rewrite", "running"),
            ("rewrite", "done"),
            ("rewrite", "waiting"),
        ]

        steps.clear()
        after = runner.resume("svc", 0, on_step=lambda name, state: steps.append((name, state)))
        assert after.status is TurnStatus.NEEDS_CLARIFICATION
        assert after.reason_code == "ambiguous_region"
        assert after.clarification["kind"] == "region"
        assert after.rewritten_question == AMBIGUOUS
        assert steps[0] == ("rewrite", "running")
        assert ("rewrite", "done") in steps
        assert steps[-1] == ("decide", "waiting")

    def test_a_refusal_after_no_carries_no_rewrite(self) -> None:
        runner = AgentRunner(InMemorySaver(), rewriter=_Fake(AMBIGUOUS))
        runner.ask(MISSPELT_AMBIGUOUS, thread_id="svc-no", today=TODAY)
        result = runner.resume("svc-no", 1)
        assert result.status is TurnStatus.REFUSED
        assert result.reason_code == "region_not_found"
        assert result.rewritten_question is None


# --- through the HTTP API ------------------------------------------------------------


class TestApiCarriesTheConfirmation:
    def test_a_job_pauses_on_the_rewrite_and_clarify_answers_it(self) -> None:
        from fastapi.testclient import TestClient

        from earth_agent.api.app import create_app
        from earth_agent.api.settings import ApiSettings

        runner = AgentRunner(InMemorySaver(), rewriter=_Fake(AMBIGUOUS))
        app = create_app(
            ApiSettings(
                job_execution="inline",
                environment="test",
                database_url="sqlite://",
                submits_per_minute=10_000,
                free_answers_per_month=10_000,
            ),
            runner_factory=lambda: runner,
        )
        with TestClient(app) as client:
            signup = client.post(
                "/api/auth/signup",
                json={"email": "rewrite@example.org", "password": "a long enough passphrase"},
            )
            assert signup.status_code == 201, signup.text

            job = client.post("/api/jobs", json={"question": MISSPELT_AMBIGUOUS}).json()
            assert job["status"] == "needs_clarification"
            assert job["result"]["reason_code"] == "confirm_rewrite"
            assert job["result"]["clarification"]["rewritten_question"] == AMBIGUOUS
            steps = {step["name"]: step["state"] for step in job["steps"]}
            assert steps["rewrite"] == "waiting"

            resumed = client.post(f"/api/jobs/{job['id']}/clarify", json={"choice": 0}).json()
            assert resumed["status"] == "needs_clarification"
            assert resumed["result"]["clarification"]["kind"] == "region"
            assert resumed["result"]["rewritten_question"] == AMBIGUOUS
