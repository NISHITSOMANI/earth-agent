"""The agent layer's one entry point for callers outside it (task P4-01).

Everything that answers a question already exists:
:func:`~earth_agent.agent.orchestrate.build_graph` wires ``decide -> compose``
with the clarification interrupt ADR 0010 mandates, and
:func:`~earth_agent.agent.compose.compose` runs the number guard as its own
last, unskippable step. This module adds no way to produce a number. It turns
"run the graph for this question" into a call that a web service can make
without knowing LangGraph exists:

* :meth:`AgentRunner.ask` starts a question on a fresh thread id.
* :meth:`AgentRunner.resume` answers a pending clarification on that thread.
* Both report each graph node as it starts and finishes (``on_step``), which
  is the real progress a client sees - there is no invented progress bar.
* Both return a :class:`TurnResult`: plain JSON-safe data, the same shape a
  stored answer, an HTTP response and a test all read.

**Why LangGraph is imported lazily here, and only here.** ADR 0010 confines
LangGraph to ``earth_agent.agent``; ``tests/test_spec.py`` enforces that both
statically (no ``import langgraph`` outside this package) and at runtime (no
module outside it may *load* LangGraph as an import side effect). The API
package sits outside ``earth_agent.agent`` and must reach the graph through
it, not around it. Importing :mod:`~earth_agent.agent.orchestrate` at the top
of this module would make ``import earth_agent.api`` load LangGraph, DuckDB and
the whole engine just to answer a health check - which matters doubly on a
serverless host (ADR 0008) whose cold start is paid per idle period. So the
graph is built on first use, inside :class:`AgentRunner`, and the API's own
modules never name ``orchestrate``, ``compose`` or the engine at all (pinned by
``tests/test_api_layering.py``).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import threading
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

__all__ = [
    "STEPS",
    "AgentRunner",
    "ExploreFailure",
    "ReproductionMismatch",
    "StepInfo",
    "TurnResult",
    "TurnStatus",
    "default_reporter",
    "default_rewriter",
    "explore_check_map_request",
    "explore_district",
    "explore_districts",
    "explore_has_district",
    "explore_map",
    "explore_options",
    "explore_profile_variables",
    "explore_stamp",
    "export_reproduction",
    "freshness_summary",
    "open_checkpointer",
    "store_present",
]


@dataclass(frozen=True, slots=True)
class StepInfo:
    """One graph node, as a person watching progress should see it."""

    name: str
    label: str


#: The graph's real nodes, in order. A client shows exactly these - see
#: :func:`~earth_agent.agent.orchestrate.build_graph`. ``compose`` covers
#: compute, verify, compose and the number guard, because that is one node
#: (one call to :func:`~earth_agent.agent.compose.compose`); splitting it into
#: four labels here would report progress nothing actually measured.
STEPS: tuple[StepInfo, ...] = (
    StepInfo("decide", "Reading the question and checking it can be answered"),
    StepInfo("rewrite", "Rewording an unclear question with an AI model"),
    StepInfo("compose", "Computing from NASA data, verifying it, and checking every number"),
    StepInfo("report", "Writing a report with an AI model (the app fills in every number)"),
)

StepCallback = Callable[[str, str], None]
"""``on_step(step_name, state)`` with ``state`` one of ``"running"``, ``"done"``,
or ``"waiting"`` (paused on a clarification the user must answer)."""


class TurnStatus(StrEnum):
    """What one turn of the graph ended as - the four outcomes the CLI's exit
    codes already distinguish (ADR 0027), so a caller never has to infer
    "answered" from the presence of prose."""

    ANSWERED = "answered"
    REFUSED = "refused"
    #: In scope, but :func:`compose` withheld the number (backfill not caught
    #: up, a verifier rejection, an untraceable number).
    CANNOT_ANSWER = "cannot_answer"
    NEEDS_CLARIFICATION = "needs_clarification"


@dataclass(frozen=True, slots=True)
class TurnResult:
    """One graph turn's outcome, as plain JSON-safe data.

    ``answer`` is set only for :attr:`TurnStatus.ANSWERED` and holds what
    :class:`~earth_agent.agent.compose.Answer` held - prose, facts, caveats,
    limitations, chart data, map identifiers and the provenance card - copied
    from graph state, never recomputed or reformatted.
    """

    status: TurnStatus
    reason_code: str = ""
    message: str = ""
    suggested_alternative: str | None = None
    clarification: dict[str, Any] | None = None
    answer: dict[str, Any] | None = None
    spec: dict[str, Any] | None = None
    caveat_codes: list[str] = field(default_factory=list)
    #: ADR 0037: the reworded question this turn was decided on, set only
    #: once the user confirmed it - so an answer always says which wording
    #: it actually answers.
    rewritten_question: str | None = None
    #: ADR 0039: a question offered in place of a refused one, ready to ask.
    suggested_question: str | None = None

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        return data


def _answer_from_state(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "prose": state.get("answer_prose", ""),
        "confidence": state.get("answer_confidence", ""),
        "facts": dict(state.get("answer_facts", {})),
        "caveats": list(state.get("answer_caveats", [])),
        "limitation_texts": list(state.get("answer_limitation_texts", [])),
        "chart_data": list(state.get("answer_chart_data", [])),
        "baseline_chart_data": dict(state.get("answer_baseline_chart_data", {})),
        "baseline_values": dict(state.get("answer_baseline_values", {})),
        "chart_meta": dict(state.get("answer_chart_meta", {})),
        "map_data": dict(state.get("answer_map_data", {})),
        "provenance": state.get("answer_provenance"),
        "provenance_note": state.get("answer_provenance_note"),
        "report": state.get("answer_report"),
        "compare_chart_data": list(state.get("answer_compare_chart_data", [])),
    }


def _result_from_state(state: dict[str, Any], interrupt_value: Any) -> TurnResult:
    rewritten = state.get("rewritten_question") if state.get("rewrite_confirmed") else None
    if interrupt_value is not None:
        kind = interrupt_value.get("kind", "region")
        clarification = {
            "kind": kind,
            "question": interrupt_value["clarification_question"],
            "options": list(interrupt_value["options"]),
        }
        if kind == "rewrite":
            clarification["rewritten_question"] = interrupt_value["rewritten_question"]
        return TurnResult(
            status=TurnStatus.NEEDS_CLARIFICATION,
            reason_code="confirm_rewrite" if kind == "rewrite" else "ambiguous_region",
            message=interrupt_value["clarification_question"],
            clarification=clarification,
            spec=state.get("spec") if kind != "rewrite" else None,
            rewritten_question=rewritten,
        )

    common = {
        "rewritten_question": rewritten,
        "reason_code": state.get("reason_code", ""),
        "message": state.get("message", ""),
        "suggested_alternative": state.get("suggested_alternative"),
        "suggested_question": state.get("suggested_question"),
        "spec": state.get("spec"),
        "caveat_codes": list(state.get("caveat_codes", [])),
    }
    if state.get("answer_ok") is True:
        return TurnResult(status=TurnStatus.ANSWERED, answer=_answer_from_state(state), **common)
    if state.get("answer_ok") is False:
        # compose_node relabels a withheld answer's outcome "refuse" (the
        # structural repair/refuse edge, ADR 0029); answer_ok=False is what
        # tells it apart from a refusal decided before any data was read.
        return TurnResult(status=TurnStatus.CANNOT_ANSWER, **common)
    return TurnResult(status=TurnStatus.REFUSED, **common)


class AgentRunner:
    """Runs questions through the orchestration graph, one thread id per conversation.

    Thread-safe: the compiled graph is built once, on first use, under a lock,
    and LangGraph keys all state by thread id, so concurrent turns on
    different thread ids do not interact.
    """

    def __init__(
        self,
        checkpointer: Any,
        rewriter: Callable[[str], str | None] | None = None,
        reporter: Any = None,
    ) -> None:
        if checkpointer is None:
            # Without a checkpointer a clarification can never be resumed -
            # the graph would have nowhere to keep the paused question.
            raise ValueError("AgentRunner needs a checkpointer; see open_checkpointer()")
        self._checkpointer = checkpointer
        self._rewriter = rewriter
        #: A :class:`~earth_agent.agent.report.ReportModel` (ADR 0038), typed
        #: loosely so this module need not import the report module eagerly.
        self._reporter = reporter
        self._graph: Any = None
        self._lock = threading.Lock()

    def _compiled(self) -> Any:
        with self._lock:
            if self._graph is None:
                from earth_agent.agent.orchestrate import build_graph

                self._graph = build_graph(
                    checkpointer=self._checkpointer,
                    rewriter=self._rewriter,
                    reporter=self._reporter,
                )
            return self._graph

    def ask(
        self,
        question: str,
        *,
        thread_id: str,
        today: dt.date,
        on_step: StepCallback | None = None,
    ) -> TurnResult:
        """Run ``question`` from the start on ``thread_id``."""
        return self._run(
            {"question": question, "today": today.isoformat()}, thread_id, on_step or _ignore
        )

    def resume(
        self, thread_id: str, choice: int, *, on_step: StepCallback | None = None
    ) -> TurnResult:
        """Answer the clarification pending on ``thread_id`` with option index ``choice``.

        ``choice`` is passed to the graph as given; validating it against the
        options actually offered is :func:`~earth_agent.agent.orchestrate.decide_node`'s
        job (it refuses, never guesses, on an index that was not offered, and
        on a ``bool``). Not re-checked here, so there is one rule, not two.
        """
        from langgraph.types import Command

        return self._run(Command(resume=choice), thread_id, on_step or _ignore)

    def _run(self, graph_input: Any, thread_id: str, on_step: StepCallback) -> TurnResult:
        graph = self._compiled()
        config = {"configurable": {"thread_id": thread_id}}
        interrupt_value: Any = None

        # A resume starts at the node that paused: "confirm" (shown as the
        # rewrite step, which is what the user is answering) or "decide".
        paused_on = self._paused_node(graph, config) if not isinstance(graph_input, dict) else None
        on_step("rewrite" if paused_on == "confirm" else "decide", "running")
        for update in graph.stream(graph_input, config=config, stream_mode="updates"):
            for node, payload in update.items():
                if node == "__interrupt__":
                    # The node paused mid-run to ask the user; it has not
                    # finished, and is not still computing either.
                    interrupt_value = payload[0].value
                    kind = interrupt_value.get("kind", "region")
                    on_step("rewrite" if kind == "rewrite" else "decide", "waiting")
                    continue
                # "confirm" is the second half of the rewrite step: the
                # user's yes/no, not a step of its own.
                on_step("rewrite" if node == "confirm" else node, "done")
                next_step = (payload or {}).get("next_step")
                if next_step in ("compose", "rewrite", "decide", "report"):
                    on_step(next_step, "running")

        state = dict(graph.get_state(config).values)
        return _result_from_state(state, interrupt_value)

    @staticmethod
    def _paused_node(graph: Any, config: dict[str, Any]) -> str | None:
        pending = graph.get_state(config).next
        return pending[0] if pending else None


def _ignore(_step: str, _state: str) -> None:
    return None


def _secret(value: Any) -> str | None:
    return value.get_secret_value() if value is not None else None


def _backends(settings: Any, ollama_model: str | None, ollama_timeout: float) -> list[Any]:
    """The configured model backends for one step, in ``llm_order`` (ADR 0042)."""
    from earth_agent.agent.llm import OllamaBackend, OpenAICompatBackend

    backends: list[Any] = []
    for name in (part.strip().lower() for part in settings.llm_order.split(",")):
        if name == "gemini" and _secret(settings.gemini_api_key):
            backends.append(
                OpenAICompatBackend(
                    "Gemini",
                    settings.gemini_base_url,
                    settings.gemini_model,
                    _secret(settings.gemini_api_key),
                    timeout_s=settings.llm_timeout_seconds,
                )
            )
        elif name == "groq" and _secret(settings.groq_api_key):
            # GPT-OSS is a reasoning model: low effort keeps it fast, and the
            # reasoning is not part of the reply this code reads.
            extra = {"reasoning_effort": "low"} if "gpt-oss" in settings.groq_model else {}
            backends.append(
                OpenAICompatBackend(
                    "Groq",
                    settings.groq_base_url,
                    settings.groq_model,
                    _secret(settings.groq_api_key),
                    timeout_s=settings.llm_timeout_seconds,
                    extra=extra,
                )
            )
        elif name == "ollama" and ollama_model:
            backends.append(
                OllamaBackend(
                    settings.ollama_base_url,
                    ollama_model,
                    timeout_s=ollama_timeout,
                    api_key=_secret(settings.ollama_api_key),
                )
            )
    return backends


def default_rewriter() -> Callable[[str], str | None] | None:
    """The question rewriter this deployment is configured for, or ``None`` (ADR 0037, 0042).

    Built from ``llm_order``: the free Gemini and Groq tiers when their keys
    are set, then a local or self-hosted Ollama when ``EARTH_AGENT_REWRITE_MODEL``
    is. Nothing configured - or ``EARTH_AGENT_AI_REWRITE=false`` - and the graph
    has no rewrite step at all.
    """
    from earth_agent.config import get_settings

    settings = get_settings()
    backends = _backends(settings, settings.rewrite_model, settings.rewrite_timeout_seconds)
    if not settings.ai_rewrite or not backends:
        return None
    from earth_agent.agent.llm import Chain
    from earth_agent.agent.rewrite import backend_rewriter

    return backend_rewriter(Chain(backends))


def default_reporter() -> Any:
    """The report model this deployment is configured for, or ``None`` (ADR 0038, 0042).

    The same chain as :func:`default_rewriter`, with ``EARTH_AGENT_REPORT_MODEL``
    for the Ollama link. Nothing configured - or ``EARTH_AGENT_AI_REPORT=false``
    - and an answer has only the composed answer it always had.
    """
    from earth_agent.config import get_settings

    settings = get_settings()
    backends = _backends(settings, settings.report_model, settings.report_timeout_seconds)
    if not settings.ai_report or not backends:
        return None
    from earth_agent.agent.llm import Chain
    from earth_agent.agent.report import backend_report_model

    return backend_report_model(Chain(backends))


@contextlib.contextmanager
def open_checkpointer(url: str) -> Iterator[Any]:
    """The checkpoint store ``url`` names, open for the life of the ``with`` block.

    * ``memory`` - in-process only. A clarification can be resumed only by the
      same process, so this suits tests and a single long-lived server, not a
      host that may route the resume to a different instance.
    * ``sqlite:///<path>`` - :func:`~earth_agent.agent.orchestrate.open_checkpointer`,
      the P3-09 audit trail. Survives restarts on one machine.
    * ``postgres://`` / ``postgresql://`` (P4-13) - LangGraph's Postgres saver,
      shared by every instance of a serverless deployment, so a clarification
      paused on one instance can be resumed on another (the gap ADR 0033 left
      open). A small pool that checks each connection before use, because a
      scaled-to-zero Neon database drops idle connections; ``prepare_threshold=None``
      (never prepare) because a pooled endpoint (PgBouncer) may hand each
      transaction a different server connection. Note ``0`` would mean the
      opposite - prepare every statement - a mistake caught before this
      first ran against a real Postgres.

    Anything else is refused rather than guessed at.
    """
    if url == "memory":
        from langgraph.checkpoint.memory import InMemorySaver

        yield InMemorySaver()
        return
    if url.startswith("sqlite:///"):
        from earth_agent.agent.orchestrate import open_checkpointer as _open_sqlite

        with _open_sqlite(Path(url.removeprefix("sqlite:///"))) as saver:
            yield saver
        return
    if url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            "postgresql://" + url.split("://", 1)[1],
            min_size=0,
            max_size=2,
            open=True,
            check=ConnectionPool.check_connection,
            kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
        )
        try:
            saver = PostgresSaver(pool)
            saver.setup()  # idempotent: creates LangGraph's tables on first use
            yield saver
        finally:
            pool.close()
        return
    raise ValueError(
        f"unsupported checkpoint url {url!r}: expected 'memory', 'sqlite:///<path>' or a "
        "postgresql:// URL"
    )


#: The products the served answers read. Both must be present for the service
#: to answer the rainfall and temperature questions it is scoped to.
_SERVED_PRODUCTS = ("GPM_3IMERGDL", "M2SDNXSLV")


def store_present() -> bool:
    """Whether the derived store the engine reads is on this machine at all.

    A file-existence check only - no DuckDB, no Parquet read - so a health
    check can report it cheaply. "Present" is not "fresh": freshness is
    :mod:`earth_agent.data.freshness`'s question, not this one.
    """
    from earth_agent.config import get_settings

    settings = get_settings()
    if settings.store_url:
        # Served from a published mirror (ADR 0036): fetched per file on first
        # use. Whether the mirror is reachable is the status page's question
        # (freshness_summary reads through it), not the cheap health check's.
        return True
    store = settings.derived_dir / "store"
    return all((store / product / "days.parquet").is_file() for product in _SERVED_PRODUCTS)


class ReproductionMismatch(Exception):
    """Today's store no longer yields the daily values a stored answer showed."""


def _points(series: Any) -> list[dict[str, Any]]:
    return [{"date": day.isoformat(), "value": value} for day, value in series]


def export_reproduction(spec: dict[str, Any], answer: dict[str, Any], fmt: str) -> str:
    """The P2-09 notebook (``ipynb``) or script (``py``) that reproduces a stored answer.

    The exporter needs the engine's own result object, which a stored answer
    does not keep (ADR 0033 stores what was *said*). So the spec is re-run -
    through the same :func:`~earth_agent.engine.analysis.analyse` the answer
    came from - and the export is produced **only if** every daily value the
    fresh run read equals, exactly, what the stored answer showed (its
    ``chart_data``, and each baseline window's series for an anomaly). The
    daily inputs determine the result, so equal inputs mean the notebook
    reproduces the very number the user was given.

    If the store has changed since - a rebuild, Final data replacing Late, a
    backfill reaching a baseline year - this raises :class:`ReproductionMismatch`
    rather than handing over a notebook for a *different* computation under
    the stored answer's name. That is the same honesty rule the notebook
    itself follows on rerun (ADR 0021), applied one step earlier.
    """
    if fmt not in ("ipynb", "py"):
        raise ValueError(f"unknown export format {fmt!r}")
    from earth_agent.engine.analysis import analyse
    from earth_agent.engine.notebook import export_notebook, export_script
    from earth_agent.engine.spec import QuerySpec

    try:
        result = analyse(QuerySpec.model_validate(spec))
    except Exception as error:  # an EngineError, a StoreError, a spec this build rejects
        raise ReproductionMismatch(
            f"the computation could not be re-run against the current data store ({error})"
        ) from error
    if _points(result.series) != answer.get("chart_data"):
        raise ReproductionMismatch(
            "the data store has changed since this answer was given, so a notebook built today "
            "would reproduce a different computation"
        )
    if result.anomaly is not None:
        fresh = {str(w.year): _points(w.series) for w in result.anomaly.windows}
        if fresh != answer.get("baseline_chart_data"):
            raise ReproductionMismatch(
                "the baseline years' data has changed since this answer was given, so a notebook "
                "built today would reproduce a different computation"
            )
    return export_notebook(result) if fmt == "ipynb" else export_script(result)


def freshness_summary() -> list[dict[str, Any]]:
    """How current each served product's store is, as the freshness monitor last
    recorded it (P1-09) - for the public status page (P4-12).

    Read, never recomputed: the monitor's own status, message and dates, minus
    the full list of missing days (a count is enough for a status page). A
    product with no report on disk is reported as ``unknown``, never silently
    left out - "we could not find out" is not "fine".
    """
    from earth_agent.data.freshness import read_freshness

    summary: list[dict[str, Any]] = []
    for product in _SERVED_PRODUCTS:
        report = read_freshness(product)
        if report is None:
            summary.append(
                {"product": product, "status": "unknown", "message": "no freshness report found"}
            )
            continue
        entry = report.as_dict()
        entry.pop("missing_days", None)
        summary.append(entry)
    return summary


# --- the explorer (ADR 0043) -----------------------------------------------------------
#
# The map and the district pages. Every figure they carry is a composed
# answer's (earth_agent.agent.explore), so the API reaches them through this
# facade like everything else, and nothing here computes. Imported lazily, as
# the rest of this module is: a page that only lists names loads no engine.


class ExploreFailure(ValueError):
    """An explorer request that cannot be answered, with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@contextlib.contextmanager
def _explore_errors() -> Iterator[None]:
    from earth_agent.agent.explore import ExploreError

    try:
        yield
    except ExploreError as error:
        raise ExploreFailure(error.code, str(error)) from None


def explore_options() -> dict[str, Any]:
    """The variables, period kinds and years the map can show."""
    from earth_agent.agent.explore import options

    return options()


def explore_map(variable: str, kind: str, year: int, month: int | None) -> dict[str, Any]:
    """Every district's answer for one variable and period, as JSON."""
    from earth_agent.agent.explore import map_layer, parse_variable

    with _explore_errors():
        return map_layer(parse_variable(variable), kind, year, month).to_json()


def explore_check_map_request(variable: str, kind: str, month: int | None) -> str:
    """The canonical variable name, or an :class:`ExploreFailure` naming what is wrong."""
    from earth_agent.agent.explore import PERIOD_KINDS, parse_variable

    with _explore_errors():
        parsed = parse_variable(variable)
    if kind not in PERIOD_KINDS:
        raise ExploreFailure(
            "bad_period_kind", f"the period must be one of {', '.join(PERIOD_KINDS)}"
        )
    if kind == "month" and month is None:
        raise ExploreFailure("bad_month", "a month map needs a month from 1 to 12")
    return parsed.value


def explore_districts() -> list[dict[str, Any]]:
    """Every district's id, name, state and whether it is answerable. Names, no figures."""
    from earth_agent.data.boundaries import get_district_index

    index = get_district_index()
    return [
        {
            "district_id": d.district_id,
            "name": d.name,
            "state": d.state,
            "answerable": d.status.answerable,
        }
        for d in sorted(index, key=lambda d: (d.state, d.name))
    ]


def explore_has_district(district_id: str) -> bool:
    from earth_agent.data.boundaries import get_district_index

    return district_id in get_district_index()


def explore_district(district_id: str) -> dict[str, Any]:
    """One district's page, as JSON."""
    from earth_agent.agent.explore import district_profile

    with _explore_errors():
        return district_profile(district_id)


def explore_stamp(variables: tuple[str, ...]) -> str:
    """What explorer pages for ``variables`` are built from: each store's newest day and
    the boundary vintage. A page built from a different stamp is out of date."""
    from earth_agent.agent.explore import parse_variable, store_latest_day
    from earth_agent.data.boundaries import get_district_index

    days = [str(store_latest_day(parse_variable(v))) for v in variables]
    vintage = get_district_index().vintage.get("vintage", "")
    return f"{'|'.join(days)}|{vintage}"


def explore_profile_variables() -> tuple[str, ...]:
    from earth_agent.agent.explore import PROFILE_VARIABLES

    return tuple(v.value for v in PROFILE_VARIABLES)
