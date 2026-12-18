# 31. The API job model, and the one door into the agent

- **Status:** Accepted
- **Date:** 2026-12-18
- **Phase:** P4-01
- **Builds on:** [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md),
  [ADR 0027](0027-cli-and-gold-eval-harness.md), [ADR 0028](0028-latency-profiling.md), [ADR 0029](0029-langgraph-orchestration.md)

## Context

Phase 3 left a complete pipeline runnable only from a CLI. P4-01 wraps it in HTTP: an async job
model, a health check, configuration and one error format. Three constraints shaped it, none of them
chosen here:

1. **ADR 0010**: no number reaching a user may pass through anything but the engine, composed by
   `compose()` and checked by the number guard; and LangGraph stays inside `earth_agent.agent`.
   `tests/test_spec.py`'s runtime sweep imports every module outside the agent layer — which now
   includes `earth_agent.api` — and fails if any of them loads LangGraph.
2. **ADR 0008**: the target host is Vercel Hobby's Python runtime — serverless, 300 s per invocation,
   cold starts paid per idle period, and a process that may be frozen as soon as a response is sent.
3. **ADR 0028**: an answer takes ~0.1–0.7 s once warm. The job model exists for the free-tier host's
   behaviour, not because computing an answer is slow.

## Decisions

### One door: `earth_agent.agent.service`

The API never imports `orchestrate`, `compose`, `refuse`, the engine or the data layer. It imports
one module, `earth_agent.agent.service`, which offers `AgentRunner.ask()` / `.resume()` and returns a
`TurnResult` of plain JSON-safe data. `tests/test_api_layering.py` enforces this over every import in
every API module, function-level ones included, and proves the checker can fail.

`service` imports `orchestrate` (and so LangGraph) **lazily, on the first job**. That is not a way
round the layering test — the API still never names LangGraph, and the only route to it is through
`earth_agent.agent`, which is exactly what ADR 0010 permits. It is what the test's intent requires:
*importing* the API must not load the framework. It also has a reason of its own: a health check or
cold-start probe on a serverless host must answer without paying for LangGraph, DuckDB and the engine.
A subprocess test pins it — building the app and serving `/api/health` loads none of `langgraph`,
`langchain_core`, `duckdb`, `pyarrow` or `numpy`. The existing runtime sweep was not changed.

### The graph state now carries the whole answer, still as plain data

ADR 0029's `GraphState` kept prose, facts, caveats and limitations, but dropped chart data, map
identifiers and the provenance card — everything the web app needs (P4-07/08/09). `compose_node` now
copies them too, serialised and not recomputed: chart points as `{date, value}`, baseline years as
string keys, the `ProvenanceCard` field for field plus its `citable` line. A `store`-marked test
asserts the API's answer equals `compose(decide(q))` — prose, facts, caveats, limitations, every chart
point, map data and the BibTeX — so the HTTP layer provably adds no numeric path. G01's 1333.26 mm
comes through unchanged, and so does the IMERG "a daily value covers a UTC day" limitation.

### Jobs: submit, poll, clarify

- `POST /api/jobs {question}` → `202` with the job and a `Location` header.
- `GET /api/jobs/{id}` → the job: `queued | running | needs_clarification | done | failed`, the
  real graph nodes as `steps` (with start/finish times and durations), and `poll_after_ms`.
- `POST /api/jobs/{id}/clarify {choice}` → resumes the *same* paused graph thread (thread id = job id).

**Progress is only what the graph reports.** There are two nodes, `decide` and `compose`, so there
are two steps. `compose` is one call that computes, verifies, composes and runs the guard; splitting it
into four labels would report progress nothing measured. A step paused on a clarification is
`waiting`; a step never reached is `skipped`; a step running when a fault hit stays `running`.

**A refusal is a finished job, not a failure.** `done` with a `refused` result is the product working.
`failed` means a server fault, carries no partial answer and never exposes exception text. The four
result statuses (`answered`, `refused`, `cannot_answer`, `needs_clarification`) match the CLI's four
exit codes (ADR 0027): `cannot_answer` — in scope, but `compose()` withheld the number — is told apart
from a refusal via `answer_ok`, even though the graph relabels both "refuse".

**A second resume is a 409.** LangGraph treats resuming an already-resumed thread as a silent no-op
(ADR 0029). The API refuses it as `job_not_awaiting_clarification` instead. `choice` is a strict
integer, so JSON `true` is rejected at the boundary as well as in the graph.

### Execution: `thread` or `inline`, with the same HTTP contract

- **`thread`** (default; any long-lived server): the job runs on a worker thread and the submit call
  returns at once, so polling shows steps advancing.
- **`inline`** (serverless): the job runs inside the submit request, which returns the finished job.
  A serverless host may freeze the process the moment the response is sent, so a background thread
  could be killed mid-answer — leaving a job stuck in `running`, which is worse than a slightly
  slower response. At ~0.1–0.7 s per answer (ADR 0028) the request is far inside 300 s.

The client is the same in both modes: submit, then poll until the job is at rest. In `inline` mode
the first poll simply finds it finished.

### `today` is the server's UTC date

Relative phrases ("last monsoon") are anchored to the UTC date at submission and recorded on the job,
because every product's day is a UTC day.

### One error format

Every non-2xx body is `{"error": {"code", "message", "request_id", "detail?"}}`; `request_id` matches
the `X-Request-ID` header. Validation errors list field locations, never echo input. Unhandled faults
are logged in full and returned only as `internal_error` — tested with an exception message containing
a fake password and path, neither of which reaches the response.

## Found while starting Phase 4: CI had been red since 2026-12-15

Every push from 2026-12-15 08:03 to the start of this task — 34 runs, all of Phases 1–3 — failed CI.
The workflow installed only `.[dev]`, so engine and agent tests failed to import numpy, duckdb or
langgraph; locally, `tools/verify.py` passed because the dev venv has every extra. With the extras
installed, 26 tests still failed on an empty store because they read `data/derived/store` (never
committed) without checking it exists. Fixed in a separate commit before any P4 code: CI installs the
extras, those tests carry a registered `store` marker, and `tests/conftest.py` skips them — with the
reason printed — only when the store is absent. Simulated with an empty data directory: 816 passed,
91 skipped, 0 failed.

**Consequence worth stating plainly:** gates G1–G3 were assessed while CI was red. Their evidence came
from local runs against the real store, which is the only place the store-backed tests can run, so
the gate results stand. But the plan's quality rule 1 ("CI is green") was not met during those phases.

## Consequences

- The in-memory job store and `memory` checkpointer are single-process. A clarification can only be
  resumed by the process that paused it, and jobs vanish on restart. Fine for one long-lived server;
  **not** for serverless instances that may not share memory. P4-04 moves jobs to Postgres, and the
  checkpointer needs a shared backend before staging (P4-13).
- `inline` mode gives no live step-by-step progress — the steps arrive complete, with their real
  timings. P4-06's UI has to show "working" during the request in that mode.
- Job ids are 128-bit random tokens, the only access control until P4-02 adds accounts.
- Measured on the dev machine: the first job in a fresh process took ~3.6 s (imports); later jobs
  ~0.1 s. Vercel's own cold start is still unmeasured (ADR 0008's open item, P4-12).
