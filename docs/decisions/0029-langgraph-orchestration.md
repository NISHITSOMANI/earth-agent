# 29. LangGraph orchestration: the clarify interrupt, built — repair left structural

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** P3-09 (Phase 3 complete, 9/9)
- **Builds on:** [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md) (the spec this task implements),
  [ADR 0024](0024-refusal-engine-v1.md) (`Decision`/`Outcome`, the CLARIFY outcome this task resumes),
  [ADR 0025](0025-answer-composer.md), [ADR 0026](0026-number-guard.md)

## Context

ADR 0010 committed Phase 3 to a LangGraph state graph for exactly three reasons: a human-in-the-loop
clarification interrupt for the five duplicated district names, a verify→repair cycle, and multi-turn
state. P3-04 through P3-06 already built everything the graph calls — `refuse.decide()` (plan + resolve,
stopping at `Outcome.CLARIFY` rather than guessing between ambiguous places) and `compose.compose()`
(compute + verify + compose, with the number guard as an unskippable last step). Nothing in this task
changes either of those; it wraps them.

## Decision

**Dependency.** User-approved "latest stable, loose pin." Resolved versions actually installed:
`langgraph==1.3.4`, `langgraph-checkpoint-sqlite==3.2.0` (pulling in `langgraph-checkpoint==4.4.1`,
`langchain-core==1.9.5`). Recorded in `pyproject.toml` as a new `orchestration` optional-dependency
group, isolated from the default install the same way `data`/`llm` already are.

**Module.** `src/earth_agent/agent/orchestrate.py`. A two-node graph:

```
decide ──► compose ──► END
   │ (interrupt on CLARIFY)         │ (answer.ok is False)
   └──────────────────────────► END (refuse)
```

`decide_node` calls `refuse.decide()`. On CLARIFY it calls `langgraph.types.interrupt()` with the real
`Clarification`'s question and candidate list (not a paraphrase), and resumes with whatever index
`Command(resume=...)` supplies. A resume value that is not one of the indices actually offered — wrong
type, out of range — fails as a refusal (`clarification_invalid_choice`), never as a silent guess at
which place was meant. `compose_node` calls `compose()`, and routes `answer.ok is False` to the same
refusal-shaped terminal state.

**State is plain data (`TypedDict`, JSON-safe fields only), never live domain objects.** Checked directly
before deciding this: `langgraph-checkpoint`'s default serializer falls back to pickling an unregistered
type with a warning that it "will be blocked in a future version," and a round-trip of a plain frozen
dataclass through it was not even faithful — a stored `tuple` field came back as a `list`. An audit trail
that cannot be trusted to read back what it wrote is worse than none. Every `QuerySpec` in state is
carried as `model_dump(mode="json")` and reconstructed via `model_validate` on the way out — the same
discipline `earth_agent.golden` already applies to its own committed file.

**`Decision.spec` now carries the pre-resolution spec on CLARIFY too, not only on ALLOW.** `decide()`
computes it internally either way; without exposing it, resuming a clarification would have to re-parse
the original question from scratch inside the orchestration layer — duplicating parser logic this task
must not reimplement, and risking a different spec if the parser's rules or the clock changed between
the interrupt and the resume. A new `resume_clarified(spec, chosen_region) -> Decision` in `refuse.py`
takes that spec and the human's chosen candidate's own `.to_region()` — never a hand-typed name — and
re-resolves exactly as `decide()` would have, including re-checking that the candidate actually resolves
(it came from the resolver's own index, but the gazetteer could in principle have changed between the
interrupt and the resume; this function never assumes "the candidate must resolve", it re-checks every
time, same as the first resolution was checked).

**"Repair" is a structural branch only, not an implemented strategy — stated plainly, not papered over.**
ADR 0010's diagram draws "repair / refuse" off a failed verify check. No code anywhere in the engine
today knows how to repair a verify or number-guard failure (there is no "retry with a different baseline
window"). The graph's shape has somewhere for that work to attach — a verify/compose failure is a real,
distinct branch, not silently merged into the same path as a REFUSE from `decide()` — but today both ends
of that branch land at the same honest refusal, carrying `Answer.message` as the reason. Inventing a fake
repair here to make the diagram look complete would be exactly the kind of dishonest-but-plausible result
this whole product exists to refuse.

**Checkpointer: SQLite, local, explicitly scoped.** `open_checkpointer(path)` wraps
`SqliteSaver.from_conn_string`, default path `.cache/orchestrate_checkpoints.sqlite3` (gitignored; added a
`/.cache/` entry — this is local runtime state, not reproducible-from-code `data/`, and not meant to be
shared). This is a local dev/demo audit trail. A real multi-worker deployment would need a shared,
durable checkpoint backend (e.g. a hosted Postgres saver) — out of scope here, and said so rather than
implied otherwise.

## Numeric accuracy / refusal accuracy — the honest part of G3

Re-citing P3-07's real measurement, not re-measuring it here: **refusal accuracy is 100% (8/8)** on the
gold refusal set — meets the ≥90% bar. **Numeric accuracy is n=1 (G01 only)**, because `gold_v0.yaml`
carries `value: null` for every other answerable item pending P5-01's independent benchmark. This is
**not meaningfully measurable yet**, and the exit-gate assessment in `IMPLEMENTATION-PLAN.md` says so
plainly rather than claiming a 90%+ pass on a one-item sample.

## Alternatives considered

- **Keep live Python objects in graph state, rely on pickle fallback.** Rejected after directly observing
  the round-trip was not faithful (see above) and the serializer's own deprecation warning. A checkpoint
  meant to serve as an audit trail must be read back correctly, not "probably."
- **In-memory checkpointer only.** Simpler, but cannot resume across a process boundary — not a real
  audit trail, and does not prove the cross-process resume scenario a real multi-turn UI needs. Used only
  in tests that do not need durability; `SqliteSaver` is the default for anything meant to persist.

## Found by adversarial review

Three lenses, each finding independently re-derived by a second agent before being acted on.

**Layering (lens 1).** No live violation exists today — confirmed both statically (the AST traversal
and relative-import resolution in `tests/test_spec.py` have no demonstrated false negative for any real
or plausible file shape in this repo) and at runtime (importing every `engine`/`registry`/`data`/
top-level module in one process, `langgraph`/`langchain` never land in `sys.modules`). But the review
built a working bypass by hand — a file under `earth_agent/data/` calling
`importlib.import_module("langgraph" + ".graph")` inside a function — and confirmed **both existing
layering tests passed anyway**, since an AST scan for `ast.Import`/`ast.ImportFrom` nodes cannot see a
dynamic import. Fixed two ways: (1) `_dynamic_import_calls` extends the AST scan to flag
`importlib.import_module`/`__import__` calls whose first argument is a string *literal* (cheap, but
itself defeated by string concatenation — documented as such, not oversold); (2)
`test_no_module_outside_the_agent_layer_ever_loads_langgraph_at_runtime`, the load-bearing fix: actually
imports every module under `engine`/`registry`/`data`/the top-level package and asserts neither
`langgraph` nor `langchain` ever appears in `sys.modules` afterward — this cannot be evaded by any import
mechanism, only by not importing the module being checked at all, which the file-level scan still
catches. Run in a fresh subprocess (`python -I -c ...`), not inline: the first version checked
`sys.modules` in-process and failed inside the full suite (not in isolation) because
`tests/test_orchestrate.py`'s own, legitimate `import langgraph` had already populated `sys.modules`
before this test ran — a real test-isolation bug caught while writing the fix, not by the review itself.

**Cross-process resume (lens 2).** The core mechanism — interrupt in one process, resume in a genuinely
separate one via nothing but a shared SQLite file and thread id — was independently reproduced and
works. Four real gaps found and closed:
1. `Command(resume=True)` silently passed `isinstance(chosen_index, int)` (bool is an int subclass in
   Python) and `0 <= True < len(options)` resolved to index 1 — a real, silent wrong-district risk, not a
   theoretical one. Fixed with an explicit `isinstance(x, int) and not isinstance(x, bool)` check.
2. Resuming a thread id with no prior turn (never invoked, or a typo'd id) raised a bare `KeyError` on
   `state["today"]`, propagating uncaught out of `graph.invoke`. Fixed: `decide_node` now checks for the
   required keys first and returns a legible `no_prior_state` refusal instead of crashing.
3. A corrupted/unreadable checkpoint file raises `sqlite3.DatabaseError` uncaught. Left as-is,
   deliberately — see `open_checkpointer`'s docstring: storage corruption is an operational fault, not a
   question that could not be answered, and folding the two together would misrepresent which one
   happened.
4. Resuming the same thread id twice (once already resumed) is a silent no-op — the second call returns
   the exact same state as the first, discarding the second choice without error. Confirmed safe (no
   wrong or hybrid answer ever results) but worth pinning as documented behaviour rather than leaving
   unverified; a regression test now does.

**The `Decision.spec`-on-CLARIFY change and the new `resume_clarified` (lens 3).** No broken caller,
test, or documented contract anywhere outside this task's own new code (checked by a repo-wide search for
every read of `Decision.spec`). Two nits, both addressed: `resume_clarified` has no internal check that
`chosen_region` was actually one of the clarification's offered candidates — not exploitable through the
only real caller (`orchestrate.decide_node`, which already restricts by validated index before calling
in), but worth stating loudly in the function's own docstring rather than leaving as an unstated
assumption, since a future direct caller could otherwise substitute an unrelated region; and `GraphState`
declared an `answer_reason_code`/`answer_message` pair that nothing ever wrote to (`compose_node`'s
failure path writes the shared `reason_code`/`message` fields instead) — removed as dead, misleading
declarations.

## Consequences

- `langgraph`/`langchain_core` are now real dependencies, confined to `earth_agent.agent` by an extended
  layering test (`tests/test_spec.py::test_no_module_outside_the_agent_layer_imports_langgraph`), which
  widens the existing engine-only check now that a second framework exists in the repo.
- `Decision`'s documented invariant changed: `spec` is now set for both ALLOW and CLARIFY, not ALLOW only.
  `refuse.py`'s own tests were checked and none asserted the old, narrower invariant.
- Multi-turn state ("now compare that to last year") — the third reason ADR 0010 gave for adopting
  LangGraph — is not implemented by this task. The graph's checkpointed state is the mechanism a later
  task would build that on (a second question, same thread id, referencing the prior turn's result), but
  no code here reads a previous turn's answer. Left for whoever picks that up.
