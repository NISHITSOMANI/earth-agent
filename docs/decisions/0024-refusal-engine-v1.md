# 24. Refusal engine v1: clarify is not refuse, and terrain is a caveat not a refusal

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** P3-04
- **Builds on:** [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0017](0017-region-resolution-never-guesses.md), [ADR 0023](0023-deterministic-parser.md)

## Context

By the time a question reaches this module, three layers have already done
most of the deciding: the parser (ADR 0023) rejects an out-of-scope variable
or an unsupported run request outright, and converts everything else into a
`Query` whose construction already runs every clock-*independent* rule in
`engine.spec.check_spec` (sub-grid points, pre-record dates, bad baselines);
`engine.regions.resolve_region` decides whether a name means one real place,
several, or none, and never guesses. `check_spec`'s own docstring explicitly
declines to own anything that depends on "now" - a spec valid today must stay
valid tomorrow - and names "the refusal engine (P3-04)" as the owner instead.

So the real work of this task is narrower than "refuse five things": run the
clock-dependent checks nothing else owns, and turn three layers' worth of raw
codes into one coherent decision with a specific alternative, never generic
boilerplate.

## Decision

### `earth_agent.agent.refuse.decide(question, today=None) -> Decision`

One entry point, three outcomes (`Outcome.ALLOW` / `REFUSE` / `CLARIFY`), one
`Decision` dataclass carrying a stable `reason_code`, a human `message`, a
`suggested_alternative` for every refusal, the resulting `QuerySpec` for
`ALLOW`, the resolver's own `Clarification` for `CLARIFY`, and `caveat_codes`
for `ALLOW`.

### Clarify is a third outcome, not a refusal

ADR 0010 reserves disambiguating a name that means more than one real place
for P3-09's LangGraph human-in-the-loop interrupt: "Guessing would produce a
confidently wrong number carrying perfect-looking provenance... The graph
must interrupt, ask which state, and resume." Treating an ambiguous name as a
refusal here would force P3-09 to either unlearn that decision or receive a
refusal it has to reinterpret as a question. `Decision.clarification` passes
`engine.regions.Clarification` through **unchanged**, not a paraphrase -
confirmed by a test that compares the two objects for equality, not just
their text - so P3-09 has exactly what the resolver already built.

### "Terrain flag" is read as "flag it on the answer, don't block it"

The plan's task line lists "terrain flag" alongside four refusal categories,
but nothing in the registry attaches a terrain limitation to the rainfall or
temperature *products* - IMERG's and MERRA-2's registered limitations are
about calibration, version tokens and grid coarseness. What exists is
per-*district* boundary caveats (`ResolvedRegion.caveats`, e.g.
`boundary.leh_unadministered_extent`), and gold item G13's own note that
Shimla - mountainous, and answerable - "should carry a reliability caveat."
Refusing a mountain district outright would be exactly the kind of quiet
over-caution the product's honesty principle argues against in the other
direction: mountain rainfall is real rainfall. So a resolved region's
caveats are carried forward as `Decision.caveat_codes` on the `ALLOW` path,
for the composer (P3-05) to surface, and nothing is refused for being
mountainous.

**Unverified today:** no district the committed boundary file currently marks
`AVAILABLE` carries a terrain caveat - the two real examples, Leh Ladakh and
Kargil, are both `BOUNDARY_CUT` and refused for that reason instead
(`district_changes.yaml`'s own caveats section: "Refused separately as
boundary_cut, but the caveat stands on its own"). The plumbing is exercised
directly against a constructed `ResolvedRegion` in `test_refuse.py` rather
than skipped, and against Shimla's real (currently empty) caveat set, so the
mechanism is tested even though no live question exercises a non-empty
result end-to-end yet.

### Messages are composed, not forwarded verbatim

`engine.regions.Resolution.message` and `check_spec`'s `Problem.message` are
written for their own callers (candidate listings, a generic `SpecError`),
not for the exact words a refusal must contain. Where the gold set requires
specific vocabulary a lower layer's message does not use verbatim (`R01`/
`R07` need the word "resolution", not "resolves"; `R06` needs "district" and
"boundary", not "polygon" and "vintage"), this module appends one composed
sentence that supplies them, rather than editing the lower layer's wording to
chase a word a *different* caller does not need.

### The Final-run refusal's date is read from the registry, not hardcoded

ADR 0005 names 2025-09-30 as IMERG Final's end today; this module asks
`registry.alternatives_for("precipitation")` for the product whose `run is
RunType.FINAL` and reads `product.record.end` at refusal time. A value this
module would silently go stale against is worse than one registry call.

## Found by testing

**Two gold "answerable" items are already stale against the committed
boundary data, independent of this module.** `G06` (Jaipur, whole of 2021) and
`G07` (Jodhpur, May 2023) are listed under `answerable:` in `gold_v0.yaml`,
but both districts are listed in `district_changes.yaml`'s `boundary_cut`
section (the 2024-12-29 Rajasthan reorganisation absorbed territory into
them), giving them `DistrictStatus.BOUNDARY_CUT`, which is not `answerable`.
Calling `resolve_region` on either directly - with no refusal-engine code
involved at all - returns `UNANSWERABLE`/`boundary_changed` today. This is
exactly the drift `golden.py`'s own docstring describes ("an item answers
differently as [data] completes, and that is itself regression-worthy, not
noise to filter out") and `test_golden.py` already anticipates in general
("the engine-layer refusals this phase can actually produce... are asserted
directly"). `test_refuse.py` asserts the honest current outcome for these two
items (refused, `boundary_changed`) rather than forcing the stale
`ALLOW` the gold file's `spec:` block implies, and documents why next to the
assertion. Fixing `gold_v0.yaml` itself (dropping G06/G07 or replacing their
regions) is out of this task's scope and is noted here for whoever owns P5-01's
benchmark refresh.

## Found by adversarial review

A 3-lens Workflow review (gold-exactness, false-refusals, clock-logic; each
finding independently reproduced before being acted on) confirmed five real
defects:

1. **Latency check silently allowed today's and yesterday's precipitation.**
   `_clock_checks` built `expected_latest_day` from the registry's bare
   `now - nominal_hours` formula. For GPM_3IMERGDL's 14-hour nominal latency
   (under 24h), subtracting a same-day offset from "now" can never cross into
   yesterday, so `expected_latest` collapsed onto *today itself* -
   `decide("what was the rainfall in Shimla on 2026-12-17", today=...)`
   returned `ALLOW` for the current day, and for four days before it, with no
   refusal and no caveat: a quiet-wrong-answer risk, the exact failure class
   this module exists to prevent. Root cause: a day's data cannot exist
   until that whole UTC day has elapsed, so the latency must be counted from
   the day's own end (next midnight), not from "now" directly. Fixed with a
   module-local `_expected_latest_published_day` that subtracts an extra day
   before applying the latency, rather than changing the registry's own
   `expected_latest_day` - that method is also the freshness monitor's
   (P1-09), with its own pinned tests, and this module's correctness is not
   grounds to change a shared dependency's documented formula outside this
   task's scope. `test_a_precipitation_question_for_today_is_refused_not_silently_allowed`
   and `..._three_days_back_is_allowed` pin both ends.
2. **`before_record_start`'s alternative hardcoded "precipitation data begins
   1998."** True for rainfall, false for every temperature refusal
   (M2SDNXSLV begins 1980). Fixed by reading the product name and date back
   out of `check_spec`'s own message text (`_record_boundary_alternative`,
   also reused for `after_record_end`/`run_unavailable_for_period`), rather
   than threading a second copy of the fact through.
3. **The Final/Late explanation for `run_policy_unsupported` assumed
   precipitation unconditionally.** A temperature question naming "Final-run"
   (which the parser rejects before a `Query`/variable exists, per ADR 0023)
   got IMERG's Late/Final explanation and a 2025-09-30 date that has nothing
   to do with temperature. Fixed by re-detecting the variable from the
   question text the same way the parser itself would
   (`parser._detect_variable`), and giving `_final_run_end` that variable
   instead of hardcoding `"precipitation"`; a variable with no Final
   alternative at all now gets an honest "no run choice for this variable"
   message instead of a borrowed one.
4. **A fixed "boundary has not been published" sentence was appended to
   every UNANSWERABLE district message**, contradicting `BOUNDARY_CUT`'s own
   wording (which says outright a boundary *is* stored, just stale or too
   small) - confirmed against Jaipur (G06) and against Delhi's
   `state_incomplete` message, where the sentence talks about one district's
   unpublished boundary on a message that is about thirteen districts in
   mixed states. Fixed by looking the real `DistrictStatus` up via the
   candidate's `district_id` (`Resolution` itself only exposes the
   resolver's one uniform `boundary_changed` code) and appending the
   sentence only for `DistrictStatus.MISSING` - the one status that is
   genuinely "no polygon exists."
5. **The gold suite's `must_mention` check only ever read `decision.message`,
   never `decision.suggested_alternative`**, which is how defects 2 and 3
   went undetected - R05 and R08 happen to be about precipitation, so the
   hardcoded/borrowed text looked right by coincidence. Not generalised into
   the parametrized gold loop (the wrong vocabulary differs per defect, not
   per gold item); instead, `TestFoundByAdversarialReview` pins each defect
   directly against the actual product/variable that exposed it.

A sixth issue, found while manually verifying fix 4's "ask about {state} as a
whole" alternative rather than by the review itself: Rajasthan (Jaipur's
state) is itself `state_incomplete` (9 abolished, 12 redrawn districts of its
own), so the alternative was a dead end that would itself refuse. Fixed by
checking the suggested state actually resolves before offering it
(`test_a_dead_end_state_alternative_is_not_suggested_when_the_state_is_itself_incomplete`).

## Consequences

- `golden.py`'s `compute_golden_entry` keeps using its own direct `analyse`/
  `verify` call path and does **not** call `decide()` - they serve different
  purposes (golden regression of the raw engine vs. a refusal with
  user-facing prose) and conflating them would make the golden file's
  "refused" entries depend on this module's wording, which is free to keep
  improving. Worth revisiting once P3-05's composer exists: the end-to-end
  CLI (P3-07) is the natural place to route through `decide()` first.
- Every `_SPEC_CODE_ALTERNATIVES` entry is one line of judgement about what a
  user should try next; a future spec-level problem code added to
  `check_spec` without a matching entry here falls back to a generic
  alternative rather than failing loudly - acceptable for v1, worth a test
  that enumerates `check_spec`'s own problem codes against this dict if the
  list keeps growing.
