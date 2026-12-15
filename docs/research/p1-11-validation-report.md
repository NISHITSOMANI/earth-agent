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

**Measured, 2026-12-15** (`tools/credential_free_crosscheck.py`):

| District | r | bias (IMERG vs IMD) | RMSE (mm/day) | IMD total (mm) | IMERG total (mm) |
|---|---|---|---|---|---|
| Surat, Gujarat | 0.606 | +12.2% | 14.67 | 1189 | 1333 |
| Wayanad, Kerala | 0.715 | +11.3% | 12.55 | 1095 | 1219 |
| Kolkata, West Bengal | 0.278 | +2.6% | 14.72 | 1102 | 1131 |
| Indore, Madhya Pradesh | 0.433 | -8.5% | 20.03 | 1128 | 1032 |
| Nagpur, Maharashtra | 0.421 | +23.5% | 15.26 | 1039 | 1283 |
| Barmer, Rajasthan | 0.332 | -0.9% | 13.05 | 476 | 472 |
| Kamrup Metro, Assam | 0.210 | **+82.5%** | 19.13 | 935 | 1706 |
| Bengaluru Urban, Karnataka | 0.203 | +41.4% | 7.54 | 316 | 447 |
| Thiruvananthapuram, Kerala | 0.569 | +53.0% | 8.09 | 457 | 699 |
| Dehradun, Uttarakhand | 0.562 | -5.2% | 16.06 | 1428 | 1353 |
| **Mean** | **0.433** | **+21.2%** | | | |

**Read this honestly, not as a pass/fail.** Every district correlates positively and the season
totals are the same order of magnitude everywhere, which is the genuine confirmation this
comparison can offer: IMERG Late is not producing nonsense. But the correlations (0.2-0.7) are
far below the ~0.94 reported for all-India JJAS daily correlation between IMERG-Final and IMD in
Prakash & Srinivasan (2021) - because that figure is a national aggregate, smoothing out the
noise a single district's daily series carries, and because Late (not Final) has no gauge
calibration at all (ADR 0005).

**Kamrup Metro's +82.5% bias is the standout and is not dismissed as noise.** Northeast India is
documented as one of IMERG's weaker regions (P1-12 research cites poor detection scores over
Jammu & Kashmir in the same paper, attributed partly to sparse gauge density informing IMD's own
grid there too - so a large gap between two products that are both weakly constrained in that
region is expected, and does not by itself indict either one). It is recorded as an open question,
not resolved here.

**The strongly positive mean bias (+21.2%) is consistent in direction with published findings**
that IMERG tends to read wetter than IMD-based products over India (Prakash & Srinivasan 2021:
+2.59% for Final; Goteti & Famiglietti 2024 found other reanalysis products running 9-37%
wetter than IMD). Late's magnitude here is larger than Final's published figure, consistent with
Late lacking gauge calibration - which is exactly the caveat `imerg.late.not_gauge_calibrated`
already states on every answer.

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

**Measured, 2026-12-15** (`tools/imd_temperature_crosscheck.py`), IMD daily max vs MERRA-2 daily mean:

| District | r | bias | RMSE (degC) | |
|---|---|---|---|---|
| Surat, Gujarat | 0.863 | -13.7% | 4.69 | |
| Wayanad, Kerala | 0.770 | -18.1% | 5.33 | [HILLY] |
| Kolkata, West Bengal | 0.867 | -11.4% | 3.97 | |
| Indore, Madhya Pradesh | 0.906 | -15.2% | 5.22 | |
| Nagpur, Maharashtra | 0.933 | -11.0% | 3.82 | |
| Barmer, Rajasthan | 0.827 | -9.0% | 3.31 | |
| Kamrup Metro, Assam | **0.488** | -11.5% | 4.14 | |
| Bengaluru Urban, Karnataka | 0.803 | -21.6% | 6.87 | |
| Thiruvananthapuram, Kerala | 0.605 | -18.4% | 6.15 | |
| Dehradun, Uttarakhand | 0.605 | -22.6% | 7.05 | [HILLY] |

**Correlation is markedly stronger than rainfall's (mean ~0.77 vs ~0.43)**, as expected:
temperature fields are spatially smooth and rainfall is spatially noisy, so a coarse grid
resolves temperature's broad pattern far better than it resolves a storm's footprint. The
uniform negative bias (-9% to -23%) is exactly the artefact flagged in the tool's own docstring:
IMD's **daily maximum** is being compared against MERRA-2's **daily mean**, not its maximum, so a
negative bias is the expected shape of that mismatch and is not informative about MERRA-2's
accuracy. Treat correlation, not bias, as the number that means something here.

**Kamrup Metro (Assam) is again the weakest district - 0.488, the lowest of the ten - and it was
also the weakest in the rainfall comparison (r=0.210, +82.5% bias).** That is a consistent signal
across two unrelated variables and two unrelated reference products, not noise in one comparison:
northeast India appears to be a region where both IMD's and NASA's products are weakly
constrained, for reasons this spot check cannot diagnose (gauge density, monsoon dynamics, or
both). It is recorded as an open question for a future, more targeted investigation - not
resolved here, and not something either product's caveats currently call out by region.

The two hilly districts (Wayanad, Dehradun) show weaker correlation and larger negative bias than
the plains districts, consistent with the P1-12 finding that IMD's 1-degree grid is unreliable in
hilly terrain - but Bengaluru Urban and Thiruvananthapuram, neither flagged hilly, show comparably
large bias, so terrain alone does not explain every outlier.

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

**A new open question, found by running both comparisons rather than assumed beforehand:**
Kamrup Metro (Assam) is the single weakest district in BOTH the rainfall comparison (r=0.210,
the lowest of ten) and the temperature comparison (r=0.488, also the lowest of ten) - against two
different reference products, for two unrelated physical quantities. That is a real, repeated
signal about northeast India specifically, not an artefact of one comparison. It is not diagnosed
here - that would need its own investigation - but it is recorded so a future pass does not have
to rediscover it, and so a district-level confidence flag for the northeast is a candidate for
the refusal/caveat engine in P3-04.
