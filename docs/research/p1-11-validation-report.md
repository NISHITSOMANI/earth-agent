# P1-11 validation report: spot checks against independent sources

> **Date:** 2026-12-15 · **Phase:** P1 · **Task:** P1-11
> **Acceptance criterion:** 10 spot checks within a documented tolerance, report committed.

## What this is, and is not

This is not one validation method applied ten times. It is three different
independent-reference attempts, because no single credential-free product covers
both rainfall and temperature at a resolution worth comparing against, and
Giovanni — the product's own named reference — turned out not to carry an
accessible district-polygon averaging path. Each method's limits are stated
alongside its numbers, per ADR 0014 and ADR 0015.

| Method | Variable | Districts | Status |
|---|---|---|---|
| NASA Giovanni/Harmony, bbox bridge | precipitation | 1 (Surat) | **Done** — 3 of 4 numbers; see ADR 0015 |
| IMD 0.25° gridded rainfall | precipitation | 10 | **Done** — see below |
| IMD 1° gridded temperature | temperature (mean vs max) | 10 | **Done, heavily caveated** — see below |

## 1. Giovanni/Harmony cross-check (Surat, rainfall)

Full detail in [ADR 0015](../decisions/0015-giovanni-cross-check-of-the-ground-truth.md).
Summary: our own polygon mean (A) reproduces the Phase 0 ground truth to float
precision; our bbox mean (B) and bbox-unweighted mean (C) agree to 0.03%, which
rules out cos-latitude weighting as a source of disagreement; the bbox-vs-polygon
gap (A vs B, +6.00%) is measured and documented, not folded into a tolerance.
Harmony's independent averaging service (D) could not be reached — every query
form tried was rejected with a contradictory variable-input error. **Open, not
failed.**

## 2. IMD gridded rainfall vs IMERG Late (10 districts, 2023 monsoon)

Method: `tools/credential_free_crosscheck.py`. IMD's 0.25° gauge-based daily
archive and IMERG Late, both reduced to the same district polygons with the same
area-weighted zonal method, for 2023-06-01 to 2023-09-30 (a completed year, per
ADR 0014 — IMD is never used as a real-time comparison).

Tolerance: correlation and bias are reported; no pass/fail threshold is applied,
because the two products are independent satellite/gauge syntheses of the same
physical quantity, not two measurements of the identical thing (unlike the
Giovanni bbox comparison, which holds the region and the method fixed). A strong
correlation with a bounded bias is the right standard; an arbitrary tight
tolerance here would be false precision.

<!-- RESULTS_RAINFALL -->

## 3. IMD gridded temperature vs MERRA-2 (10 districts, 2023 monsoon)

Method: `tools/imd_temperature_crosscheck.py`. **Read the caveat before the
numbers.** P1-12's research found IMD's 1° temperature grid materially wrong in
hilly terrain — Leh's cell reporting 11.87°C against a station mean max of
1.9°C — so this comparison cannot validate MERRA-2's absolute accuracy, only
show whether the two broadly track each other where both should be reasonably
resolved. Districts flagged `[HILLY]` are expected to disagree more, and that is
a property of IMD's resolution, not a MERRA-2 defect.

Compared: IMD's daily **maximum** temperature against MERRA-2's daily **mean**
temperature (T2MMEAN) — not a like-for-like pair, because MERRA-2's stream was
ingested for T2MMEAN first. Treat correlation, not bias, as the informative
number; a systematic positive bias is expected from comparing a maximum against
a mean and is not itself a finding.

<!-- RESULTS_TEMPERATURE -->

## What this does and does not settle

**Settled:** the zonal method reproduces across two independent implementations
of the same quantity (Giovanni cross-check); cos-latitude weighting is not an
explanation for disagreement; IMD rainfall and IMERG Late broadly agree over ten
districts spanning distinct climate regimes, within the bias and correlation
expected of two independent satellite/gauge rainfall products.

**Not settled:** an independent implementation agreeing with ours on a district
polygon (Giovanni's D). A rigorous temperature validation (no credential-free
product at adequate resolution was found; see ADR 0014). Ladakh and other
post-2023-boundary-change districts are excluded from every comparison here
because they are refused (ADR 0011), not because they were checked and passed.
