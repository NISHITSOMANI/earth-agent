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
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from earth_agent.agent.compose import compose
from earth_agent.agent.refuse import Decision, Outcome, decide, resume_clarified
from earth_agent.engine.provenance import ProvenanceCard
from earth_agent.engine.spec import QuerySpec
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

    clarification_question: str | None
    clarification_options: list[ClarificationOption]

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


def _decision_to_state(decision: Decision) -> dict[str, Any]:
    return {
        "outcome": decision.outcome.value,
        "reason_code": decision.reason_code,
        "message": decision.message,
        "suggested_alternative": decision.suggested_alternative,
        "spec": decision.spec.model_dump(mode="json") if decision.spec is not None else None,
        "caveat_codes": list(decision.caveat_codes),
    }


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
    decision = decide(state["question"], today=today)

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
    resumed = resume_clarified(decision.spec, chosen.to_region())
    result = _decision_to_state(resumed)
    result["clarification_question"] = decision.clarification.question
    result["clarification_options"] = options
    return result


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
    decision = Decision(Outcome.ALLOW, spec=spec, caveat_codes=tuple(state.get("caveat_codes", ())))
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


def _route_after_decide(state: GraphState) -> str:
    return "compose" if state.get("outcome") == Outcome.ALLOW.value else END


def build_graph(checkpointer: Any = None):
    """Compile the ``decide -> compose`` graph, checkpointed when ``checkpointer`` is given.

    A checkpointer is required for the CLARIFY interrupt to be resumable at
    all (LangGraph needs somewhere to persist state across the pause) and
    doubles as the audit trail ADR 0010 names - pass a
    :class:`~langgraph.checkpoint.sqlite.SqliteSaver` (see
    :func:`open_checkpointer`) for anything meant to survive the process, or
    an in-memory saver for a single run that does not need to.
    """
    graph = StateGraph(GraphState)
    graph.add_node("decide", decide_node)
    graph.add_node("compose", compose_node)
    graph.set_entry_point("decide")
    graph.add_conditional_edges("decide", _route_after_decide, {"compose": "compose", END: END})
    graph.add_edge("compose", END)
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
