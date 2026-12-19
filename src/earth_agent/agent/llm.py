"""Where the agent's language-model calls go: one or more backends, tried in order (ADR 0042).

Both model steps - rewording an unreadable question (ADR 0037) and writing the
report around an answer (ADR 0038) - need the same thing from a model: a
system prompt and a user message in, one JSON object out. This module gives
them that through a :class:`Backend`, and a :class:`Chain` of backends:

* :class:`OllamaBackend` - a local Ollama (``/api/chat``), or the project's own
  server behind a token (ADR 0041).
* :class:`OpenAICompatBackend` - any service speaking the OpenAI Chat
  Completions API. Google's Gemini API and Groq both do, at their own base
  URLs, with a bearer key. Their free tiers need no card and are always on.
* :class:`Chain` - tries each backend in order and moves to the next when one
  fails: a daily or per-minute limit (HTTP 429), a server error, a timeout,
  unusable output. A backend that answered 429 is skipped for a while, so a
  used-up free tier costs one failed call, not one per question.

A failure everywhere returns ``None``, and each step treats ``None`` the way it
always has: no rewrite is offered, no report is written, and the plain computed
answer stands. Nothing here sees or produces a number shown to a user; every
figure is still filled in and checked by the app (ADR 0010).

**What leaves this machine:** only the prompt text - the user's question, and
for a report the slot descriptions - never an account, an email or a value.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from earth_agent.agent.model_http import auth_headers

__all__ = ["Backend", "Chain", "OllamaBackend", "OpenAICompatBackend", "parse_json_object"]

log = logging.getLogger(__name__)

#: HTTP statuses that mean "temporarily unavailable" rather than "no".
_TRANSIENT = frozenset({500, 502, 503, 504})

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_json_object(text: Any) -> dict[str, Any] | None:
    """``text`` as a JSON object, tolerating a Markdown code fence; else ``None``."""
    if not isinstance(text, str):
        return None
    cleaned = _FENCE_RE.sub("", text).strip()
    try:
        value = json.loads(cleaned)
    except ValueError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            value = json.loads(cleaned[start : end + 1])
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


class Backend(Protocol):
    """One place a model call can go."""

    #: Shown with what it wrote, e.g. "gemini-flash-lite-latest (Gemini)".
    name: str

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> dict[str, Any] | None: ...


class RateLimited(Exception):
    """The backend said 429: a per-minute or daily limit was reached."""


@dataclass
class OllamaBackend:
    """Ollama's ``/api/chat``, local or the project's own server (ADR 0041)."""

    base_url: str
    model: str
    timeout_s: float = 120.0
    api_key: str | None = field(default=None, repr=False)
    transport: httpx.BaseTransport | None = field(default=None, repr=False)

    @property
    def name(self) -> str:
        return self.model

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> dict[str, Any] | None:
        body = {
            "model": self.model,
            "stream": False,
            # ADR 0007's runtime settings: thinking off (it once took 468 s
            # and returned nothing), the model kept loaded, a token cap.
            "think": False,
            "keep_alive": -1,
            "format": schema,
            "options": {"temperature": 0, "num_predict": max_tokens},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            # InsecureModelURL is a ValueError: refused like any other failure.
            headers = auth_headers(self.base_url, self.api_key)
            with httpx.Client(
                base_url=self.base_url,
                timeout=httpx.Timeout(self.timeout_s, connect=3.0),
                transport=self.transport,
                headers=headers,
            ) as client:
                response = client.post("/api/chat", json=body)
                if response.status_code == 429:
                    raise RateLimited(self.name)
                response.raise_for_status()
                return parse_json_object(response.json()["message"]["content"])
        except RateLimited:
            raise
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            log.warning("model %s unavailable (%s): %s", self.name, type(error).__name__, error)
            return None


@dataclass
class OpenAICompatBackend:
    """An OpenAI-compatible Chat Completions endpoint: Gemini, Groq, or similar.

    Asks for the reply as a JSON schema (``response_format: json_schema``).
    A service or model that rejects that with HTTP 400 is asked once more in
    plain JSON mode, with the schema written into the system prompt instead.
    """

    provider: str
    base_url: str
    model: str
    api_key: str = field(repr=False)
    timeout_s: float = 60.0
    #: Provider-specific fields merged into the request body, e.g. a
    #: reasoning model's ``reasoning_effort``.
    extra: dict[str, Any] = field(default_factory=dict)
    transport: httpx.BaseTransport | None = field(default=None, repr=False)

    @property
    def name(self) -> str:
        return f"{self.model} ({self.provider})"

    #: Seconds before the one retry of a temporarily unavailable service.
    retry_after_s: float = 1.0

    def _post(self, client: httpx.Client, body: dict[str, Any]) -> httpx.Response:
        response = client.post("/chat/completions", json=body)
        if response.status_code in _TRANSIENT:
            # "Overloaded, try again": seen from Gemini's free tier on the
            # first live run. One quick retry before giving the turn away.
            time.sleep(self.retry_after_s)
            response = client.post("/chat/completions", json=body)
        if response.status_code == 429:
            raise RateLimited(self.name)
        return response

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> dict[str, Any] | None:
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "reply", "schema": schema},
            },
            **self.extra,
        }
        try:
            headers = auth_headers(self.base_url, self.api_key)
            with httpx.Client(
                base_url=self.base_url.rstrip("/"),
                timeout=httpx.Timeout(self.timeout_s, connect=5.0),
                transport=self.transport,
                headers=headers,
            ) as client:
                response = self._post(client, body)
                if response.status_code == 400:
                    # Structured output not supported here: plain JSON mode,
                    # with the schema spelled out for the model instead.
                    body["response_format"] = {"type": "json_object"}
                    body["messages"][0]["content"] = (
                        f"{system}\n\nReply with one JSON object matching this JSON schema, and "
                        f"nothing else:\n{json.dumps(schema)}"
                    )
                    response = self._post(client, body)
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                return parse_json_object(content)
        except RateLimited:
            raise
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
            log.warning("model %s unavailable (%s): %s", self.name, type(error).__name__, error)
            return None


class Chain:
    """Backends tried in order; the first usable reply wins (ADR 0042).

    A backend that answers 429 is skipped for :attr:`cooldown_s` seconds, so
    a free tier used up for the day is not asked again for every question.
    Thread-safe: the API runs turns on several threads at once.
    """

    def __init__(self, backends: Sequence[Backend], cooldown_s: float = 600.0) -> None:
        if not backends:
            raise ValueError("a Chain needs at least one backend")
        self.backends = tuple(backends)
        self.cooldown_s = cooldown_s
        self._resting_until: dict[int, float] = {}
        self._lock = threading.Lock()
        #: Which backend wrote the last successful reply, for attribution.
        self.last_name: str = self.backends[0].name

    @property
    def name(self) -> str:
        return self.last_name

    def _resting(self, index: int, now: float) -> bool:
        with self._lock:
            return self._resting_until.get(index, 0.0) > now

    def chat_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> dict[str, Any] | None:
        for index, backend in enumerate(self.backends):
            now = time.monotonic()
            if self._resting(index, now):
                continue
            try:
                reply = backend.chat_json(system, user, schema, max_tokens=max_tokens)
            except RateLimited:
                log.warning(
                    "model %s is rate-limited; resting it for %.0f s", backend.name, self.cooldown_s
                )
                with self._lock:
                    self._resting_until[index] = now + self.cooldown_s
                continue
            if reply is not None:
                self.last_name = backend.name
                return reply
        return None
