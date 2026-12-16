# 22. Golden-test suite: regression first, correctness where it exists, honest about the rest

- **Status:** Accepted
- **Date:** 2026-12-16
- **Phase:** P2-10
- **Builds on:** [ADR 0016](0016-production-query-spec.md), [ADR 0018](0018-analysis-and-anomaly-engine.md)
- **Never-cut item:** the implementation plan names P2-10 alongside P5-01/02 as never cut from scope.

## Context

"CI fails if any golden answer changes without an approved update" is a change-detection
requirement, not a correctness one. That distinction matters because of where Phase 2 landed: only
one gold question, G01, has an independently verified value (P0-05's Surat ground truth); the
other thirteen answerable questions in `benchmark/gold_v0.yaml` carry `value: null`, waiting on
P5-01's full benchmark. A golden-test suite that could only check numbers it already knew to be
right would check almost nothing yet.

A second fact shaped the design: the IMERG backfill (P1-02) is running concurrently with this task.
Several gold questions do not yet have full store coverage — G14's 2001–2020 baseline most visibly,
since the backfill proceeds newest-first. Whatever the suite commits today has to be honest about
that, not quietly wait for the backfill to finish.

## Decision

### A golden entry is whatever the engine says today, value or refusal alike

`benchmark/golden_v0.json` records one entry per gold question — `computed` (value, units,
coverage, confidence, every verifier issue code) or `refused` (the stable error code) or
`rejected` (a wire-format validation failure) or `not_applicable` (no spec exists yet for this
item at all — true of every refusal item today; see below). Nothing is skipped because its answer
happens to be a refusal rather than a number: a refusal is as real an outcome as a value, and a
refusal silently becoming a value (because, say, the backfill finally reaches a baseline's start
year) is exactly the kind of change a person should see and approve, not something to filter out
because today's suite does not yet have the full story.

### Regression and correctness are two separate checks, not one

`tests/test_golden.py` runs both. The regression check (`diff_golden` against the committed file)
is the acceptance criterion, literally: any field of any entry changing fails CI until
`tools/golden.py --update` is run and the new file is committed and reviewed. The correctness
check is separate and smaller: for every gold item that *does* carry an independent value
(`expect.value` not null — one item today), the engine's answer must be within `tolerance_pct` of
it, every run, not merely unchanged from the last approved snapshot. A wrong number that stays
consistently wrong would pass the regression check forever; the correctness check is what a
drifting-but-static committed file cannot catch on its own.

### Only the stable part of a refusal is recorded

`EngineError`'s `period_incomplete`/`baseline_incomplete` messages name the exact missing dates,
which changes every time the backfill adds a day — while the underlying fact, "this baseline is
not yet covered", does not. Recording the full message would make the golden file drift on every
ingest run for a reason nobody needs to approve. Only the stable `code` (`baseline_incomplete`,
`boundary_changed`, …) is kept.

### R01–R08 show up honestly as "not applicable", because no planner exists yet to produce a spec for them

`gold_v0.yaml`'s refusal items are plain English questions with a `reason_code` for what the
*final* product must say, but no structured `spec` — turning "What was the rainfall on my two-acre
farm near Warangal last monsoon?" into a query is P3-03's job, not built yet. `compute_golden_entry`
reports `not_applicable` for all eight rather than fabricating a spec to exercise. Separately,
`tests/test_golden.py::TestEngineLayerRefusals` asserts, directly against hand-built specs, the
subset of refusal *reasons* the engine layer built so far can already produce on its own — a point
region (`sub_grid_scale`), a pre-1998 rainfall period (`before_record_start`), a district the
boundary file does not have (`boundary_changed`), a Final-run period past 2025-09-30
(`run_unavailable_for_period`) — so a regression in *why* the engine refuses something is caught
now, without waiting for the full refusal engine to exist to catch it.

### This module cannot live inside `earth_agent.engine`

`gold_v0.yaml`'s spec shape is the planner's flat wire format (`agent.schema.Query`), and
converting it to the engine's own nested `QuerySpec` is exactly what `Query.to_spec()` already
does. Reusing it — rather than copying its baseline-kind inference a second time, which ADR 0018's
"two copies of one fact" warning argues against — means importing `earth_agent.agent` from
whatever module does the conversion. The engine layer must never do that (ADR 0010, and the
layering test ADR 0016 added). So `earth_agent.golden` sits at the top level, beside `engine` and
`agent`, consuming both on purpose — the same position `tools/benchmark_planner.py` already
occupies for the same reason: a harness is allowed to depend on both halves it bridges; the
numeric core may depend on neither. A test (`tests/test_spec.py::test_the_engine_never_imports_the_agent_layer_or_a_framework`)
caught the violation immediately when this module was first written inside `engine/`, which is the
layering test doing exactly its job.

## Found by adversarial review, fixed before commit

Three lenses, each independently verified, found five real defects — two that would have let a
real bug hide inside what looked like a passing regression gate, and three gaps in what the gate
actually covered.

- **A time series' entire answer was invisible to the regression check.** G09's answer *is* its
  30-day series — `AnalysisResult.reported_value` is `None` for that operation by design — and the
  golden entry recorded only scalar fields, none of them `result.series`. A swapped day, a day
  computed from the wrong grid cells, would change nothing the regression check ever looked at.
  Fixed by adding the full series to every entry.
- **A real programming bug in the wire-format conversion would be recorded as an intentional
  rejection, not caught.** `except Exception` around `Query.to_spec()` caught everything, including
  an `AttributeError` from a typo'd field after a refactor, and stored it as `{"status":
  "rejected", "error_type": "AttributeError"}` — indistinguishable from a deliberate validation
  failure, and silently baked into the next `--update` as "expected" behaviour forever. Fixed by
  narrowing the catch to exactly the two exceptions that mean "this question was intentionally
  rejected" (`pydantic.ValidationError`, `SpecError`); anything else now propagates and fails the
  build loudly.
- **An anomaly's sub-fields were recorded at raw precision, not the precision an answer actually
  states.** The scalar case already used `reported_value` (display-rounded); the anomaly case read
  `result.anomaly.percent` etc. directly and ran them through a generic 6-decimal rounding —
  sufficient to catch a drift in the 13th significant digit an answer never shows. Fixed by using
  `AnomalyResult.reported(measure)` for every anomaly sub-field, the same display-rounded form
  `reported_value` already was.
- **`GOLDEN_FORMAT_VERSION` was stored and documented but never actually compared.** The ADR's own
  "Consequences" claimed a format change would be "a reviewable, explicit decision, not a silent
  reshape" — but `diff_golden` only ever compared `entries`, so bumping the version alone produced
  zero diffs, and a genuine format change would have produced twenty confusing per-field diffs
  with no indication of the real cause. Fixed by comparing `format_version` first, as one clear,
  separate diff, before any per-entry comparison runs at all.

All four are pinned as regression tests in `tests/test_golden.py`.

## Alternatives considered

- **Wait for P5-01's full benchmark before building any golden-test infrastructure.** Rejected:
  the never-cut list puts P2-10 in Phase 2 deliberately, so regressions in the engine built here
  are caught from the moment it exists, not after three more phases of code are built on top of it.
- **Skip gold questions the current store does not fully cover.** Rejected: a skip is invisible —
  nobody notices a silently shrinking test suite. A recorded refusal, by contrast, is a positive
  assertion that later either stays true (fine) or changes (caught, and worth knowing about).
- **Store the full refusal message, not just the code.** Rejected: it would fail CI on every
  ingest run that happened to change which specific days were missing, training whoever runs
  `--update` to stop reading the diff before approving it — the single failure mode this whole
  mechanism exists to prevent.

## Consequences

- `benchmark/golden_v0.json` is committed and versioned (`GOLDEN_FORMAT_VERSION`), so a future
  change to what an entry records is itself a reviewable, explicit decision, not a silent reshape.
- Running `python tools/golden.py --update` without reading the diff it prints defeats the whole
  mechanism. This is a process requirement, not something code can enforce — the tool's own output
  says as much every time it runs.
- `tests/test_golden.py` is skipped, not failed, when the derived store is absent (the same
  convention `test_analysis.py` and `test_anomaly.py` already use) — GitHub Actions CI has no
  multi-gigabyte store to check against, so the regression gate runs locally and on any machine
  that does hold one, not in the hosted CI job today.
