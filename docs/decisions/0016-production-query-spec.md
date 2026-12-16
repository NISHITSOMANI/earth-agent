# 16. The production query spec, and three kinds of baseline

- **Status:** Accepted
- **Date:** 2026-12-16
- **Phase:** P2-01
- **Resolves:** the baseline tension [ADR 0013](0013-climatology-baseline.md) deferred to P2-04/P3-02
- **Builds on:** [ADR 0003](0003-llm-plans-code-computes.md), [ADR 0005](0005-imerg-late-run-as-backbone.md), [ADR 0007](0007-planner-model-and-decoding.md), [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md)

## Context

Phase 0 left a prototype query schema in `agent/schema.py`: seven flat fields shaped for
constrained decoding by a 2B model, with a validator that encoded three things the engine
cannot live with.

1. **A second copy of product facts.** It kept its own table of record-start dates.
   The registry, built in P1-01, is meant to be the only place a product fact lives.
2. **An inverted dependency.** The registry imported `Variable` from the agent layer, so the
   data layer depended on the layer that will one day import LangGraph — the dependency
   ADR 0010 forbids in the other direction.
3. **One baseline rule for every kind of baseline.** "The baseline must end before the
   query starts" is right for "the 10-year average" and wrong for the reference normal:
   comparing 2015 against 2001–2020 is ordinary climatology that the prototype refused.
   ADR 0013 recorded this and deferred it here, suggesting "a minimum-length rule plus a
   flag for an overlapping window rather than a prohibition".

The question was whether to promote the prototype or build alongside it. Building a second
schema beside it would have given two definitions of `operation` under two names — exactly
the drift the task warned against.

## Decision

### `engine/spec.py` is the production schema; `agent/schema.py` is a wire format over it

- `QuerySpec` (nested: `region`, `period`, `operation`, `baseline`, `run`) is the **only**
  input the engine accepts. Constructing one runs every rule; an instance that exists passed.
- The vocabulary — `Variable`, `RegionType`, `Operation` — is defined once, in the spec, and
  re-exported by `agent/schema.py` as the same objects.
- The planner's flat seven-field `Query` stays, because it is what a small model can be
  constrained to emit and what the P0-07 benchmark grades. It validates by **converting to a
  `QuerySpec`** (`Query.to_spec()`), so it cannot drift from the engine's rules.
- Every product fact the rules need — record bounds, which product is the default, which
  run is opt-in, whether a variable sums — is read from the registry. The record-start table
  is deleted.
- The registry no longer imports from the agent layer. It imports the engine's `Variable`
  only inside the one function that iterates it. Tests assert that no registry module imports
  the agent or engine at module level, and that no engine module imports the agent layer or any
  framework at all - relative imports included.

### Errors carry stable codes

Each `Problem` has a `code`. Where a code describes a refusal, it is the same string as the
benchmark's `reason_code` (`before_record_start`, `sub_grid_scale`,
`run_unavailable_for_period`), so P3-04 maps a rejected spec to a refusal without parsing
English. Every independent problem is reported, not just the first. Two short-circuit on
purpose: a period that runs backwards, and a baseline that runs backwards, stop the rules that
reason about them, because with the ends swapped those rules would only add noise to a problem
already named.

### Three kinds of baseline

| Kind | Meaning | Window rule | Overlap with the query |
|---|---|---|---|
| `reference` | "normal", "average" with no window named | exactly 2001–2020 | **allowed, flagged** |
| `trailing` | "the 10-year average", "the previous 20 years" | ends exactly the year before the query starts | impossible by construction |
| `explicit` | a window the user named, "compared with 2005–2014" | as named | **allowed, flagged** |

All three need at least **5 years** (`MIN_BASELINE_YEARS`): fewer is a comparison between
seasons, not a climatology. Every baseline window must lie inside the product's record,
checked on the **shifted periods** the anomaly will actually read, not the bare years, so a
season crossing 31 December is judged on its real dates.

An anomaly compares a period with **the same calendar window in each baseline year**. A
baseline year is the year a season *starts* in (rabi 2020 = 2020-10-01 to 2021-03-31, so a
trailing 10-year baseline is the rabi seasons starting 2010–2019). 29 February maps to 28
February in a common year.

An anomaly period must **end before its own start date one year later**. This is a calendar
rule, not a day count, and the difference was found by review: a first version capped the
period at 366 days, but 366 days with no 29 February in them (2023-01-01 to 2024-01-01) is a
day longer than a year, so the period touched its own one-year shift — a trailing baseline then
overlapped the query, and consecutive baseline windows shared a day. Under the calendar rule,
with the trailing definition, overlap is impossible; two guards (`baseline_windows_overlap`,
and overlap on a trailing window) stay in the code so that a future change to the shifting
cannot quietly reintroduce it.

Overlap is flagged rather than refused because it is a property the reader needs, not an
error: a period inside its own normal pulls the normal towards itself and damps the anomaly
by about one part in N.

### The planner's wire format keeps the strict rule, on purpose

The wire format writes a baseline as a bare `"YYYY-YYYY"` and cannot say which kind it
means. An overlapping baseline *from the model* is overwhelmingly the derivation error ADR
0007 measured (2015–2024 for a 2024 question), so `Query` still rejects overlap. It infers
the kind from the numbers — trailing if it ends the year before, reference if it is
2001–2020, explicit otherwise. P3-02 replaces the field with a phrase and derives the window
in code, at which point the wire format no longer has to guess.

One spec problem is let through the wire format: `sub_grid_scale`. "What was the temperature
at 19.07 N, 72.87 E?" is *correctly* planned as a point; refusing it is the refusal engine's
job, and it cannot do that if the parse is thrown away. `to_spec()` still raises for it.

### The run is chosen, never inferred from the date

`run: default | final`. `default` is whatever the registry names (IMERG Late for rainfall at
every date). `final` is the explicit opt-in, and is refused for any period **or baseline
window** reaching past Final's 2025-09-30 end, with code `run_unavailable_for_period` in both
cases, so the refusal engine offers the same way out (the default run) for either. There is
no "best available" policy: picking a run by date is the silent run-mixing ADR 0005 forbids.

### Clock-dependent rules are deliberately absent

A date in the future, or a day not yet published, depends on when the question is asked. A
spec valid today must stay valid when re-checked tomorrow, so those rules belong to the
refusal engine (P3-04) and the verifier's coverage check (P2-07), not to the spec.

## Alternatives considered

- **Keep the prohibition everywhere.** Rejected: it refuses ordinary climatology ("was 2015
  wetter than normal?") and ADR 0013 already identified it as wrong for the reference normal.
- **Drop the prohibition everywhere, flag overlap.** Rejected for the wire format: it would
  turn the planner's most common measured error into a quietly accepted, plausibly-labelled
  wrong answer.
- **A separate production schema beside the prototype.** Rejected: two definitions of the same
  fields under two names, with nothing keeping them in step.
- **Encode the semantic rules in JSON Schema.** Not expressible — cross-field date arithmetic
  and registry lookups. The JSON Schema is committed (`engine/query_spec.schema.json`, pinned
  to the model by a test) for shape only; `parse_spec` is the validator.

## Consequences

- The prototype's tests now match on codes instead of English, which is what they should have
  matched on all along.
- `spec_version` is stored on every spec and in its fingerprint. A change of meaning bumps it,
  and a spec written under another version is refused rather than re-read.
- `QuerySpec.fingerprint()` gives every request a stable identity; golden answers, exported
  notebooks and stored answers key on it. Names are whitespace-stripped first, so " Surat " and
  "Surat" are one request.
- A spec is re-validated whenever it is handed back in (`revalidate_instances="always"`), so a
  `model_copy(update=...)` cannot produce an executable spec that skipped the rules.
- The planner's wire format always runs the full conversion, even when its own overlap rule has
  already failed, so a refusal-relevant code such as `before_record_start` is never hidden behind
  a planner-error code. A baseline lying wholly *after* the query gets its own code,
  `baseline_after_query`, rather than being described as an overlap.
- **Accepted residual:** a period containing 29 February is one day longer than the same window
  in a common year. For a seasonal rainfall total that is a real (~1/120) effect on the comparison.
  It is reported — every baseline window's day count is recorded with the anomaly — not corrected.
