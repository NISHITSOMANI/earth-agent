# 18. The analysis and anomaly engine: what a number means before it is computed

- **Status:** Accepted
- **Date:** 2026-12-16
- **Phase:** P2-03, P2-04
- **Builds on:** [ADR 0016](0016-production-query-spec.md), [ADR 0017](0017-region-resolution-never-guesses.md), [ADR 0013](0013-climatology-baseline.md)

## Context

P2-03 and P2-04 are the first code that reads stored values and turns them into an answer.
Three questions had to be settled before any arithmetic was written, because getting them wrong
produces a number that is confidently published and quietly false.

1. **What is a state's daily value?** The store holds district rows only. ADR 0017 fixed *which*
   districts a state resolves to; this phase computes the number itself.
2. **What is "total rainfall" in Celsius, and what is a temperature anomaly in percent?** Units
   and the kind of quantity (a level versus a difference) are easy to get right separately and
   easy to get wrong together.
3. **What, precisely, is a climatology anomaly?** ADR 0013 named the baseline; it did not name
   what gets compared against it.

## Decision

### A state's daily value is the weighted mean of its districts

Because districts do not overlap, the mean over their union is exactly the weighted mean of the
district values, weight = district total zonal weight × that day's weight fraction. The total
weight is computed once by the zonal pipeline and exported by `data.store.write_district_weights`
into `store/<product>/district_weights.parquet` on every build, so the live service needs neither
shapely nor the weight cache — only a small Parquet file already shaped like the rest of the store.

### Units: a level and a difference convert differently, in exactly one place

`engine/units.py` holds the only unit conversions in the engine. A level (300 K → 26.85°C) takes
the registry's declared offset; a difference (1.2 K → 1.2°C) never does. A rainfall total, a daily
extreme and a time series are depths (`mm`); a mean over days is a rate (`mm/day`) — the registry's
`aggregation` field decides which, per variable, so the engine never hard-codes it. A table keyed
on the registry's own `(units, display_units)` pairs is checked by a test against every variable
the registry declares a `query_variable` for, so a new product with a new unit fails at test time.

### An anomaly compares like with like: the natural aggregate over the same calendar window

"The 2024 monsoon's rainfall compared with the 10-year average" means: take the variable's natural
aggregate over the period (a **total** for rainfall, a **mean** for temperature — the registry's
`aggregation` field again), compute the same aggregate over the same calendar window shifted into
each baseline year (`QuerySpec.baseline_periods()`, built in ADR 0016), and compare. This is a
sentence a person can check by hand, which is the actual acceptance bar for an anomaly feature:
nobody can hand-verify a daily-climatology convolution, and everybody can hand-verify ten season
totals averaged together.

**Not the daily climatology.** P1-07's `±5-day`-windowed daily normals are right for a chart and
wrong here: summing smoothed daily normals over a season smears rain across the season's edges,
and a percentile is not additive — the 90th percentile of a season total is not the sum of daily
90th percentiles. The two methods are reconciled, not merely different: setting the daily window
to zero and reading every baseline year in full makes them compute the same number, and a test
holds them to that equality.

### Three measures, each withheld when it would not mean what it claims to

- **Absolute** — `value - normal`, always available, a difference (no Kelvin offset).
- **Percent** — only for a summed variable and only when the normal is positive. A percentage of
  a temperature *level* depends on whether it is written in Celsius or Kelvin (26.85°C is "10%
  above" 300 K's... what?), so it is not a quantity and is never computed, with a stated reason.
  A zero or negative rainfall normal makes any rain "infinite percent above normal"; withheld,
  with a stated reason, rather than returning `inf` or raising.
- **Percentile** — a **mid-rank** percentile: `100 × (below + 0.5 × equal) / N`. A value above
  every one of N baseline windows scores `100 × (N - 0.5)/N`, never 100 — N years cannot establish
  that something exceeds every year there will ever be.

### Both sides of the comparison must be complete, by the registry's own rule

A baseline window counts only if it holds every day (a summed variable) or at least
`MIN_WINDOW_COMPLETENESS` (98%, mirroring `data.climatology.MIN_YEAR_COMPLETENESS`) of its days (a
mean variable) — unchanged from the climatology module's existing rule. **The query period is now
held to the same rule**, which was not true of any earlier draft and was found necessary rather
than designed in: a store year holding 31 of 366 days produced an anomaly that was arithmetically
a partial total against a complete normal, and read as "the 2024 monsoon was 59% below normal." A
plain total over a short period is still computed — "how much rain fell in the days we hold" is a
true statement about those days — but an anomaly over a short period is not a true statement about
anything, so it is refused, naming exactly how short.

## Alternatives considered

- **Build the state value from the zonal weight cache and shapely at answer time.** Rejected: it
  would make the live, free-tier service depend on shapely and a multi-megabyte `.npz` cache for
  every question about a state, for a number that is a weighted mean over 736 rows either way.
- **Treat a temperature anomaly as a percent of the Kelvin value.** Rejected outright: the result
  depends on the arbitrary zero of the Kelvin scale rather than on anything physical, and would
  read as a real number to someone who did not know to distrust it.
- **Use the daily climatology's percentile/normal for a season-length anomaly.** Rejected: not
  additive, and smears the baseline window's edges into its neighbours (§ above). Named explicitly
  because it is the most tempting shortcut — the climatology module already exists and computes a
  percentile — and the wrong one for this question.
- **Allow an anomaly over a partial period, flagged as partial.** Rejected after it produced an
  anomaly result that *was* the artifact described above. A flag a prose composer might drop is
  not a strong enough guard for a number this likely to be quoted verbatim.

## Found by adversarial review, fixed before commit

Two bugs in the first draft contradicted decisions already written above, in ways a synthetic
test (not yet written) would have caught immediately and the real store's near-complete years
did not exercise.

- **The completeness rule only checked for a missing day, not a thinly covered one.** "Both sides
  of the comparison must be complete" was implemented as `n_days_with_data == n_days` — every day
  had *some* value — without checking `weight_fraction`. A baseline window where every day had a
  value built from 5% of the district's grid-cell weight passed, and an amplified, largely
  fabricated number was averaged into the normal: a reproduction built a 10×-inflated "baseline"
  from five such windows and got a clean `-99%` anomaly, no refusal. Fixed by routing the check
  through `Coverage.complete` (already defined, already used by `region_series`'s own per-day
  logic) instead of a second, weaker one written by hand in this module.
- **`mid_rank_percentile` computed the plain mid-rank formula, not the clamped one its own
  docstring promised.** "A value above every window scores 100 × (N − 0.5)/N, not 100" was true of
  the text, not the code: a value strictly outside the baseline sample returned exactly 100.0 or
  0.0. Fixed by clamping the rank to `[0.5, N − 0.5]` before dividing, which is now exercised by
  explicit edge-case tests (`tests/test_anomaly.py::TestMidRankPercentile`) rather than only by the
  docstring's prose.

Both reached review because `tests/test_anomaly.py` did not exist yet — every test that had
touched an anomaly was one line in `test_analysis.py`, written against the real store, whose
baseline years all happened to be either fully present or already refused by the day-count check.
Neither bug could show itself on data that complete. The module now has its own test file,
including a `MemorySource` reproduction of the partial-weight failure pinned as a regression test.

## Consequences

- `engine/source.py`'s `Source` protocol (`ParquetSource` over the real store, `MemorySource` for
  tests) is the only way the engine reads stored values. A golden test (P2-10) can point a
  `ParquetSource` at a small committed copy of the store instead of the multi-gigabyte real one.
- `ParquetSource.metadata()` refuses to answer across two year files whose provenance disagrees —
  a boundary vintage or method changing mid-rebuild would otherwise let a seasonal total silently
  sum two different definitions of the same district.
- `math.fsum`, not `sum`, for every aggregate: the total is independent of the order rows came back
  in, which is what lets an exported notebook (P2-09) reproduce the number exactly regardless of
  how it re-reads the store.
- Every result carries `version_tokens`, every processing-run token the *query period* actually
  read; an anomaly additionally carries `anomaly.baseline_version_tokens` for the baseline windows,
  kept separate because the two halves of a comparison can legitimately sit on different sides of
  IMERG's V07B→V07C switch or a MERRA-2 stream boundary and an answer needs to say which is which,
  not merge them into one set that no longer says which token covered which number.
