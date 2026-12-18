# 23. The deterministic parser is the production planner, and two wire-format gaps it surfaces

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** P3-03
- **Builds on:** [ADR 0007](0007-planner-model-and-decoding.md), [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0017](0017-region-resolution-never-guesses.md)

## Context

ADR 0007 measured the licence-clean local model at 50% exact-match accuracy on all
seven planner fields, failing hardest on `operation` and `baseline` - fields that
are pure arithmetic ("the N-year average ends the year before the query year"),
not language understanding. ADR 0008 then found no free hosting tier can run
Ollama at all, and Ollama Cloud does not support structured output. Together
these make the model unusable as the production path for either reliability or
hosting reasons. P3-03 is therefore not an optimisation layered in front of the
model - it is the thing a real request goes through, with the model (where one
runs at all) kept as a development aid for phrasings these rules miss.

## Decision

Build `earth_agent.agent.parser` as a pure-rule translator from English to the
existing `agent.schema.Query` wire format (unchanged from P0-07/P2-01), with
three properties that follow directly from "arithmetic, not language":

1. **Region names are matched against the real gazetteer, never guessed.**
   Every candidate word-span in the question is checked against
   `data.boundaries.get_district_index()` and the committed state name table -
   the same two tables `engine.regions.RegionResolver` is built from - through
   `DistrictIndex.lookup()` and `engine.regions.state_key()`. A span matching
   nothing is reported as `region_not_found`; nothing is invented. An
   ambiguous name (Aurangabad, Pratapgarh, ...) is passed through as literal
   text, not disambiguated here - disambiguation is the resolver's
   clarification to raise (ADR 0017), not a guess for the parser or the model
   to make.
2. **Season and baseline years are computed, not recognised.** "The N-year
   average" and "the previous N years" both resolve to a trailing window
   ending the year before the query starts, by subtraction, not by pattern
   matching against examples - there is no way for this to reproduce the
   four-in-22 baseline-year error ADR 0007 measured, because no judgement call
   is involved.
3. **Parsing translates; it does not refuse.** A coordinate pair, a future
   date, a pre-record date, a district whose boundary has changed - all parse
   to a well-formed `Query` carrying what the refusal engine (P3-04) needs.
   The only question that fails at the parsing stage outright is one naming a
   variable genuinely outside the lexicon (air quality, soil moisture, ...):
   there is no `Variable` member to carry, so there is nothing to translate.

## Two wire-format gaps, found while matching the parser against every gold item

Working through `benchmark/gold_v0.yaml`'s refusal items exposed two cases
where "parsing translates, it does not refuse" collides with what the
existing (unmodified) `Query`/`QuerySpec` can actually represent:

**R05 (before 1998, the IMERG record start).** `Query`'s own validator
(`_check_semantics`, built in P0-07) already calls `to_spec()` and raises for
any `SpecError` problem not in `PLANNER_PASSTHROUGH` - and `before_record_start`
is not in that set. So a 1975 question cannot become a `Query` instance at all,
by a decision this task does not touch. Rather than add a second, weaker
"invalid" code, the parser recovers the structured reason by matching
`\[([a-z_]+)\]` against the `ValidationError`'s own message - `Problem.__str__`
already formats every problem as `"[code] message"`, so this is reading back
what `Query` already says, not re-deriving it. `ParseResult.codes` ends up
`("before_record_start",)`, which is exactly what a future refusal engine
needs, even though `ParseResult.ok` is `False`. This is judged correct, not a
bug to route around: a pre-record period is not translatable into an
executable spec in this architecture, full stop.

**R08 (an explicitly named Final run).** `Query` has no field for run policy
at all - `RunPolicy` exists in `engine.spec` but was never wired into the
flat planner schema. Silently dropping "gauge-calibrated Final-run" and
answering from the default (Late) run would be exactly the silent
substitution this product exists to refuse: a correctly-computed number
under the wrong label, with no way for anything downstream to tell. The
parser therefore recognises the phrase (`final-run`, `final run`,
`gauge-calibrated`, ...) and declines to translate, returning
`run_policy_unsupported`, rather than mistranslate. Extending the wire format
with a `run` field is real future work - tracked here, not attempted, because
`schema.py` is explicitly out of this task's scope per the working plan.

## Coverage measurement

A synthetic held-out set: 10 question templates (total, mean, max, min,
timeseries, anomaly, both seasons) crossed with 40 real district names drawn
by fixed-seed sample from the committed, answerable gazetteer - 400 questions,
none authored to flatter the parser. Result: **400/400 (100%)** parse to a
valid `Query`. Separately and more importantly, all 14 `gold_v0.yaml`
answerable items round-trip to the exact spec the gold file names (variable,
region, type, dates, operation, and baseline window including the two
deliberately adversarial cases, G03's 10-year trailing window and G14's
20-year one), and all 8 refusal items behave as scoped above - see
`tests/test_parser.py`.

## Found by adversarial review

A 3-lens Workflow review (date/season/baseline arithmetic; silent-wrong-answer
risk; gazetteer/region-matching edge cases), each finding checked by an
independent verifying agent against the actual source. Four findings survived
verification and were fixed, each with a regression test:

- **Rabi off-by-one when "today" falls in January-March.**
  `_last_completed_season` anchored its candidate year at `today.year` for
  both seasons. For monsoon that is correct (the season starts and ends
  inside the same calendar year), but a rabi instance starting in year Y runs
  into Y+1, so with `today` itself inside Jan-Mar the function returned the
  rabi instance still *in progress*, not the one most recently *completed*.
  Fixed by anchoring rabi's candidate at `today.year - 1`.
  `test_last_rabi_in_january_means_the_season_that_already_ended`.
- **The `span_days` parameter was dead code**, present in
  `_last_completed_season`'s signature and at both call sites but never read
  inside the function - which is exactly why the rabi bug above went
  unnoticed: a parameter that looks like it makes the function
  duration-aware, but doesn't, invites trusting logic that isn't there.
  Removed rather than wired up, since the function does not need a duration
  once anchored correctly per season.
- **Keyword matching was plain substring containment**, not word-bounded:
  `"hot" in lower` matches inside "hotel", so a rainfall question mentioning
  a hotel, or any other word that happens to contain a keyword as a
  substring, could misclassify the variable. The same defect applied to the
  out-of-scope lexicon check. Fixed by routing every keyword/phrase check
  through `_contains_phrase`/`_contains_any`, which anchor each phrase with
  `\b` instead of using the `in` operator.
  `test_keyword_matching_is_word_bounded_not_substring`,
  `test_out_of_scope_phrase_matching_is_also_word_bounded`.
- **Comparative anomaly phrasings had no match in `_ANOMALY_WORDS`.**
  "Higher/lower/warmer/cooler than (the) average/normal/usual" - a
  perfectly ordinary way to ask for an anomaly - fell through every fixed
  phrase and silently became `Operation.MEAN`: a plausible-looking but wrong
  classification, exactly the failure mode this review existed to catch.
  Fixed with `_ANOMALY_COMPARATIVE_RE`, a regex rather than more fixed
  phrases because "than" and "the" are optional and the gap between the two
  halves varies. `test_comparative_anomaly_phrasings_are_recognised`.

**Noted, not fixed:** a decade phrasing ("rainfall in the 2020s") is not
recognised by `_YEAR_RE`/`_MONTH_YEAR_RE` and fails on `date_not_found`
rather than resolving to a ten-year span - tagged a nit by the reviewing
agent, since failing loudly is the correct behaviour for a form this parser
does not yet support, and no gold or synthetic question uses it. Worth
revisiting if real usage shows it's common.

The two wire-format gaps (R05, R08) described above were also surfaced while
building this module against the gold set, not by the adversarial review
itself, and are recorded there as the architecture finding they are rather
than patched around.

## Consequences

- The refusal engine (P3-04) can be built directly against `ParseResult.codes`
  for the cases this module already distinguishes
  (`variable_out_of_scope`, `region_not_found`, `date_not_found`,
  `run_policy_unsupported`, and any `SpecError` code recovered from a
  rejected `Query`), and against a successfully parsed `Query`/`QuerySpec`
  for everything else (sub-grid points, future dates, boundary changes).
- **Unverified / future work:** a `run` field on the wire format, so "Final
  run" can be requested and refused with its own honest reason
  (`run_unavailable_for_period`) instead of being declined at translation
  with a parser-specific code. Low priority until a real user asks for it -
  v1 only publishes the IMERG Late backbone by default (ADR 0005).
- The out-of-scope variable lexicon (`OUT_OF_SCOPE_VARIABLES`) is intentionally
  short - it covers the PRD's own named examples (air quality, soil moisture)
  and a handful of obvious neighbours, not every variable a user could ever
  name. A word outside both lexicons today fails on `region_not_found` or
  `date_not_found` instead of a clean `variable_out_of_scope`, which is a
  worse error message, not a wrong answer - worth revisiting once real usage
  data exists on what gets asked.

## Amendment (2026-12-18): naming no variable is not "out of scope"

The first hand test of the web app asked "what was average railfall in assam" and was told "That isn't
something this tool measures". The parser returned `variable_out_of_scope` for *any* question with no
recognised variable word, so a typo, a bare "weather" and "monsoon rains" (word-bounded matching of
"rain" does not reach "rains") all got the reply meant for "air quality". Plain inflections were
refused the same way: "temperatures", "hottest", "coldest".

- The vocabularies now list ordinary inflections (`rains`, `rainfalls`, `temperatures`, `hotter`,
  `hottest`, `colder`, `coldest`, `warmest`, `coolest`). Listed, not stemmed: a stemmer would read
  "rainbow" as rain. `rainy` is left out on purpose: "rainy days" asks for a count of days, an operation
  this product does not have, and answering it with a rainfall total would answer a different question.
- A question naming no variable now fails with a new code, `variable_not_found`. `variable_out_of_scope`
  is kept for a variable the lexicon knows the product does not carry.
- For a near-misspelling of "rainfall", "precipitation" or "temperature" (difflib ratio >= 0.8, words of
  five letters or more) the refusal says "did you mean 'rainfall'?". It is still a refusal: the question
  is never answered as if the corrected word had been written, the same rule as near-miss place names.
