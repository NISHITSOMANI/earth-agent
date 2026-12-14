# 5. IMERG Late is the backbone; Final is opt-in

- **Status:** Accepted
- **Date:** 2026-12-14
- **Phase:** P0-09
- **Supersedes:** the run-selection design in the feasibility report §3.4
- **Evidence:** [Phase 0 research findings §1](../research/phase0-findings.md)

## Context

The PRD, the feasibility report and the implementation plan all treat **IMERG Final** as the
citation-grade path, with a production latency of about 3.5 months.

That is no longer true. `GPM_3IMERGDF` has **no data after 2025-09-30**. CMR marks it
`CollectionProgress: COMPLETE`, and the newest granule is dated 2025-09-30 — a **440-day gap**. NASA
stopped the V07 Final record deliberately because its parent products moved to V08, and V08 Final, though
projected for fall 2026, has still not appeared in CMR.

The obvious repair — "use Final for dates on or before 2025-09-30, Late after that" — is wrong, and the
reason is worth recording. Every multi-year query this product exists to answer (droughts, monsoon
comparisons, decadal trends) crosses that boundary. A date-triggered switch would therefore force exactly
the silent run-mixing that [product rule 3](../../IMPLEMENTATION-PLAN.md) forbids, inside a single chart
series, at a discontinuity the user cannot see.

`GPM_3IMERGDL` (Late) has **10,573 granules, one per day from 1998-01-01 to the present, with zero
gaps** — the only IMERG daily product that spans the whole record and is still flowing.

## Decision

1. **Late (`GPM_3IMERGDL`, DOI `10.5067/GPM/IMERGDL/DAY/07`) is the default backbone** for every
   rainfall query, at every date, including historical ones. One homogeneous series, no seams.
2. **Final is an explicit opt-in**, offered only for periods ending on or before 2025-09-30, for users
   who want the gauge-calibrated record. Choosing it is a user action, never a system default.
3. **Early is not ingested in v1.** Late's ~14 h latency is sufficient for a daily district product, and
   a third run triples the run-mixing surface for little gain.
4. **A chart series never mixes runs.** The run is a property of the whole answer, shown on the card.
5. **Late is not perfectly homogeneous either.** It switches V07B → V07C at 2026-03-03, when GPROF V08
   entered the hybrid run. The answer card records the **granule-level version token**, not just the CMR
   collection version, which stays `07` across that boundary and is therefore not reproducible alone.

## Consequences

- **The product can answer recent questions.** Under the old design it could not have answered anything
  about the last 14 months.
- **Late is not gauge-calibrated.** District rainfall from Late is a materially different number from
  Final. This is a correctness and honesty matter, not a metadata label: the answer card must say which
  run produced the number and what that means.
- **Never hard-code `07`.** When V08 Final ships, DOIs change and the entire 1998-present record is
  reprocessed under new identifiers. Every cached number and stored citation will need regenerating, so
  the version is read from CMR at query time and stored per answer.
- Re-check `gpm.nasa.gov/data/news` and the CMR wildcard query for V08 periodically. When it lands, this
  ADR is superseded, not edited.
