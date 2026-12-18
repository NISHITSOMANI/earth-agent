"""LangGraph orchestration: the human-in-the-loop interrupt ADR 0010 reserved (task P3-09).

Everything that actually answers a question already exists and is unchanged
by this module: :func:`~earth_agent.agent.refuse.decide` does "plan" and
"resolve"; :func:`~earth_agent.agent.compose.compose` does "compute", "verify"
and "compose", with the number guard wired in as its last, unskippable step
(P3-06). This module is a thin graph around those two calls - it adds no new
way to produce a number, which is the entire point: ADR 0010 confines
LangGraph to orchestration, never to anything on the numeric path, and
:func:`~tests.test_spec` (extended by this task) enforces that no module
outside this package may import it at all.

**Why a graph, concretely - the one cycle this module exists for.** Five
district names are duplicated across Indian states (Aurangabad, Pratapgarh,
Bilaspur, Hamirpur, Balrampur - ADR 0006). :func:`decide` already refuses to
guess between them; it returns ``Outcome.CLARIFY`` and stops. Turning that
into a real human-in-the-loop exchange - ask which state, then resume with
the *original* request intact rather than re-parsing a second message typed
days later - needs a graph that can pause mid-run and be handed back later
with new information. That is what :func:`langgraph.types.interrupt` and a
checkpointer are for, and nothing here could be done as a plain function call.

**Verify -> repair is a structural branch only, not an implemented strategy.**
ADR 0010's diagram draws "repair / refuse" off a failed verify check.
:func:`~earth_agent.agent.compose.compose` can already fail
(``Answer.ok is False``) for a verified-but-untrustworthy result or a number
the guard could not trace - exactly the edge the diagram names - but nothing
in the engine today knows how to *repair* that (there is no "retry with a
different baseline window" code anywhere). Pretending otherwise here would
draw a diagram, not describe a behaviour. :func:`compose_node` therefore
takes that edge to the same refusal-shaped terminal state a real refusal
reaches, carrying :attr:`~earth_agent.agent.compose.Answer.message` as the
honest reason, and the "repair" half of the branch is left for whoever
implements an actual repair strategy to wire in later - the branch exists in
the graph's shape so that work has somewhere to attach, not because this task
invented one.

**State is plain data, not live Python objects.** A :class:`GraphState` holds
only strings, numbers, dicts and lists - never a live
:class:`~earth_agent.engine.spec.QuerySpec` or
:class:`~earth_agent.agent.compose.Answer` instance. Checked directly: the
sqlite checkpointer's default serializer falls back to pickling an
unregistered type with a warning that it "will be blocked in a future
version," and a round-trip of a frozen dataclass through it was not even
faithful today (a stored ``tuple`` field came back as a ``list``, breaking
equality). An audit trail that cannot be trusted to read back what it wrote
is worse than no audit trail, so every field below is converted through
``model_dump(mode="json")``/plain dicts before it touches the checkpointer,
and reconstructed through ``model_validate``/the real domain types on the way
out - the same discipline :mod:`earth_agent.golden` already applies to its own
committed file.

**The second cycle: a reworded question, confirmed (ADR 0037).** When the rule
parser fails on wording alone (:data:`~earth_agent.agent.rewrite.REWRITABLE_CODES`)
and a rewriter is configured, ``rewrite`` asks a local model for the same
question in words the parser can read, and ``confirm`` pauses to show it to the
user. Only a "yes" sends the rewrite back through ``decide`` - the same
``decide`` every question goes through, so the parser still does all of the
date arithmetic and the model never supplies a number. A rewrite that the
refusal engine would refuse anyway is not put to the user: there is nothing to
confirm, and its refusal (naming the rewrite it read) is more useful than the
original's. The model call and the pause are separate nodes on purpose: a
resumed node re-runs from its start, and re-calling the model there could put a
different rewrite in front of the user than the one they confirmed.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from earth_agent.agent.compose import Answer, ChartPoint, compose
from earth_agent.agent.refuse import Decision, Outcome, decide, resume_clarified
from earth_agent.agent.report import ReportModel, build_report
from earth_agent.agent.rewrite import REWRITABLE_CODES, Rewriter, accept_rewrite
from earth_agent.engine.provenance import ProvenanceCard
from earth_agent.engine.spec import Period, QuerySpec
from earth_agent.paths import REPO_ROOT

__all__ = [
    "DEFAULT_CHECKPOINT_PATH",
    "ClarificationOption",
    "GraphState",
    "build_graph",
    "open_checkpointer",
    "provenance_to_json",
]

#: Runtime state, local dev/demo audit trail - not a shared or durable store.
#: A real deployment with more than one worker process would need a shared
#: checkpoint backend (e.g. a hosted Postgres saver), out of scope here; see
#: the ADR. Gitignored like any other local runtime artifact, never `data/`
#: (that directory is reproducible-from-code only, per the repo's own rule).
DEFAULT_CHECKPOINT_PATH = REPO_ROOT / ".cache" / "orchestrate_checkpoints.sqlite3"


class ClarificationOption(TypedDict):
    """One candidate place, as shown to whoever must pick between them."""

    index: int
    label: str
    name: str
    type: str
    state: str | None


class GraphState(TypedDict, total=False):
    """Everything the graph carries between nodes, and across a checkpoint.

    Every value is JSON-safe (see the module docstring) so a
    :class:`~langgraph.checkpoint.sqlite.SqliteSaver` can persist and reload
    it faithfully, in a fresh process, from nothing but a thread id.
    """

    question: str
    #: ISO date. ``dt.date`` itself is not guaranteed JSON-safe across every
    #: serializer path, so it is stored as the string :func:`decide` already
    #: accepts back via ``dt.date.fromisoformat``.
    today: str

    outcome: str
    reason_code: str
    message: str
    suggested_alternative: str | None
    #: ``QuerySpec.model_dump(mode="json")``. Set for ALLOW and CLARIFY (the
    #: not-yet-resolved spec, needed to resume); ``None`` for REFUSE.
    spec: dict[str, Any] | None
    caveat_codes: list[str]
    #: ADR 0039: ``{"start": ISO, "end": ISO}`` of the period the question
    #: compares with, or ``None``.
    compare_period: dict[str, str] | None
    #: ADR 0039: a question offered in place of a refused one (never asked
    #: on the user's behalf), or ``None``.
    suggested_question: str | None

    clarification_question: str | None
    clarification_options: list[ClarificationOption]

    #: Which node runs next: ``compose``, ``rewrite``, ``confirm``, ``decide``
    #: or ``end``. Written by each node, read by the routers, and by
    #: :mod:`earth_agent.agent.service` to mark a step running before it starts.
    next_step: str
    #: ADR 0037. ``rewrite_tried`` stops a second rewrite of a rewrite;
    #: ``rewritten_question`` is what the model proposed (after
    #: :func:`~earth_agent.agent.rewrite.accept_rewrite`); ``rewrite_confirmed``
    #: is ``True`` only once the user said yes, and only then does ``decide``
    #: read the rewrite instead of the question.
    rewrite_tried: bool
    rewritten_question: str | None
    rewrite_confirmed: bool

    #: ``None`` before compose() runs; ``True``/``False`` after. A failure is
    #: reported through the shared ``reason_code``/``message`` fields above
    #: (the same ones a REFUSE from :func:`~earth_agent.agent.refuse.decide`
    #: uses), not a separate set - found by adversarial review: this module
    #: used to declare its own unused ``answer_reason_code``/``answer_message``
    #: fields that nothing ever wrote to, which would have misled a caller
    #: reading the ``TypedDict`` into looking in the wrong place.
    answer_ok: bool | None
    answer_prose: str
    answer_confidence: str
    answer_caveats: list[str]
    answer_limitation_texts: list[str]
    #: The composer's own auditable fact map (see ``compose._record``) -
    #: carried through unchanged, never re-derived, so a caller inspecting a
    #: checkpoint sees exactly what the number guard checked.
    answer_facts: dict[str, Any]
    #: P4-01: everything else :class:`~earth_agent.agent.compose.Answer`
    #: carries, so the API can render a chart, a district table and the
    #: provenance panel without recomputing anything. Serialised, not
    #: re-derived: ``[{"date": ISO, "value": float | None}, ...]`` exactly as
    #: ``Answer.chart_data`` held it; baseline years as string keys (JSON
    #: object keys are strings); the provenance card as a plain dict.
    answer_chart_data: list[dict[str, Any]]
    answer_baseline_chart_data: dict[str, list[dict[str, Any]]]
    answer_baseline_values: dict[str, float | None]
    answer_chart_meta: dict[str, str]
    answer_map_data: dict[str, Any]
    answer_provenance: dict[str, Any] | None
    answer_provenance_note: str | None
    answer_compare_chart_data: list[dict[str, Any]]
    #: ADR 0038: the AI-written report around the answer, or ``None`` - no
    #: report model, or none passed :func:`~earth_agent.agent.report.build_report`'s
    #: checks. The answer above stands either way.
    answer_report: dict[str, Any] | None


def _decision_to_state(decision: Decision) -> dict[str, Any]:
    return {
        "outcome": decision.outcome.value,
        "reason_code": decision.reason_code,
        "message": decision.message,
        "suggested_alternative": decision.suggested_alternative,
        "spec": decision.spec.model_dump(mode="json") if decision.spec is not None else None,
        "caveat_codes": list(decision.caveat_codes),
        "compare_period": (
            decision.compare_period.model_dump(mode="json")
            if decision.compare_period is not None
            else None
        ),
        "suggested_question": decision.suggested_question,
    }


def _compare_period_from(state: GraphState) -> Period | None:
    raw = state.get("compare_period")
    return Period.model_validate(raw) if raw else None


def _question_for(state: GraphState) -> str:
    """The text ``decide`` reads: the rewrite once confirmed, else the question."""
    if state.get("rewrite_confirmed") and state.get("rewritten_question"):
        return str(state["rewritten_question"])
    return state["question"]


def _next_after_decide(result: dict[str, Any], state: GraphState, can_rewrite: bool) -> str:
    if result.get("outcome") == Outcome.ALLOW.value:
        return "compose"
    if (
        can_rewrite
        and result.get("outcome") == Outcome.REFUSE.value
        and result.get("reason_code") in REWRITABLE_CODES
        and not state.get("rewrite_tried")
    ):
        return "rewrite"
    return "end"


def decide_node(state: GraphState) -> dict[str, Any]:
    """Plan + resolve, via :func:`~earth_agent.agent.refuse.decide`.

    On CLARIFY, interrupts with the real
    :class:`~earth_agent.engine.regions.Clarification` - its own question and
    candidate list, not a paraphrase - and resumes with whichever option
    index :func:`langgraph.types.interrupt`'s caller supplies via
    ``Command(resume=...)``. A resume value that is not one of the indices
    actually offered fails as a refusal naming the problem, never as a
    silent guess at which place was meant - the one invariant this whole
    module exists to extend into the human-in-the-loop step.

    A resume on a thread id with no prior turn at all - a typo'd thread id,
    or one whose checkpoint was never written - fails the same legible way,
    rather than crashing on a missing ``state["question"]``/``state["today"]``
    (found by adversarial review: this used to raise a bare ``KeyError`` that
    propagated all the way out of ``graph.invoke``).
    """
    if "question" not in state or "today" not in state:
        return {
            "outcome": Outcome.REFUSE.value,
            "reason_code": "no_prior_state",
            "message": (
                "this thread has no question to resume - either it was never started, "
                "or its checkpoint was never written"
            ),
            "suggested_alternative": "start a new question rather than resuming this thread id",
            "spec": None,
            "caveat_codes": [],
        }

    today = dt.date.fromisoformat(state["today"])
    decision = decide(_question_for(state), today=today)

    if decision.outcome is not Outcome.CLARIFY:
        return _decision_to_state(decision)

    assert decision.clarification is not None and decision.spec is not None
    options: list[ClarificationOption] = [
        {
            "index": i,
            "label": candidate.label,
            "name": candidate.name,
            "type": candidate.type.value,
            "state": candidate.state,
        }
        for i, candidate in enumerate(decision.clarification.options)
    ]
    chosen_index = interrupt(
        {
            "clarification_question": decision.clarification.question,
            "options": options,
        }
    )

    # ``bool`` is a subclass of ``int`` in Python, so ``isinstance(True, int)``
    # is true and ``0 <= True < len(options)`` resolves ``True`` to index 1 -
    # found by adversarial review: ``Command(resume=True)`` silently landed on
    # whichever option happened to sit at index 1, instead of failing as the
    # not-a-real-index value it is.
    is_real_index = isinstance(chosen_index, int) and not isinstance(chosen_index, bool)
    if not is_real_index or not (0 <= chosen_index < len(options)):
        return {
            "outcome": Outcome.REFUSE.value,
            "reason_code": "clarification_invalid_choice",
            "message": f"{chosen_index!r} is not one of the {len(options)} options offered",
            "suggested_alternative": "resume with one of the option indices actually offered",
            "spec": None,
            "caveat_codes": [],
            "clarification_question": decision.clarification.question,
            "clarification_options": options,
        }

    chosen = decision.clarification.options[chosen_index]
    resumed = resume_clarified(
        decision.spec, chosen.to_region(), compare_period=decision.compare_period
    )
    result = _decision_to_state(resumed)
    result["clarification_question"] = decision.clarification.question
    result["clarification_options"] = options
    return result


def _make_rewrite_node(rewriter: Rewriter):
    def rewrite_node(state: GraphState) -> dict[str, Any]:
        """Ask the model for the question in the parser's words, and check it.

        Every outcome but "offer it to the user" leaves the original refusal in
        place: no rewrite, an unusable one, or one that reads the same way the
        original did. A rewrite that reads as a *different* refusal is returned
        as that refusal - naming the rewrite, so the user can see what was
        read - since a refusal computes nothing and there is nothing to confirm.
        """
        tried: dict[str, Any] = {"rewrite_tried": True, "next_step": "end"}
        # Checked here as well as inside the Ollama rewriter, so the "no
        # invented number" rule holds for any rewriter passed in, not only
        # the one that happens to check its own output.
        proposed = accept_rewrite(state["question"], rewriter(state["question"]))
        if not proposed:
            return tried

        today = dt.date.fromisoformat(state["today"])
        preview = decide(proposed, today=today)
        if preview.outcome in (Outcome.ALLOW, Outcome.CLARIFY):
            return {**tried, "rewritten_question": proposed, "next_step": "confirm"}
        if preview.reason_code == state.get("reason_code"):
            return tried
        refusal = _decision_to_state(preview)
        refusal["message"] = f'Read as "{proposed}": {preview.message}'
        return {**tried, **refusal, "rewritten_question": proposed}

    return rewrite_node


#: The two answers ``confirm`` offers, in index order.
_CONFIRM_OPTIONS: list[ClarificationOption] = [
    {"index": 0, "label": "Yes, answer this", "name": "yes", "type": "confirm", "state": None},
    {"index": 1, "label": "No, I'll rephrase", "name": "no", "type": "confirm", "state": None},
]


def confirm_node(state: GraphState) -> dict[str, Any]:
    """Pause until the user says whether the rewrite is what they meant.

    "Yes" (index 0) sends the rewrite back through ``decide``. "No" ends the
    turn on the original refusal, which is still in state - the rewrite node
    never overwrites it on this path. Anything else is refused by name, the
    same rule the place clarification applies.
    """
    rewritten = state.get("rewritten_question") or ""
    question = f'Did you mean: "{rewritten}"?'
    choice = interrupt(
        {
            "kind": "rewrite",
            "clarification_question": question,
            "rewritten_question": rewritten,
            "options": _CONFIRM_OPTIONS,
        }
    )
    is_real_index = isinstance(choice, int) and not isinstance(choice, bool)
    if not is_real_index or not (0 <= choice < len(_CONFIRM_OPTIONS)):
        return {
            "outcome": Outcome.REFUSE.value,
            "reason_code": "clarification_invalid_choice",
            "message": f"{choice!r} is not one of the {len(_CONFIRM_OPTIONS)} options offered",
            "suggested_alternative": "resume with one of the option indices actually offered",
            "spec": None,
            "caveat_codes": [],
            "next_step": "end",
        }
    if choice == 0:
        return {"rewrite_confirmed": True, "next_step": "decide"}
    return {"rewrite_confirmed": False, "next_step": "end"}


def compose_node(state: GraphState) -> dict[str, Any]:
    """Compute + verify + compose, via :func:`~earth_agent.agent.compose.compose`.

    Only reachable for ALLOW (the conditional edge below routes everything
    else straight to ``END``). A verify or number-guard failure
    (``Answer.ok is False``) takes the structural "repair / refuse" edge the
    module docstring explains - today, always to refuse, honestly, because
    no repair strategy exists yet.
    """
    if state.get("outcome") != Outcome.ALLOW.value or state.get("spec") is None:
        return {}

    spec = QuerySpec.model_validate(state["spec"])
    decision = Decision(
        Outcome.ALLOW,
        spec=spec,
        caveat_codes=tuple(state.get("caveat_codes", ())),
        compare_period=_compare_period_from(state),
    )
    answer = compose(decision)

    if not answer.ok:
        return {
            "outcome": Outcome.REFUSE.value,
            "answer_ok": False,
            "reason_code": answer.reason_code,
            "message": answer.message,
            "suggested_alternative": (
                "the computed result could not be shown as-is; try a different period, "
                "baseline or region"
            ),
        }

    return {
        "answer_ok": True,
        "answer_prose": answer.prose,
        "answer_confidence": answer.confidence,
        "answer_caveats": list(answer.caveats),
        "answer_limitation_texts": list(answer.limitation_texts),
        "answer_facts": dict(answer.facts),
        "answer_chart_data": _points_to_json(answer.chart_data),
        "answer_baseline_chart_data": {
            str(year): _points_to_json(points)
            for year, points in sorted(answer.baseline_chart_data.items())
        },
        "answer_baseline_values": {
            str(year): value for year, value in sorted(answer.baseline_values.items())
        },
        "answer_chart_meta": dict(answer.chart_meta),
        "answer_map_data": dict(answer.map_data),
        "answer_provenance": (
            provenance_to_json(answer.provenance) if answer.provenance is not None else None
        ),
        "answer_provenance_note": answer.provenance_note,
        "answer_compare_chart_data": _points_to_json(answer.compare_chart_data),
    }


def _points_to_json(points: Any) -> list[dict[str, Any]]:
    return [{"date": point.date.isoformat(), "value": point.value} for point in points]


def provenance_to_json(card: ProvenanceCard) -> dict[str, Any]:
    """A :class:`~earth_agent.engine.provenance.ProvenanceCard` as JSON-safe data.

    Field for field, no reformatting: dates become ISO strings and tuples
    become lists (the two things a checkpoint serializer or ``json.dumps``
    would otherwise mangle or reject), and the one derived property a reader
    needs - ``citable`` - is added under its own name.
    """
    data: dict[str, Any] = {}
    for item in dataclasses.fields(card):
        value = getattr(card, item.name)
        if isinstance(value, dt.date):
            value = value.isoformat()
        elif isinstance(value, tuple):
            value = list(value)
        data[item.name] = value
    data["citable"] = card.citable
    return data


def _points_from_json(raw: Any) -> tuple[ChartPoint, ...]:
    return tuple(ChartPoint(dt.date.fromisoformat(p["date"]), p["value"]) for p in raw or ())


def _answer_from_state(state: GraphState) -> Answer:
    """The composed :class:`Answer` back from graph state, for the report step.

    The inverse of :func:`compose_node`'s serialisation for every field the
    report and the number guard read: facts, chart and baseline days, chart
    metadata and region identifiers.
    """
    return Answer(
        ok=True,
        prose=state.get("answer_prose", ""),
        facts=dict(state.get("answer_facts", {})),
        confidence=state.get("answer_confidence", ""),
        chart_data=_points_from_json(state.get("answer_chart_data")),
        baseline_chart_data={
            int(year): _points_from_json(points)
            for year, points in (state.get("answer_baseline_chart_data") or {}).items()
        },
        baseline_values={
            int(year): value for year, value in (state.get("answer_baseline_values") or {}).items()
        },
        chart_meta=dict(state.get("answer_chart_meta", {})),
        compare_chart_data=_points_from_json(state.get("answer_compare_chart_data")),
        map_data=dict(state.get("answer_map_data", {})),
    )


def _make_report_node(model: ReportModel):
    """The node that writes the AI report around a composed answer (ADR 0038)."""

    def report_node(state: GraphState) -> dict[str, Any]:
        if not state.get("answer_ok") or state.get("spec") is None:
            return {"answer_report": None}
        spec = QuerySpec.model_validate(state["spec"])
        try:
            report = build_report(
                _question_for(state),
                spec,
                tuple(state.get("caveat_codes", ())),
                _answer_from_state(state),
                model,
            )
        except Exception:
            # The report is extra: no failure of it - a model, a store read, a
            # bug here - may cost the user the answer already computed.
            report = None
        return {"answer_report": report}

    return report_node


def _route(state: GraphState) -> str:
    step = state.get("next_step", "end")
    return END if step == "end" else step


def build_graph(
    checkpointer: Any = None,
    rewriter: Rewriter | None = None,
    reporter: ReportModel | None = None,
):
    """Compile the ``decide -> compose`` graph, checkpointed when ``checkpointer`` is given.

    With a ``rewriter`` (ADR 0037) the graph also has ``rewrite -> confirm ->
    decide`` for a question the parser could not read; without one - tests,
    the CLI, the gold eval and any host with no local model - it is exactly
    the two-node graph it always was. With a ``reporter`` (ADR 0038) an
    answered question also goes through ``report``, which writes the AI
    report around the answer; a refusal never does.

    A checkpointer is required for the CLARIFY interrupt to be resumable at
    all (LangGraph needs somewhere to persist state across the pause) and
    doubles as the audit trail ADR 0010 names - pass a
    :class:`~langgraph.checkpoint.sqlite.SqliteSaver` (see
    :func:`open_checkpointer`) for anything meant to survive the process, or
    an in-memory saver for a single run that does not need to.
    """
    can_rewrite = rewriter is not None

    def decide_and_route(state: GraphState) -> dict[str, Any]:
        result = decide_node(state)
        result["next_step"] = _next_after_decide(result, state, can_rewrite)
        return result

    graph = StateGraph(GraphState)
    graph.add_node("decide", decide_and_route)
    if reporter is None:
        graph.add_node("compose", compose_node)
    else:

        def compose_and_route(state: GraphState) -> dict[str, Any]:
            result = compose_node(state)
            result["next_step"] = "report" if result.get("answer_ok") else "end"
            return result

        graph.add_node("compose", compose_and_route)
        graph.add_node("report", _make_report_node(reporter))
    graph.set_entry_point("decide")
    if rewriter is None:
        graph.add_conditional_edges("decide", _route, {"compose": "compose", END: END})
    else:
        graph.add_node("rewrite", _make_rewrite_node(rewriter))
        graph.add_node("confirm", confirm_node)
        graph.add_conditional_edges(
            "decide", _route, {"compose": "compose", "rewrite": "rewrite", END: END}
        )
        graph.add_conditional_edges("rewrite", _route, {"confirm": "confirm", END: END})
        graph.add_conditional_edges("confirm", _route, {"decide": "decide", END: END})
    if reporter is None:
        graph.add_edge("compose", END)
    else:
        graph.add_conditional_edges("compose", _route, {"report": "report", END: END})
        graph.add_edge("report", END)
    return graph.compile(checkpointer=checkpointer)


def open_checkpointer(path: Path = DEFAULT_CHECKPOINT_PATH):
    """A :class:`~langgraph.checkpoint.sqlite.SqliteSaver` context manager over ``path``.

    ``path``'s parent is created if missing. Two separate calls to this
    function with the same ``path`` - even from two separate processes - see
    the same checkpoints, which is what lets a clarification be interrupted
    in one call and resumed in a later, unrelated one.

    A corrupted or unreadable checkpoint file raises straight through (a
    ``sqlite3.DatabaseError``, confirmed by adversarial review) rather than
    being caught and turned into a domain refusal. Deliberate: "the storage
    layer is broken" and "your question could not be answered" are different
    failures, and folding the first into the second would read as an honest
    refusal when it is actually an operational fault that needs attention,
    not a rephrased question.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver.from_conn_string(str(path))
