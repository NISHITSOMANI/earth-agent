"""Model backends and the fallback chain: Gemini, Groq, Ollama, in order (ADR 0042)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from earth_agent.agent.llm import (
    Chain,
    OllamaBackend,
    OpenAICompatBackend,
    RateLimited,
    parse_json_object,
)
from earth_agent.agent.report import backend_report_model
from earth_agent.agent.rewrite import backend_rewriter

SCHEMA = {
    "type": "object",
    "properties": {"question": {"type": "string"}},
    "required": ["question"],
}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('Here it is: {"a": 1} hope that helps', {"a": 1}),
        ("[1, 2]", None),
        ("not json", None),
        (None, None),
        (3, None),
    ],
)
def test_parse_json_object(text: Any, expected: Any) -> None:
    assert parse_json_object(text) == expected


def _openai_reply(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _backend(handler, **kwargs) -> OpenAICompatBackend:
    return OpenAICompatBackend(
        "Gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
        "gemini-flash-lite-latest",
        "key-123",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


class TestOpenAICompatBackend:
    def test_the_request(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=_openai_reply('{"question": "Rainfall in Pune?"}'))

        backend = _backend(handler, extra={"reasoning_effort": "low"})
        assert backend.chat_json("sys", "user", SCHEMA, max_tokens=50) == {
            "question": "Rainfall in Pune?"
        }
        request = seen[0]
        assert (
            str(request.url)
            == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        )
        assert request.headers["Authorization"] == "Bearer key-123"
        body = json.loads(request.content)
        assert body["model"] == "gemini-flash-lite-latest"
        assert body["temperature"] == 0
        assert body["max_tokens"] == 50
        assert body["reasoning_effort"] == "low"
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["schema"] == SCHEMA
        assert [m["role"] for m in body["messages"]] == ["system", "user"]
        assert backend.name == "gemini-flash-lite-latest (Gemini)"
        assert "key-123" not in repr(backend)

    def test_no_structured_output_falls_back_to_json_mode(self) -> None:
        bodies: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            if len(bodies) == 1:
                return httpx.Response(
                    400, json={"error": "response_format json_schema unsupported"}
                )
            return httpx.Response(200, json=_openai_reply('```json\n{"question": "x"}\n```'))

        assert _backend(handler).chat_json("sys", "u", SCHEMA, max_tokens=10) == {"question": "x"}
        assert bodies[1]["response_format"] == {"type": "json_object"}
        assert json.dumps(SCHEMA) in bodies[1]["messages"][0]["content"]

    def test_an_overloaded_service_is_retried_once(self) -> None:
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            if len(calls) == 1:
                return httpx.Response(503, json={"error": "overloaded"})
            return httpx.Response(200, json=_openai_reply('{"question": "ok"}'))

        backend = _backend(handler)
        backend.retry_after_s = 0
        assert backend.chat_json("s", "u", SCHEMA, max_tokens=10) == {"question": "ok"}
        assert len(calls) == 2

    def test_a_service_still_down_after_the_retry_is_none(self) -> None:
        calls: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(503, json={"error": "overloaded"})

        backend = _backend(handler)
        backend.retry_after_s = 0
        assert backend.chat_json("s", "u", SCHEMA, max_tokens=10) is None
        assert len(calls) == 2

    def test_a_limit_is_raised_not_swallowed(self) -> None:
        backend = _backend(lambda request: httpx.Response(429, json={"error": "rate limit"}))
        with pytest.raises(RateLimited):
            backend.chat_json("s", "u", SCHEMA, max_tokens=10)

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(200, json={"choices": []}),
            httpx.Response(200, json=_openai_reply("no json here")),
            httpx.Response(200, text="<html>"),
        ],
    )
    def test_a_failure_is_none(self, response: httpx.Response) -> None:
        assert _backend(lambda request: response).chat_json("s", "u", SCHEMA, max_tokens=10) is None

    def test_a_timeout_is_none(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow", request=request)

        assert _backend(handler).chat_json("s", "u", SCHEMA, max_tokens=10) is None


class Scripted:
    """A backend that replays scripted outcomes: a dict, None, or 'limit'."""

    def __init__(self, name: str, *outcomes: Any) -> None:
        self.name = name
        self.outcomes = list(outcomes)
        self.calls = 0

    def chat_json(self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome == "limit":
            raise RateLimited(self.name)
        return outcome


class TestChain:
    def test_the_first_answer_wins(self) -> None:
        first, second = Scripted("gemini", {"a": 1}), Scripted("groq", {"a": 2})
        chain = Chain([first, second])
        assert chain.chat_json("s", "u", {}, max_tokens=5) == {"a": 1}
        assert second.calls == 0
        assert chain.name == "gemini"

    def test_a_failure_moves_to_the_next(self) -> None:
        chain = Chain([Scripted("gemini", None), Scripted("groq", {"a": 2})])
        assert chain.chat_json("s", "u", {}, max_tokens=5) == {"a": 2}
        assert chain.name == "groq"

    def test_a_used_up_backend_rests(self) -> None:
        gemini, groq = (
            Scripted("gemini", "limit", {"never": 1}),
            Scripted("groq", {"a": 1}, {"a": 2}),
        )
        chain = Chain([gemini, groq], cooldown_s=600)
        assert chain.chat_json("s", "u", {}, max_tokens=5) == {"a": 1}
        assert chain.chat_json("s", "u", {}, max_tokens=5) == {"a": 2}
        assert gemini.calls == 1  # not asked again while resting

    def test_a_rest_ends(self, monkeypatch: pytest.MonkeyPatch) -> None:
        clock = [1000.0]
        monkeypatch.setattr("earth_agent.agent.llm.time.monotonic", lambda: clock[0])
        gemini = Scripted("gemini", "limit", {"back": 1})
        chain = Chain([gemini, Scripted("groq", {"a": 1})], cooldown_s=600)
        chain.chat_json("s", "u", {}, max_tokens=5)
        clock[0] += 601
        assert chain.chat_json("s", "u", {}, max_tokens=5) == {"back": 1}

    def test_nothing_answers(self) -> None:
        assert (
            Chain([Scripted("a", None), Scripted("b", "limit")]).chat_json(
                "s", "u", {}, max_tokens=5
            )
            is None
        )

    def test_an_empty_chain_is_a_mistake(self) -> None:
        with pytest.raises(ValueError):
            Chain([])


class TestStepsOnAChain:
    def test_the_rewriter_uses_the_chain(self) -> None:
        rewrite = backend_rewriter(
            Chain(
                [
                    Scripted("gemini", "limit"),
                    Scripted("groq", {"question": "Rainfall in Pune in 2023?"}),
                ]
            )
        )
        assert rewrite("railfall in pune in 2023") == "Rainfall in Pune in 2023?"

    def test_the_rewriter_still_rejects_an_invented_year(self) -> None:
        rewrite = backend_rewriter(Scripted("gemini", {"question": "Rainfall in Pune in 2021?"}))
        assert rewrite("railfall in pune") is None

    def test_a_single_rate_limited_backend_is_no_rewrite(self) -> None:
        assert backend_rewriter(Scripted("gemini", "limit"))("railfall in pune") is None

    def test_the_report_names_the_model_that_wrote_it(self) -> None:
        chain = Chain(
            [Scripted("gemini", "limit"), Scripted("groq", {"analyses": ["wettest_day"]})]
        )
        model = backend_report_model(chain)
        assert model.plan({"options": [{"name": "wettest_day"}]}) == ["wettest_day"]
        assert model.name == "groq"


def test_ollama_backend_raises_a_limit() -> None:
    backend = OllamaBackend(
        "http://localhost:11434", "m", transport=httpx.MockTransport(lambda r: httpx.Response(429))
    )
    with pytest.raises(RateLimited):
        backend.chat_json("s", "u", {}, max_tokens=5)


class TestServiceBuildsTheChain:
    @pytest.fixture
    def settings_env(self, monkeypatch: pytest.MonkeyPatch):
        from earth_agent.config import get_settings

        def apply(**env: str):
            for key, value in env.items():
                monkeypatch.setenv(f"EARTH_AGENT_{key}", value)
            get_settings.cache_clear()

        yield apply
        monkeypatch.undo()
        get_settings.cache_clear()

    def test_gemini_then_groq_then_local(self, settings_env) -> None:
        from earth_agent.agent import service

        settings_env(GEMINI_API_KEY="g", GROQ_API_KEY="q", REPORT_MODEL="qwen")
        chain = service.default_reporter().backend
        assert [b.name for b in chain.backends] == [
            "gemini-flash-lite-latest (Gemini)",
            "openai/gpt-oss-20b (Groq)",
            "qwen",
        ]
        assert chain.backends[1].extra == {"reasoning_effort": "low"}
        assert chain.backends[0].extra == {}

    def test_order_is_a_setting_and_missing_keys_are_skipped(self, settings_env) -> None:
        from earth_agent.agent import service

        settings_env(GROQ_API_KEY="q", LLM_ORDER="groq,gemini")
        chain = service.default_reporter().backend
        assert [b.name for b in chain.backends] == ["openai/gpt-oss-20b (Groq)"]

    def test_a_step_can_be_switched_off(self, settings_env) -> None:
        from earth_agent.agent import service

        settings_env(GEMINI_API_KEY="g", AI_REPORT="false")
        assert service.default_reporter() is None
        assert service.default_rewriter() is not None

    def test_nothing_configured_is_no_ai(self, settings_env) -> None:
        from earth_agent.agent import service

        settings_env()
        assert service.default_reporter() is None
        assert service.default_rewriter() is None
