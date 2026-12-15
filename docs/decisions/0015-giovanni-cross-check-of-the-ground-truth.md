# 15. Cross-checking the ground truth against Giovanni: what closed, and what did not

- **Status:** Accepted — with the independent gate still open
- **Date:** 2026-12-15
- **Phase:** P1-11
- **Evidence:** `tools/giovanni_crosscheck.py`; `benchmark/gold_v0.yaml` G01 `independent_crosscheck_attempt`

## Context

Phase 0's ground truth — Surat, 2023 monsoon, **1333.26 mm** — came from our own
reference implementation. Using it to grade an engine built on the same method
proves only that the two agree. It has been marked PROVISIONAL since Phase 0, with
the Giovanni cross-check named as the thing that would settle it.

Research for this task (adversarially verified) established two constraints that
shape what "cross-check" can mean:

1. **Giovanni cannot average over a district polygon.** Its shape menu holds
   countries, US states and watersheds — no Indian districts, and no shapefile
   upload. It can only answer for a bounding box.
2. **Giovanni includes a cell only when its centre lies strictly inside the box,
   and the upper edge is exclusive in practice.** A box snapped to cell edges
   (72.65–73.65 E) silently drops a whole column — 80 cells, not 88. The research
   pass recommended exactly that box; the verification pass caught it by driving
   Giovanni live and reading back the analysable region. Using Surat's exact
   polygon bounds, which put no edge on a cell centre, yields the intended 88.

So a Giovanni number and our district number are **different quantities**, and
comparing them directly under a tolerance would be comparing a district to its
bounding box and calling the difference an error.

## What was computed

Four numbers over the same 88-cell box, so each comparison isolates one thing:

| | Quantity | Result |
|---|---|---|
| **A** | Our polygon mean, cos(lat)-weighted | **1333.26 mm** — matches the committed gold value exactly |
| **B** | Our bbox mean, cos(lat)-weighted | **1413.29 mm** |
| **C** | Our bbox mean, unweighted | **1412.90 mm** |
| **D** | Harmony's CloudGiovanniAveragingService, same bbox | **not obtained** |

- **B vs C = −0.03%.** This isolates the cos(latitude) term. Across Surat's 0.7°
  of latitude it is bounded at about 0.25%, and it came in far below that. Weighting
  is settled as a non-explanation for any future disagreement.
- **A vs B = +6.00%.** Surat's polygon covers 45% of its own bounding box, and the
  box extends over the Arabian Sea. This is the honest, measured cost of the
  polygon-versus-box difference. It is **a documented quantity, not an error**, and
  it is why D must be compared with B, never with A.
- **A reproduces the gold value to float precision**, by a second independent run
  of the method through a separately written script.

## Why D was not obtained

Harmony authenticated successfully and accepted the bbox and time range. Every
query form tried — `collections/precipitation`, `collections/all`, and
`collections/parameter_vars` with `variable=precipitation` — was rejected by the
averaging service with *"Bad or missing variable input for
giovanni-averaging-service service"* or a request that it requires
`variableSubset`. Harmony's own error messages contradict each other across those
forms, and no documented example for this service on this collection was found.

That is recorded as **open, not failed**. Nothing measured disagrees with
anything; the independent number simply has not been retrieved.

## Decision

1. **G01 stays PROVISIONAL.** The gate that would make it VERIFIED is D vs B within
   0.5% on the season total and 0.5 mm on every day, and D does not exist yet.
   Flipping the status on the strength of A/B/C would be exactly the circularity
   the PROVISIONAL marker exists to prevent: A, B and C are all our code.
2. **The attempt and its numbers are recorded in the benchmark itself**, under
   `independent_crosscheck_attempt`, so the next person does not rediscover the
   80-versus-88 trap or the polygon-versus-box gap.
3. **The engine-versus-gold tolerance stays at 2%**, comfortably above the ~0.25%
   worst-case weighting effect.

## Consequences

- What is now established, beyond Phase 0: the method is reproducible by an
  independently written script; cos-weighting cannot explain a disagreement; and
  the polygon/bbox gap for Surat is measured at +6.00%, so any future Giovanni
  number can be interpreted correctly the moment it arrives.
- What is not: an independent implementation agreeing with ours. Two routes remain
  for it — the correct Harmony query form for `giovanni-averaging-service`, or the
  classic Giovanni `service_manager.pl` ArAvTs path with an Earthdata session
  cookie, which the research confirmed works but which needs a browser-style login.
- The IMD comparison in [ADR 0014](0014-credential-free-alternative-evaluated-and-rejected.md)
  is a *different* independent check — another data source, not another
  implementation — and does not close this gate either.
