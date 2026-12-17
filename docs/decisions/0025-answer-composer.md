# 25. Answer composer: templates, a traced-facts boundary, and what "no number" means twice

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** P3-05
- **Builds on:** [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0024](0024-refusal-engine-v1.md)

## Context

P3-04's refusal engine decides whether a *question* is in scope. Its `ALLOW`
outcome is a promise about the question, not about today's store: a
well-formed, in-scope spec can still fail to compute - the backfill may not
have reached a baseline year yet, or the verifier may find a fill-value leak.
P3-05 sits between that promise and the user-facing text, and has to resolve
four things the plan names together ("templates first", "chart data, map data
and a provenance block") without resolving any of them the same way twice.

## Decision

**1. Templates only; there is no LLM path in this module.** ADR 0008 already
settled that no number reaching a user may pass through a language model.
"LLM paraphrase, optional/secondary" in the plan is read as "not built in
v1" rather than "built but disabled" - there is nothing in `compose.py` for a
future flag to turn on by accident. Every sentence is produced by a template
function reading `AnalysisResult`/`AnomalyResult`/`VerifyReport` fields
through their own display-rounding accessors (`.reported_value`,
`.reported(measure)`).

**2. One choke point for every number: `_record(facts, label, value)`.** It is
the only place a value is allowed to enter both `Answer.facts` and the prose
string. A template that interpolated a number without calling it would put a
number in the output that `facts` cannot vouch for - exactly the defect P3-06
exists to catch mechanically. Routing every number through one function makes
P3-06's job "does this number appear in `facts`" rather than "parse this
prose and guess where its numbers came from."

**3. A stale provenance store does not withhold the number.**
`build_provenance` raises `ProvenanceError` when the derived store's embedded
metadata disagrees with the current registry entry for the product - a
labelling mismatch, not an arithmetic one. `compose()` still returns the
computed answer, with `provenance=None` and a `provenance_note` explaining
the citation panel is unavailable and why. Refusing a correct number over an
unrelated bookkeeping disagreement would be a second kind of dishonesty.

**4. Chart data and map data are identifiers, not geometry.** Chart data is
the query period's own series (and, for an anomaly, every baseline window's
series), as plain `{date, value}` points. Map data is `region_type`, `label`,
`state` and `district_ids` - this layer has no polygon geometry to hand back
(that lives in the boundary file, not in `AnalysisResult`), so a rendering
layer looks geometry up by id rather than receiving invented GeoJSON.

**5. Two different "no number" outcomes, on purpose.** `Decision.ALLOW` means
in-scope, not "the store currently holds enough to answer it." Two things can
still fail once computation is attempted: `analyse()` can raise `EngineError`
(e.g. `baseline_incomplete` - gold item G14's own committed golden answer,
computed against today's real backfill state, is exactly this), or
`verify()` can return `report.ok is False` (a sanity-check rejection on data
that *was* read). Both become `Answer(ok=False, ...)` here, with no numbers,
but keep their own reason codes rather than being folded into one generic
failure - "not backfilled yet" and "failed a sanity check" call for different
follow-up from an operator, even though both read as "no answer today" to a
user. Neither is a P3-04 refusal: `compose()` only accepts an `ALLOW`
`Decision` and raises `ValueError` for `REFUSE`/`CLARIFY`, which already carry
everything needed to render themselves.

## Verified against the committed golden file

Every answerable gold item (G01-G14, excluding G06/G07, which ADR 0024 already
found stale against the current boundary data) composes to the values
`benchmark/golden_v0.json` committed in P2-10 - cross-checked in
`tests/test_compose.py`, not re-derived: G01's 1333.26 mm, G03's 93.88 mm /
12% / 60th-percentile anomaly, G09's time series, G13's -6.02 degC minimum on
2023-01-31, and G14's `baseline_incomplete` refusal (computed, not assumed).

## Found by adversarial review

A 3-lens Workflow review (number provenance; silent loss of a caveat or
limitation; the REJECT/EngineError/ProvenanceError paths actually doing what
was documented), each finding independently re-verified before being acted
on, confirmed four real defects, all fixed with regression tests:

1. **Anomaly arithmetic could contradict itself.** `value`, `normal` and
   `absolute` were each independently display-rounded from their own raw
   field, so the prose could state "10 degC ... 0.01 degC above ... normal of
   10 degC" - 10 minus 10 is 0, not 0.01 (reproduced exactly with
   value=10.004, normal=9.996). Fixed by deriving the displayed absolute as
   `display_round(reported(value) - reported(normal), units)` rather than
   `anomaly.reported("absolute")`, and stating "about equal" rather than a
   direction word when that derived figure rounds to zero. This is a
   deliberate, narrow exception to "never recompute a displayed number with
   raw arithmetic": the subtraction only reconciles two numbers already shown
   in the same sentence, it introduces no new fact, and every number it uses
   still traces to `AnalysisResult`/`AnomalyResult` through `_record`.
2. **A silent confidence downgrade.** `verify._confidence_factors` lowers
   confidence for a single-cell region or a boundary-caveat district without
   ever emitting a `VerifyIssue` for either, so `report.caveats` stayed empty
   and the composed prose's confidence note had nothing to point to.
   `_confidence_note` now checks `result.coverage.n_cells` and
   `result.region.caveats` directly (the same public fields `verify.py`
   reads, not its private `_confidence_factors` function - a small,
   deliberate duplication of two field checks, not of the confidence policy)
   and states the reason explicitly when `report.caveats` does not already
   cover it.
3. **`percent_withheld` reached only the prose, never `Answer.caveats`.** A
   caller rendering caveats structurally, without re-parsing the prose
   string, would miss the one piece of information explaining why no percent
   was given. `_caveat_texts` now includes it directly when
   `anomaly.percent is None`.
4. **A bare `StoreError` crashed `compose()` instead of producing an honest
   no-number `Answer`.** `district_weights()`/`read_metadata()` raise
   `earth_agent.data.store.StoreError` directly, not wrapped as `SourceError`
   or `EngineError`, so it was never caught alongside the exceptions
   `compose()` already handled. Caught now under its own `store_broken` code,
   worded to distinguish "the store itself could not be read" (an
   operational problem) from `EngineError`'s own `store_unavailable` (a
   question about how much data exists) - conflating the two would tell an
   operator to wait for a backfill that was never the problem.

## Consequences

- District-level boundary caveat *text* (`_CAVEAT_TEXT`) covers one known
  code (`boundary.leh_unadministered_extent`); an unknown code still
  surfaces, by its bare code, rather than being dropped - but the human
  sentence is missing until someone adds it. Worth a small lookup table
  growing alongside the caveat list in `district_changes.yaml`, not solved
  here.
- No currently-answerable district carries a terrain caveat today - Leh
  Ladakh and Kargil, the only two the registry declares it for, are both
  refused as `boundary_cut` (ADR 0024). The caveat-surfacing path is
  therefore tested against a constructed `Decision` with the code attached by
  hand, not a real end-to-end question; it will exercise for real the day a
  caveat-carrying district is also answerable.
- `_record`'s number-formatting (`f"{value:g}"`) is adequate at today's
  `DISPLAY_DECIMALS` precision (never near enough to zero to trigger
  scientific notation in practice) but is not proven safe for an arbitrary
  future unit; worth a guard if a unit with much finer display precision is
  ever registered.
