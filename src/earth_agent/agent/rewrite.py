"""Reword a question the rule parser could not read, with a local model - never answer it.

ADR 0037. The rule parser (ADR 0023) stays the only thing that turns a question
into a query: it does every piece of date arithmetic, picks the operation and
the baseline, and resolves the place. When it fails on wording alone - a typo
("railfall"), a word it has no rule for, a misspelt place - this module asks a
local model for one thing: the same question, reworded in plain English the
parser can read. The parser then reads the rewrite as if the user had typed it.

Three rules keep that from becoming a guess:

* **The user confirms the rewrite before anything is computed**
  (:mod:`earth_agent.agent.orchestrate` pauses on it). A misreading is caught
  by the person who asked, not discovered in a wrong answer.
* **The model may not introduce a number.** :func:`accept_rewrite` rejects any
  rewrite containing a digit sequence the original question did not contain,
  so a year, a date or a "10-year" window can only ever come from the user -
  the ADR 0010 rule that no number reaching a user passes through a model.
* **Only wording failures are sent** (:data:`REWRITABLE_CODES`). A question the
  parser read and the refusal engine refused - a future date, a farm, air
  quality - is a real refusal, and rewording it would only be a way round one.

The model call is to a local Ollama server only (the owner's decision, recorded
in ADR 0037): the question never leaves the machine. With no model configured,
or with the server down, the rewrite is simply not offered and the original
refusal stands.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable

import httpx

from earth_agent.agent.model_http import auth_headers

__all__ = [
    "REWRITABLE_CODES",
    "Rewriter",
    "accept_rewrite",
    "ollama_rewriter",
]

log = logging.getLogger(__name__)

#: Parser failures that are about wording, not about what was asked.
#: ``variable_out_of_scope`` is deliberately absent: "air quality" read
#: correctly is a refusal, and a model reworking it into "rainfall" would answer
#: a question nobody asked.
REWRITABLE_CODES: frozenset[str] = frozenset(
    {"variable_not_found", "region_not_found", "date_not_found", "query_invalid"}
)

Rewriter = Callable[[str], "str | None"]
"""``rewriter(question) -> rewrite or None``. ``None`` means "nothing to offer"
for any reason - model down, timed out, or output rejected - never an error."""

MAX_REWRITE_CHARS = 300

_DIGITS_RE = re.compile(r"\d+")
_SPACE_RE = re.compile(r"\s+")

SYSTEM_PROMPT = """\
You repair questions about rainfall and temperature in India so that a strict reader can understand them.
Rewrite the user's question as ONE short, plain English question. Output only JSON: {"question": "..."}

RULES
1. Fix spelling mistakes, including misspelt Indian district and state names.
2. Name the variable with the word "rainfall" or "temperature" ("maximum temperature" for the hottest,
   "minimum temperature" for the coldest).
3. Keep every place, date, month, year and season exactly as the user gave it.
4. NEVER add a place, year, date, month, season or period the user did not write. If one is missing,
   leave it missing.
5. Never write a number the user did not write. Keep "last year", "last monsoon" and similar words as
   written.
6. If the question is not about rainfall or temperature, return it unchanged.

EXAMPLES
user: what was average railfall in assam
{"question": "What was the average rainfall in Assam?"}
user: how much did it rain in pune durng monsoon 2023
{"question": "How much rainfall was there in Pune during the 2023 monsoon?"}
user: temprature in jaipur may 2024
{"question": "What was the temperature in Jaipur in May 2024?"}
user: hotest day in nagpur last may
{"question": "What was the maximum temperature in Nagpur last May?"}
user: air quality in delhi 2023
{"question": "air quality in delhi 2023"}
"""

_SCHEMA = {
    "type": "object",
    "properties": {"question": {"type": "string", "maxLength": MAX_REWRITE_CHARS}},
    "required": ["question"],
}


def accept_rewrite(original: str, rewrite: str | None) -> str | None:
    """The rewrite as it will be shown, or ``None`` if it must not be offered.

    Rejected: empty, too long, unchanged (nothing to confirm), or carrying a
    digit sequence the original did not - the guard that keeps the model from
    supplying a year, a date or a window length.
    """
    if not rewrite:
        return None
    cleaned = _SPACE_RE.sub(" ", rewrite).strip()
    if not cleaned or len(cleaned) > MAX_REWRITE_CHARS:
        return None
    if cleaned.casefold().rstrip("?. ") == _SPACE_RE.sub(" ", original).strip().casefold().rstrip(
        "?. "
    ):
        return None
    allowed = set(_DIGITS_RE.findall(original))
    invented = [digits for digits in _DIGITS_RE.findall(cleaned) if digits not in allowed]
    if invented:
        log.info("rewrite rejected: it introduces %s, which the question did not contain", invented)
        return None
    return cleaned


def ollama_rewriter(
    base_url: str,
    model: str,
    *,
    timeout_s: float = 60.0,
    transport: httpx.BaseTransport | None = None,
    api_key: str | None = None,
) -> Rewriter:
    """A :data:`Rewriter` backed by a local Ollama server.

    The runtime settings are ADR 0007's, measured on this model: ``think``
    off (thinking once took 468 s and returned nothing), ``keep_alive=-1``
    (a cold load costs seconds), a ``num_predict`` cap and a timeout, and the
    JSON schema passed as ``format`` so the output is well-formed by
    construction. Temperature 0: the same question should get the same
    rewrite, so the confirmation a user sees is reproducible.
    """
    timeout = httpx.Timeout(timeout_s, connect=3.0)

    def rewrite(question: str) -> str | None:
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
            "format": _SCHEMA,
            "stream": False,
            "think": False,
            "keep_alive": -1,
            "options": {"temperature": 0, "num_predict": 120},
        }
        try:
            headers = auth_headers(base_url, api_key)
            with httpx.Client(timeout=timeout, transport=transport, headers=headers) as client:
                response = client.post(f"{base_url.rstrip('/')}/api/chat", json=body)
                response.raise_for_status()
                content = response.json()["message"]["content"]
            proposed = json.loads(content)["question"]
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            # Down, slow, malformed, or an insecure URL (InsecureModelURL is a
            # ValueError): the rewrite is an offer, never a
            # requirement - the original refusal stands.
            log.warning("rewrite unavailable (%s): %s", type(error).__name__, error)
            return None
        return accept_rewrite(question, proposed if isinstance(proposed, str) else None)

    return rewrite
