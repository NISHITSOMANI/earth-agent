"""Reaching a remote model server with its token, and never over plain HTTP (ADR 0041)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from earth_agent.agent.model_http import InsecureModelURL, auth_headers
from earth_agent.agent.report import ollama_report_model
from earth_agent.agent.rewrite import ollama_rewriter

TOKEN = "s3cret-token"


@pytest.mark.parametrize(
    ("url", "key", "expected"),
    [
        ("http://localhost:11434", None, {}),
        ("http://localhost:11434", "", {}),
        ("http://localhost:11434", TOKEN, {"Authorization": f"Bearer {TOKEN}"}),
        ("http://127.0.0.1:11434", TOKEN, {"Authorization": f"Bearer {TOKEN}"}),
        ("https://203-0-113-7.sslip.io", TOKEN, {"Authorization": f"Bearer {TOKEN}"}),
        ("http://203-0-113-7.sslip.io", None, {}),  # no secret to leak
    ],
)
def test_auth_headers(url: str, key: str | None, expected: dict[str, str]) -> None:
    assert auth_headers(url, key) == expected


@pytest.mark.parametrize(
    "url", ["http://203-0-113-7.sslip.io", "http://10.0.0.5:11434", "203.0.113.7:443"]
)
def test_a_token_is_never_sent_over_plain_http_to_another_host(url: str) -> None:
    with pytest.raises(InsecureModelURL):
        auth_headers(url, TOKEN)


def _recording(reply: dict[str, Any], seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"message": {"content": json.dumps(reply)}})

    return httpx.MockTransport(handler)


class TestClientsSendTheToken:
    def test_the_rewriter(self) -> None:
        seen: list[httpx.Request] = []
        rewrite = ollama_rewriter(
            "https://model.example",
            "m",
            api_key=TOKEN,
            transport=_recording({"question": "Rainfall in Pune in 2023"}, seen),
        )
        assert rewrite("railfall in pune in 2023") == "Rainfall in Pune in 2023"
        assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"
        assert str(seen[0].url) == "https://model.example/api/chat"

    def test_the_report_model(self) -> None:
        seen: list[httpx.Request] = []
        model = ollama_report_model(
            "https://model.example",
            "m",
            api_key=TOKEN,
            transport=_recording({"analyses": []}, seen),
        )
        model.plan({"options": [{"name": "wettest_day"}]})
        assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"
        assert TOKEN not in repr(model)

    def test_no_token_no_header(self) -> None:
        seen: list[httpx.Request] = []
        rewrite = ollama_rewriter(
            "http://localhost:11434",
            "m",
            transport=_recording({"question": "Rainfall in Pune in 2023"}, seen),
        )
        rewrite("railfall in pune in 2023")
        assert "Authorization" not in seen[0].headers


class TestAnInsecureURLMakesNoRequest:
    def test_the_rewriter_falls_back(self) -> None:
        seen: list[httpx.Request] = []
        rewrite = ollama_rewriter(
            "http://203-0-113-7.sslip.io",
            "m",
            api_key=TOKEN,
            transport=_recording({"question": "x"}, seen),
        )
        assert rewrite("railfall in pune in 2023") is None
        assert seen == []

    def test_the_report_model_falls_back(self) -> None:
        seen: list[httpx.Request] = []
        model = ollama_report_model(
            "http://203-0-113-7.sslip.io",
            "m",
            api_key=TOKEN,
            transport=_recording({"analyses": []}, seen),
        )
        assert model.plan({"options": [{"name": "wettest_day"}]}) is None
        assert model.write({"question": "q", "slots": []}) is None
        assert seen == []


def test_the_service_passes_the_configured_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from earth_agent.agent import service
    from earth_agent.config import get_settings

    monkeypatch.setenv("EARTH_AGENT_OLLAMA_BASE_URL", "https://model.example")
    monkeypatch.setenv("EARTH_AGENT_OLLAMA_API_KEY", TOKEN)
    monkeypatch.setenv("EARTH_AGENT_REPORT_MODEL", "m")
    get_settings.cache_clear()
    try:
        reporter = service.default_reporter()
        assert reporter is not None
        (ollama,) = reporter.backend.backends  # no hosted keys set: Ollama alone
        assert ollama.api_key == TOKEN
        assert ollama.base_url == "https://model.example"
        assert TOKEN not in repr(ollama)
        # The secret is not exposed by the settings object's own repr.
        assert TOKEN not in repr(get_settings())
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
