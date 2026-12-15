# 13. The climatology baseline is 2001–2020, and requested windows are also first-class

- **Status:** Accepted
- **Date:** 2026-12-15
- **Phase:** P1-07
- **Resolves:** decision **D-BASE** in the implementation plan, left open by Phase 0
- **Evidence:** the verified record spans in [ADR 0005](0005-imerg-late-run-as-backbone.md) and the product registry; the gold question set in `benchmark/gold_v0.yaml`

## Context

An anomaly is a number minus a normal. The plan left the normal undecided —
*"Climatology baseline period | P1-07 | Open (e.g. 2001–2020)"* — and Phase 0 did
not close it.

Looking at the gold questions makes it clear why one answer was never going to be
enough. Both anomaly questions specify the window **in the question**:

| | Question | Baseline |
|---|---|---|
| G03 | "Was the 2024 monsoon in Latur wetter or drier than **the 10-year average**?" | 2014–2023 |
| G14 | "Rainfall in Cuttack during kharif 2021 compared with **the previous 20 years**." | 2001–2020 |

Both are *trailing* windows ending the year before the query. Neither is a fixed
climate normal. So a design that precomputed one fixed baseline and nothing else
would fail the benchmark it is measured against — while a design that computed
only what each question asked for would make two answers incomparable: "15% above
normal" in Surat and "15% above normal" in Thrissur would be claims about different
decades.

## Decision

**Both kinds exist, and they are named differently so nobody confuses them.**

### The reference baseline is 2001–2020

Used whenever a question says "normal" or "average" without naming a window. Fixed,
so every such answer compares against the same twenty years and two answers are
comparable with each other.

Why this window:

- **It sits entirely inside both records.** IMERG Late runs from 1998-01-01 and
  MERRA-2 from 1980-01-01. 2001–2020 is comfortably inside both.
- **One period for both variables.** A rainfall anomaly and a temperature anomaly
  in the same answer then refer to the same twenty years. Using each product's
  longest available window would be defensible in isolation and confusing together.
- **Twenty years, ending on a decade boundary.** Conventional, and easy to state on
  an answer card without explanation.
- **It leaves 1998–2000 available to query** while keeping them out of the normal.

Why **not** 1991–2020, WMO's current standard normal: IMERG begins in 1998 and
cannot cover it. Publishing a 23-year window under the "1991–2020" label would be
exactly the quiet approximation this product exists to avoid, and publishing
different baselines for rainfall and temperature under the same word "normal"
would be worse.

### Requested baselines are computed on demand

Any `YYYY-YYYY` window the question asks for, computed from the daily store when
the question is asked. They cannot be precomputed, because every pair of years is
a valid request. The answer card names the window, always — a trailing average is
only meaningful if the reader knows which years it covers.

### How a daily normal is computed

Over a **centred ±5-day window**, not a single date. Twenty samples of "15 June" is
a noisy estimate of normal mid-June rainfall; the same twenty years across eleven
days is 220 samples of the same season. The window width is stored on every row,
because a normal computed one way is not interchangeable with one computed another
and a reproducible answer has to say which.

Days are keyed on **(month, day)**, not day-of-year: day-of-year shifts every date
after February in a leap year, which would smear every normal by a day for three
years in four.

Normals resting on fewer than **60 samples** are flagged `thin`. An anomaly against
five samples is arithmetic, not climatology.

Missing days are **skipped, not treated as zero**. An absent day and a dry day are
different, and collapsing them would bias every normal downwards by exactly the
fraction of days we failed to ingest.

## Consequences

- The store carries one reference climatology per product and variable, plus
  whatever requested windows are computed at answer time.
- **A residual leap-day effect is accepted and documented.** Within five days of
  29 February, leap years contribute one more sample than other years, so those
  eleven slots are very slightly weighted towards them — about one sample in 220
  over a twenty-year baseline. It is recorded in the module docstring and pinned by
  a test, because it is the kind of thing that looks like a bug when found later.
- **An unresolved tension, for P2-04 and P3-02 to settle.** `agent/schema.py`
  requires a baseline to end strictly before the query period starts. That rule is
  right for a trailing window — it is what stops a planner answering "the 10-year
  average" with `2021-2022` — and wrong for a fixed reference normal, under which
  comparing 2015 against the 2001–2020 normal is ordinary climatology that the
  validator would currently reject. The rule is **not changed here**: it is tested
  behaviour in another phase's module, and changing it quietly while building the
  data layer is how a schema ends up meaning two things. The fix belongs with the
  anomaly feature, and should probably be a minimum-length rule plus a flag for an
  overlapping window rather than a prohibition.
- The reference climatology cannot be built until 2001–2020 is ingested.
  `tools/build_climatology.py --coverage` reports exactly which years are ready, and
  refuses to build from a baseline the store does not fully cover rather than
  quietly computing one from the years that happen to be present.
