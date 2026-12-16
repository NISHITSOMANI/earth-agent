# 19. The verifier: scoped to the daily series, reject vs caveat, confidence as resolution

- **Status:** Accepted
- **Date:** 2026-12-16
- **Phase:** P2-07
- **Builds on:** [ADR 0003](0003-llm-plans-code-computes.md), [ADR 0018](0018-analysis-and-anomaly-engine.md)
- **Never-cut item:** §8 of the implementation plan names this module explicitly; it does not get
  descoped if the project falls behind.

## Context

`engine.__init__`'s own docstring named the verifier's job before any of Phase 2 was built: "the
last line of defence before an answer reaches a user: it checks units, physical bounds, fill
values and data coverage, and flags the known bias of comparing a provisional recent period
against a final-data climatology." P2-03 and P2-04 compute a number; this task decides whether it
may be shown, and how confidently.

Two design questions had to be settled before writing a single check.

**Check what, against what?** An `AnalysisResult` carries both the daily series and aggregates —
a season total, a mean, an anomaly's percent. A per-day physical bound (IMERG's rainfall is never
above 2000 mm/day) does not hold for a season *total*, which can honestly exceed it, nor for an
anomaly's percent or percentile, which have no physical bound at all. The wrong scope would flag
every good monsoon total as impossible.

**Is "provisional" a property of one answer, or of the product?** IMERG Late lacking gauge
calibration is true of every answer it produces, not a reason to trust one particular number less
than another built the same way. Collapsing that into "confidence" would make confidence say
nothing a reader couldn't already tell from the product name.

## Decision

### Bounds and fill-value checks run on the daily series only

`result.series` — the variable's own per-day values, always within its registered range whatever
the operation — is the only thing checked against the registry's `valid_min`/`valid_max` and
`fill_value`. The headline `value`, an anomaly's `absolute`/`percent`/`percentile`, and a baseline
window's aggregate are never checked this way: if every day that built an aggregate is in bounds,
the aggregate needs no separate check, because a sum or mean of in-range numbers is whatever that
sum or mean can honestly reach. All four conversions (`valid_min`/`valid_max`/`fill_value`, in
native units) are converted to the series' own display units through the same `units.py` functions
P2-03 uses, not compared against the raw native figures, so a Kelvin fill sentinel of `1e15` is
compared against a Celsius series correctly.

### Two severities: reject and caveat

`reject` — the number should not be shown: coverage below `MIN_COVERAGE_FOR_TRUST` (0.5), no data
at all, a fill sentinel found where a value should be, a value outside its registered physical
range, or a non-finite number. All four are evidence of an upstream bug or a request too thin to
answer, not an unusual day of weather.

`caveat` — true, and must be said: a missing or partially covered day short of the reject
threshold, the registry's own standing caveats for the product (not gauge-calibrated, coarse grid,
UTC-day convention), a version token or processing stream actually crossed by this specific answer,
a baseline that overlaps the period it judges, or a baseline sitting at the five-year floor.

The verifier does not decide what a rejected answer is told to the user — that is the refusal and
answer-composition layer's job (P3-04, P3-05). It decides whether a number may be shown, with a
reason carrying a stable code.

### Registry limitations are surfaced wholesale, except the one that is conditional

Every `caveat`-severity limitation the registry declares for the product and variable is attached
to every answer — this *is* the provisional-vs-final bias requirement: IMERG Late's
`not_gauge_calibrated` limitation already says exactly what that caveat needs to say, so the
verifier surfaces it rather than re-deriving it. One limitation, `imerg.late.version_token_change`,
is gated instead of surfaced unconditionally: its own text says "any series crossing 2026-03-03
spans two processing versions," which is a fact about a specific answer, not about the product, so
it fires only when the answer's `version_tokens` (period and, for an anomaly, baseline windows
together) actually contain more than one token.

### Confidence measures resolution and sample size, never the product's tier

Being built from IMERG Late is a caveat on every answer that product produces; it is not a reason
to call one particular Late answer less trustworthy than another. Confidence instead answers "how
much does this specific number rest on": whether its coverage is complete, whether it rests on one
grid cell or several (MERRA-2's district-is-about-one-cell problem, ADR 0006), whether its region
carries a boundary caveat (Leh's unadministered extent), and — for an anomaly — whether its
baseline sits at the five-year floor or holds a window with its own incomplete coverage. Four
independent factors; two or more caps confidence at `MEDIUM`, and any rejection forces `LOW`
outright, since a number that should not be shown is not a number to be confident in.

## Alternatives considered

- **Check bounds against the headline value too.** Rejected: produces exactly the false positive
  the module exists to avoid — a legitimate 1333 mm seasonal total flagged against a 2000 mm/day
  *daily* bound.
- **Treat every registry caveat as a confidence factor.** Rejected: conflates "this answer rests on
  thin evidence" with "this product has a documented limitation", which would make every single
  IMERG Late answer report `MEDIUM` confidence regardless of how complete it actually is, telling
  the reader nothing they could not already infer from the product name.
- **Let the refusal engine (P3-04) own the reject/caveat distinction.** Rejected for this layer: a
  fill-value leak or an out-of-range value is a property of the *computation*, discoverable only by
  looking at what was actually read from the store, not of the *question* the refusal engine
  reasons about before any number exists.

## Found by adversarial review, fixed before commit

Three lenses, each independently verified, found five real defects — one in the bounds/fill check,
two in coverage and confidence, and two that the same root cause explains: the first draft never
looked past the query period at all.

- **A baseline window's own daily values were never checked for a fill-value leak or a bound
  violation.** `_check_series_values` only ever scanned `result.series` — the query period.
  `BaselineWindow` carried only an already-aggregated `value`, never its per-day series, so a
  corrupted day inside *any* baseline year was summed straight into the normal with nothing to
  catch it: a reproduction seeded one day of a 2021 baseline window with precipitation's own fill
  sentinel (`-9999.9`) and got a clean (wrong) anomaly with no rejection at all. Fixed by giving
  `BaselineWindow` its own `series` field, built the same way `AnalysisResult.series` is, and
  reusing the one bounds/fill scanning function — parameterised on the series and a scope label —
  for the query period and every baseline window alike, rather than writing the check twice.
- **The coverage reject floor counted days, not weight, so a result built from a sliver of the
  region's weight on every single day still passed.** `MIN_COVERAGE_FOR_TRUST` compared against
  `n_days_with_data / n_days`, which counts a day as fully present the instant *any* non-null value
  exists for it — a day where 1% of a district's grid-cell weight carried data counted exactly the
  same as a day with full coverage. A reproduction built a 30-day total where every day rested on
  1% of the district and it passed with `ok=True`. Fixed by adding `Coverage.mean_weight_fraction`
  — the mean of every day's weight fraction over the whole period, missing days counted as zero —
  and checking *that* against the trust floor instead of the day-count fraction, which catches both
  failure modes (missing days and thinly covered ones) with one number.
- **Two confidence factors fired from the same root cause, collapsing an ordinary majority-covered
  answer to the same `LOW` label as a fully rejected one.** `not coverage.complete` and
  `coverage.fraction < 0.8` were independent boolean factors, and a routine 73%-covered total
  tripped both — two factors meeting the `LOW` threshold, identical to a result with no data at
  all. Fixed by collapsing coverage into one factor with two tiers (`coverage_poor` below 80%,
  `coverage_minor_gap` above it but still incomplete), so one shortfall never counts twice.
- **A baseline window resting on a single grid cell never lowered confidence**, because
  `_confidence_factors` checked `result.coverage.n_cells` (the query period's) but never
  `window.coverage.n_cells` for any baseline year — a normal built entirely from single-cell
  windows reported the same confidence as one built from well-resolved ones, as long as the query
  period itself had more cells. Fixed by extending the `single_cell` factor to the baseline
  windows too.
- **The fill-value tolerance was tighter than the store's own float32 precision.** The derived
  store writes every value as `pyarrow.float32()`; MERRA-2's `1e15` fill sentinel round-trips
  through that format to `999999986991104.0`, about 1.3e7 away from the registered figure — larger
  than the first version's `fill * 1e-9` tolerance, so a realistic leaked fill value was missed
  entirely and mis-reported as an ordinary bound violation instead. Fixed by sizing the tolerance
  from float32's actual machine epsilon (`2**-23`) rather than an arbitrary relative figure.

All five are now pinned as regression tests in `tests/test_verify.py`, seeded with the exact inputs
the review used to find them (including a `numpy.float32` round-trip for the fill-precision case).

## Consequences

- `VerifyIssue` codes are stable strings, matching the registry's own limitation codes where one
  applies, so a later refusal or answer-composition layer can switch on them without parsing
  English — the same contract `engine.spec.Problem` already established for query validation.
- A baseline window's per-window coverage check in `_check_anomaly` is not dead code even though
  `anomaly.analyse_anomaly` already enforces completeness before returning: a mean-aggregated
  (temperature) window can pass that gate with up to 2% of its days missing, and the verifier's
  per-window check is what surfaces that remainder as a named caveat.
- Every check in this module reads an already-computed `AnalysisResult`; none of them re-derive a
  number the engine already produced. A check that recomputed what P2-03/P2-04 computed would only
  ever catch the same bug twice, never a different one — which is exactly why the baseline-window
  fill/bound check above had to be fixed by *retaining* the window's series for the verifier to
  read, not by giving `anomaly.py` its own second copy of the bounds logic.
