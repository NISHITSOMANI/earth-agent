"""Turn a plain-English question into a validated :class:`~earth_agent.agent.schema.Query`.

The model's entire job is this one translation. It never sees data, never
computes, and never writes prose that reaches a user.

Runtime settings here are not style choices — each was forced by a measurement
recorded in `ADR 0007 <../../../docs/decisions/0007-planner-model-and-decoding.md>`_:

``think=False``
    Thinking mode turned one query into 468 seconds with empty output.
``keep_alive=-1``
    Ollama unloads after five minutes by default, and a cold load costs seconds
    the 60-second answer budget cannot spare.
``num_predict`` cap plus a timeout
    The real guard against a runaway generation. The schema bounds what *shape*
    the output takes, not how long the model spends producing it.
``format=QUERY_JSON_SCHEMA``
    Ollama's runner is llama.cpp, so this is GBNF: the output is schema-valid by
    construction. Measured no slower than unconstrained decoding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import ValidationError

from earth_agent.agent.schema import QUERY_JSON_SCHEMA, Query

DEFAULT_BASE_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen3.5:2b-q4_K_M"
DEFAULT_TIMEOUT_S = 90.0
DEFAULT_NUM_PREDICT = 200

SYSTEM_PROMPT = """\
You convert a question about Indian weather into one JSON object. Output only JSON.

FIELDS
  variable     precipitation | temperature_mean | temperature_max | temperature_min
  region       the district or state named in the question, spelled as written
  region_type  district | state | point
  start_date   YYYY-MM-DD, the first day covered
  end_date     YYYY-MM-DD, the last day covered
  operation    total | mean | max | min | timeseries | anomaly
  baseline     "YYYY-YYYY" for an anomaly, otherwise "none"

RULES
  Rainfall and rain mean precipitation. Heat, temperature and hot mean a temperature variable.
  "How much rain" over a period is total. Rainfall is never averaged unless the question says average.
  Temperature over a period is mean unless the question says hottest (max) or coldest (min).
  Any comparison to a normal, an average year, or "the last N years" is operation=anomaly.
  A named village, farm, field, address or coordinate pair is region_type=point.
  An Indian state or union territory is region_type=state. Anything else named is district.

BASELINE
  Only an anomaly has a baseline. Everything else has "none".
  "the N-year average" means the N years ENDING THE YEAR BEFORE the query year.
  A 2024 question against the 10-year average gives baseline "2014-2023", not "2015-2024".
  The baseline must end before the query year. Never let it overlap the period asked about.

INDIAN SEASONS
  Monsoon or kharif is 1 June to 30 September of that year.
  Rabi is 1 October to 31 March of the following year.
  A bare year means 1 January to 31 December.
  A bare month means its first to its last day.
"""


@dataclass(frozen=True)
class PlanResult:
    """One planning attempt, successful or not."""

    raw: dict[str, Any] | None
    query: Query | None
    error: str | None
    latency_s: float
    eval_count: int = 0
    prompt_eval_count: int = 0

    @property
    def ok(self) -> bool:
        return self.query is not None

    @property
    def tokens_per_second(self) -> float | None:
        if self.eval_count and self.latency_s > 0:
            return self.eval_count / self.latency_s
        return None


class OllamaPlanner:
    """Planner backed by a local Ollama model."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        num_predict: int = DEFAULT_NUM_PREDICT,
        system_prompt: str = SYSTEM_PROMPT,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.num_predict = num_predict
        self.system_prompt = system_prompt

    def warm_up(self) -> None:
        """Load the model before the first real request.

        A cold load is seconds of latency charged to whichever user arrives
        first. Paying it at startup instead is free.
        """
        httpx.post(
            f"{self.base_url}/api/generate",
            json={"model": self.model, "prompt": "", "keep_alive": -1},
            timeout=self.timeout_s,
        ).raise_for_status()

    def plan(self, question: str) -> PlanResult:
        """Translate one question. Never raises for a bad answer — it reports."""
        payload = {
            "model": self.model,
            "format": QUERY_JSON_SCHEMA,
            "stream": False,
            "think": False,
            "keep_alive": -1,
            "options": {"temperature": 0, "num_predict": self.num_predict},
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": question},
            ],
        }
        try:
            response = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=self.timeout_s)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            return PlanResult(None, None, f"transport: {exc}", 0.0)

        latency_s = body.get("total_duration", 0) / 1e9
        content = body.get("message", {}).get("content", "")

        try:
            raw = json.loads(content)
        except json.JSONDecodeError as exc:
            # Should be unreachable: format= makes the output schema-valid by
            # construction. If it fires, the runtime contract has changed.
            return PlanResult(None, None, f"not JSON despite format=: {exc}", latency_s)

        try:
            query = Query.model_validate(raw)
        except ValidationError as exc:
            # The expected failure mode: well-shaped, wrong meaning.
            reasons = "; ".join(e["msg"] for e in exc.errors())
            return PlanResult(
                raw,
                None,
                f"semantic: {reasons}",
                latency_s,
                body.get("eval_count", 0),
                body.get("prompt_eval_count", 0),
            )

        return PlanResult(
            raw,
            query,
            None,
            latency_s,
            body.get("eval_count", 0),
            body.get("prompt_eval_count", 0),
        )


def list_models(base_url: str = DEFAULT_BASE_URL, timeout_s: float = 10.0) -> list[str]:
    """Model tags available on the local Ollama server."""
    response = httpx.get(f"{base_url}/api/tags", timeout=timeout_s)
    response.raise_for_status()
    return [m["name"] for m in response.json().get("models", [])]


def model_licence(model: str, base_url: str = DEFAULT_BASE_URL, timeout_s: float = 30.0) -> str:
    """First line of a model's licence.

    Worth calling before adopting any model: Phase 0 research found the
    best-scoring candidate was under a non-commercial research licence, which
    nobody had checked.
    """
    response = httpx.post(f"{base_url}/api/show", json={"model": model}, timeout=timeout_s)
    response.raise_for_status()
    licence = (response.json().get("license") or "").strip()
    return licence.splitlines()[0] if licence else "(none declared)"
