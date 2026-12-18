# 39. Comparing two periods; refusing comparisons the rules cannot read; offering the days so far

- **Status:** Accepted
- **Date:** 2026-12-19
- **Phase:** found hand-testing P4 (no plan task)
- **Builds on:** [ADR 0023](0023-deterministic-parser.md), [ADR 0024](0024-refusal-engine-v1.md), [ADR 0026](0026-number-guard.md), [ADR 0038](0038-ai-written-report-app-fills-every-number.md)

## Context

Three questions typed into the web app on 2026-12-18 and 2026-12-19:

- **"rainfall in ahmedabad in july 2026 compared to july 2022"** was refused with `baseline_incomplete` for
  2001–2020. "compared to" was one of the parser's anomaly phrases, so the question became July 2026
  against the 2001–2020 *normal*. With 2025 in place of 2026 the store covered the normal, and the app
  answered that comparison, which nobody had asked for. It did not say it had swapped "July 2022" for
  "the 2001–2020 normal".
- **"Was the 2023 monsoon in Bengaluru drier than the previous 10 years?"** got a plain seasonal total. The
  comparative pattern required "average/normal/usual" after "than", so the comparison was dropped
  silently.
- **"rainfall in ahmedabad in 2026"**, asked in December 2026, was refused (`latency_unavailable`, the
  31 December is not published) with nothing the user could do but retype the dates.

The first two are the failure this product exists to refuse: an answer to a different question.

## Decision

**A comparison is split where it is introduced.** The parser looks for "compared to/with", "in comparison
to/with", "relative to", "versus", "vs", "against", or "than" after a comparative word ("wetter",
"hotter", "more", ...). The text before the marker names the period asked about; the text after it names
what it is compared with.

- **Compared with a normal** ("normal", "usual", "average", "the previous N years", "the N-year
  average"): an anomaly, always. The comparative pattern no longer has to match for this.
- **Compared with a period:** a month and year, a season and year, ISO dates, or a bare year, which means
  the same window in that year ("July 2026 compared to 2022" is July 2022). The question is the first
  period's total, average, highest or lowest, plus a `compare_period`. A day-by-day series or an anomaly
  cannot be compared this way and is refused.
- **Anything else** ("compared to Mumbai", "more than 100 mm", two years at once, a period against
  itself): `comparison_not_understood`, refused with what *can* be compared. Never answered without the
  comparison.

**The compared period is checked like the first**, against the record and the clock. It goes through
`parse_spec`, not `model_copy`, because a copy is not re-validated: the first version allowed rainfall
"compared to 1990", before IMERG begins. A clarified place keeps its comparison across the resume.

**`compose()` computes both periods** with the same engine and verifier, and states both values and the
gap between them as displayed (the anomaly rule): "... was 378.42 mm, compared with 416.61 mm over
2022-07-01 to 2022-07-31: 38.19 mm less (9.2% less)." Rules for the gap:

- The percentage is given for rainfall only, and only against a non-zero amount.
- The direction is "more/less" for rainfall and "higher/lower" for temperature, decided in code.
- If either period cannot be computed, the whole answer is withheld: half a comparison is not an answer
  to it.
- The number guard accepts the compared period's days (`Answer.compare_chart_data`).

The web app charts both periods. The AI report (ADR 0038) gets a `{{comparison}}` slot whose direction
is the app's.

**A period not over yet** (start published, end not) is refused as `period_not_complete`, not
`latency_unavailable`. The refusal carries a `suggested_question` for the days so far, e.g. "Total
rainfall in Ahmadabad from 2026-01-01 to 2026-12-18". It is written from a template and offered only
if the parser reads it back as exactly the same request with the shorter period. The web app shows it as
an "Ask:" button: one click asks it, and nothing is computed until then. No question is offered for a
comparison, because the template would drop the comparison.

## Consequences

- "compared to <year>" now means that year, not the normal. "Compared with normal" or "the previous
  N years" still give an anomaly.
- The AI report's checks gained time claims the model cannot know ("previous year", "long-term",
  "historical", ...): the first comparison report called July 2022 "the previous year" of July 2026.
- The offered question ends on the newest day expected to be *published*. The store can lag that by a
  day or two until the nightly update runs; the composer then reports the gap honestly.
- The reproducible notebook for a comparison reproduces the first period only.
- Comparing two places is not supported; it is refused by name.
