# 27. The CLI, and a harness that grades the whole pipeline from English

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** P3-07
- **Builds on:** [ADR 0023](0023-deterministic-parser.md), [ADR 0024](0024-refusal-engine-v1.md),
  [ADR 0025](0025-answer-composer.md), [ADR 0026](0026-number-guard.md)

## Context

P3-03 through P3-06 built a complete pipeline - parse, refuse/allow, compose, guard - but
nothing yet runs it from a plain-English question the way a real user types one, and nothing
measures the whole chain's accuracy end to end. `earth_agent.golden` (P2-10) is explicit in
its own module docstring that it is engine *regression* testing, not benchmark *accuracy*: it
feeds `gold_v0.yaml`'s `spec:` blocks straight to `analyse()`, bypassing the parser entirely.
P3-07 closes that gap with two things: a CLI a human can run, and a harness that grades every
gold item's `question:` text through the real pipeline.

## Decisions

**The CLI lives in `src/earth_agent/cli.py`, not `tools/`.** Every script under `tools/`
(`benchmark_planner.py`, `golden.py`, `ingest.py`, ...) reaches into the installed package via
a `sys.path.insert` hack, because `tools/` is never itself installed - it is development
tooling. A CLI is the opposite kind of thing: it is product surface a real user runs, so it
belongs inside the installed package (`python -m earth_agent.cli "..."`, no path hack, no
dependency on repository layout). If a `console_scripts` entry point is ever added (none
exists today - Phase 0's dependency list stays deliberately minimal), this module is what it
would point at. `tools/eval_gold.py`, by contrast, is exactly the kind of thing `tools/`
already holds - a development/benchmark harness, same shape and conventions as
`benchmark_planner.py` (its `sys.path.insert` pattern, its "one line per item, summary at the
end" report style) - so it stays there.

**`render_decision()` has exactly one branch per `Outcome`, and ALLOW is the only one that
computes anything.** REFUSE and CLARIFY already carry everything needed to render them
(`.message`/`.suggested_alternative`/`.clarification`) per P3-04's own module docstring; the
CLI renders those fields directly rather than reformatting or re-deriving them. ALLOW calls
`compose()`, which runs the number guard before returning - the CLI never sees an unguarded
number.

**The harness grades two different things, kept visually and numerically separate: refusal
accuracy and numeric accuracy - and a third, explicitly-labelled "shape accuracy" that must
never be folded into either.** `gold_v0.yaml`'s own STATUS comment says only G01 carries an
independently computed gold value today; the other 13 answerable items carry `value: null`,
pending P5-01's full benchmark. Grading "accuracy" against a null expected value is not
accuracy - it is checking that the pipeline reached `Answer.ok=True` with roughly the right
shape (variable/operation/region), which is useful but a different, weaker claim. Folding a
13-item shape-check denominator in with a 1-item numeric-accuracy numerator would let a small,
almost-trivially-passable statistic hide inside a much larger one and read as something it is
not. The three numbers are reported on separate lines, and the exit-gate verdict is computed
from refusal and numeric accuracy only.

**"20" vs "22" gold questions.** The plan's exit gate G3 says "the 20 gold questions";
`gold_v0.yaml` as committed holds 22 (14 answerable, 8 refusal) - it was evidently extended
after the gate's wording was written and the wording was never updated. This harness grades
against the real, current file (22 items) and prints the discrepancy explicitly rather than
silently truncating to 20 (which items would even be dropped, and on what basis?) or quietly
rewriting the plan's number without a person deciding to. The plan's own wording is left as
written; this ADR is the record of the mismatch.

**Two gold items needed a documented carve-out from a hard pass/fail, for reasons that
pre-date this task and are not pipeline defects:**

- G06/G07 (Jaipur, Jodhpur) are labelled answerable but both now carry
  `DistrictStatus.BOUNDARY_CUT` (the 2024-12-29 Rajasthan reorganisation), already the
  refusal engine's own tested, correct behaviour (ADR 0024, `tests/test_refuse.py`'s
  `_KNOWN_STALE_ANSWERABLE`). Grading this as a failure would penalise the pipeline for being
  honest about boundary data that moved since the gold file was written.
- G14 (Cuttack, a 20-year trailing baseline) resolves today to `compose()`'s
  `baseline_incomplete` - the derived store's backfill has not reached that baseline window
  yet. `golden.py`'s own module docstring names this exact situation and is explicit that it
  is recorded as whatever it resolves to today, refusal included, because that is itself
  regression-worthy as ingestion proceeds. This harness follows the same philosophy via a
  small, code-driven set of `compose()` reason codes (`period_incomplete`,
  `baseline_incomplete`) rather than a hardcoded item id - any future item that resolves to
  one of these codes is reported the same way, visibly labelled "ingestion not caught up yet",
  never silently counted as "it worked" and never counted as a hard failure either.

Both carve-outs are duplicated locally in `tools/eval_gold.py` rather than imported from
`tests/test_refuse.py`: a `tools/` harness does not import test modules, the same discipline
`golden.py` and `benchmark_planner.py` already keep.

**Honest measurement, not a target to hit by construction.** The real run against the
committed gold file today:

| | |
|---|---|
| Refusal accuracy | **100.0%** (8/8) |
| Numeric accuracy | **100.0%** (1/1 - only G01 carries an independent value) |
| Shape-only accuracy | **100.0%** (13/13, not numeric accuracy) |

**Exit gate G3 is NOT yet meaningfully measurable**, and the harness says so rather than
reporting a misleading "100%": with only one item carrying an independent gold value, a
pass/fail on numeric accuracy would not mean what the gate intends (n=1 cannot distinguish a
reliable pipeline from a lucky one). The harness's exit code requires at least 5
independently-graded items before it will report the numeric gate as met, so it currently
always exits 1 on the numeric leg - correctly, since the measurement P5-01 is meant to provide
does not exist yet. This is a finding to hand to P5-01, not something fixed here: inventing
more gold values to clear this threshold would be exactly the "grading a system against its
own output" circularity `gold_v0.yaml`'s own caveat on G01 already warns against.

## Found by adversarial review

A 3-lens review (grading-logic soundness, CLI edge-case handling, shape-check honesty) found
five confirmed defects, all fixed:

1. **The ingestion-pending carve-out did not check the spec first.** Crediting a pass for any
   `baseline_incomplete`/`period_incomplete` compose() failure, without first confirming
   `decision.spec` actually matched the gold item's own spec, meant a parser that resolved the
   WRONG region could still be credited a pass if that wrong region happened to also hit a
   coverage gap. Fixed by running the same spec comparison the shape check already does
   (`_spec_mismatches`) BEFORE crediting the carve-out; a mismatch now fails the item outright
   with the resolved-vs-expected spec named in the detail text.
2. **The anomaly fact key was wrong for every anomaly gold item.** `_SCALAR_FACT_KEY` mapped
   operation `"anomaly"` to `facts["anomaly.value"]` - the raw period aggregate in native
   units (e.g. 874.7 mm) - but both anomaly items in `gold_v0.yaml` (G03, G14) carry
   `expect.units: "percent"`, meaning the quantity actually being graded is
   `anomaly.percent` (e.g. 12.0), a different number by two orders of magnitude. This was
   masked only because both items still carry `expect.value: null`; it would have silently
   corrupted the one real accuracy statistic the moment P5-01 filled in a real anomaly gold
   value. Fixed with `_numeric_fact(answer, operation, units)`, keyed by `(operation, units)`:
   `"percent"` reads `anomaly.percent` (reporting plainly when it was withheld), a native-units
   anomaly value (none exists in the gold file today) would read `anomaly.absolute_abs`, and
   every non-anomaly operation keeps reading `value` as before.
3. **`main()`'s exit code conflated a true answer with a withheld one.** An ALLOW decision
   whose `compose()` call still returned `ok=False` (e.g. G14's `baseline_incomplete`) exited
   0, identically to a genuine composed answer - a caller checking only the exit code could
   not tell "got a real number" from "could not actually answer."
4. **CLARIFY shared exit code 0 with a true answer**, despite needing a human's input rather
   than being a final answer at all.

   3 and 4 are fixed together: `render_decision_with_exit_code()` now returns one of four
   distinct codes - `EXIT_ANSWERED` (0, a genuine composed answer), `EXIT_REFUSED` (1),
   `EXIT_NEEDS_CLARIFICATION` (2), `EXIT_CANNOT_ANSWER` (3, ALLOW but `compose()` withheld the
   number). `render_decision()` (text only, no exit code) is kept for existing callers that
   only want the rendered string.
5. **The shape-only check ignored dates and the baseline window entirely.** It compared only
   variable/operation/region, even though gold item G03's own note explicitly claims baseline
   grading ("it must be 2014-2023, not 2015-2024") and `QuerySpec` exposes `.period` and
   `.baseline` for the comparison. A parser bug that shifted any of the 13 shape-graded items'
   start date, end date, or baseline window would still have resolved the same
   variable/operation/region and silently passed. Fixed: `_spec_mismatches()` (shared with
   finding 1's carve-out check) now also compares `period.start`/`period.end` against
   `start_date`/`end_date`, and the computed `BaselineSpec.label` against the gold spec's
   `baseline` string.

All five are pinned by regression tests in `tests/test_eval_gold.py` and `tests/test_cli.py`.
The real gold-set numbers (refusal 100%, numeric 100%/n=1, shape 100%/n=13) are unchanged by
these fixes - the grader is now genuinely stricter, not merely differently worded, and the
pipeline still passes every check it is actually subject to.

## Consequences

- `tools/eval_gold.py`'s exit code will stay 1 on the numeric leg until P5-01 adds more
  independently verified gold values - this is working as intended, not a bug to silence.
- The CLI has no `console_scripts` entry point yet; `python -m earth_agent.cli` is the
  supported invocation until one is added.
- `tools/eval_gold.py`'s per-item timing (`elapsed_s`) is a free side effect of the run, not a
  profiler; P3-08's latency work should not treat it as a substitute for per-stage timing.
