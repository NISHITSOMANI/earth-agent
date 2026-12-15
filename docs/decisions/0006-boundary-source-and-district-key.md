# 6. Boundary source, district key, and what we refuse to claim

- **Status:** Accepted, **amended by [ADR 0011](0011-district-currency-and-the-four-refusals.md) and [ADR 0012](0012-boundary-licence-and-what-may-be-published.md)**
- **Date:** 2026-12-14
- **Phase:** P0-10
- **Evidence:** [Phase 0 research findings §3](../research/phase0-findings.md)

> **Amendments, 2026-12-15 (P1-13).** The principles below stand. Four factual claims do not,
> and they are corrected rather than edited away, so the trail survives.
>
> 1. **Ladakh has eight districts, not seven.** Sankoo (LGD 802) was notified 2026-10-16,
>    after Phase 0 was written. The five earlier ones were notified **2026-04-27**;
>    2026-04-29 is the inauguration date.
> 2. **The change list below is not the whole list.** Phase 0 named Ladakh and Rajasthan
>    because those were the two it tripped over. Delhi was reorganised from 11 districts to
>    13 on 2025-12-25 and every Delhi polygon here is stale; ten further states lost
>    territory to new districts. [ADR 0011](0011-district-currency-and-the-four-refusals.md)
>    enumerates all of it against LGD's own current list.
> 3. **The National Geospatial Policy 2022 does not constrain this project.** Its gazette
>    text (S.O. 6095(E)) was read end to end and contains no boundary-depiction clause, no
>    licensing term and no obligation on any private publisher. Citing it here overstated
>    the position. See [ADR 0012](0012-boundary-licence-and-what-may-be-published.md).
> 4. **The Criminal Law Amendment Act / Jammu & Kashmir question is answerable from the
>    statutes**, and was marked unverified only because `indiacode.nic.in` was unreachable.
>    On their face, s.2(2) does not reach the UT. It changes nothing we build.
>
> Also from ADR 0012: "publishing" is three different acts in Indian law, and only one of
> them is regulated. Statistics keyed to district names are not a map of India.

## Context

A district statistic is *NASA raster × somebody's boundary polygons*. The NASA half is effectively CC0.
The polygon half is not, and it — not the NASA licence — determines what this project may charge for and
how its output may be licensed. This was the single most under-examined risk in the original plan.

Two independent constraints apply: the **licence** of the polygon file, and **Indian law on how India's
external boundaries may be depicted** (Criminal Law Amendment Act 1961 s.2(2); DST Guidelines Feb 2021
clause 8(xiii); National Geospatial Policy 2022).

## Decision

### Source

Use **`LGD_Districts` from `github.com/ramSeraph/indian_admin_boundaries`** (CC0 1.0, 785 rows,
LGD-coded, EPSG:4326). It draws India's full claimed extent, which the alternatives do not.

Rejected, each for a specific reason:

| Source | Reason |
|---|---|
| GADM | Licence forbids redistribution and commercial use |
| FAO GAUL | UN Kashmir line (the 2025 edition is CC BY 4.0, so the licence is fine — the depiction is not) |
| geoBoundaries CGAZ | US State Department clipping removes disputed areas |
| Default OpenStreetMap tiles | Render the de facto Line of Control |
| Natural Earth | Far too coarse for districts |

### Key

**Do not key on `(state_lgd, dist_lgd)`.** That pair is **not unique**: `dist_lgd = 0` appears twice
(Muzaffarabad and Mirpur, both `state_lgd = 1`), so a UNIQUE constraint fails at load.

Key on a **surrogate district id** we assign, with `(state_lgd, dist_lgd, name)` as a non-unique lookup
and Census `stcode11`/`dtcode11` kept only as a concordance. Never key on name: at least seven names are
duplicated across states, and names are not stable over time.

### Geometry versioning

Store a **geometry hash per district** alongside the key. Districts have villages and tehsils transferred
between them while keeping the same LGD code and name — the geometry moves, the key does not. Caching on
the key alone would silently serve stale statistics through exactly the kind of change this product
claims to catch.

Every answer reports the **boundary vintage** next to the dataset short name, version and DOI.

### Honesty requirements, enforced in code

1. **Leh carries a mandatory caveat.** Its polygon spans 72.51–80.35°E / 32.34–37.09°N and includes Aksai
   Chin, Gilgit-Baltistan and the Shaksgam Valley. A district mean would average terrain India does not
   administer, where IMERG and MERRA-2 are essentially unvalidated. Either caveat it or apply a separate
   administered-area mask — never report it silently.
2. **Report the contributing grid-cell count on every answer.** The median Indian district is roughly one
   MERRA-2 cell (0.625° × 0.5°), so district temperature is barely resolved. A single-cell answer must
   say so.
3. **Districts changed since the file's ~mid-2023 vintage must be refused, not approximated.** Ladakh
   shows 2 districts instead of 7 (five inaugurated 2026-04-29); Rajasthan shows 50 instead of 41 (nine
   abolished 2024-12-28); LGD today reports 790 against the file's 783. The upstream BharatMaps service
   is now token-gated, so there is no self-service path to current geometry. An override table of codes
   cannot manufacture a polygon — so for affected districts the honest answer is a refusal that explains
   the boundary change.

### Basemap

The basemap is a compliance decision, not a styling one. Use a compliant tile source
(`openstreetmap.in`, a self-rendered instance) or draw polygons with no borrowed basemap.

## Verified against the real file (2026-12-14)

The file was downloaded and parsed. Every defect this ADR was written around is confirmed:

| Claim | Result |
|---|---|
| 785 rows | **Confirmed** |
| `(state_lgd, dist_lgd)` is not unique | **Confirmed** — 784 distinct keys for 785 rows. The collision is `(1, 0)`: **Muzaffarabad** and **Mirpur**, both in Jammu & Kashmir, both with `dist_lgd = 0`. A UNIQUE constraint fails at load. |
| Ladakh is stale | **Confirmed** — only `Kargil` and `Leh Ladakh` are present. The five districts inaugurated 2026-04-29 are absent. |
| Rajasthan is stale | **Confirmed** — 50 districts present; LGD reports 41 after the 2024-12-28 abolitions. |
| District names are not unique | **Confirmed, with a correction.** Five names are shared across states, not "seven or more": Aurangabad, Pratapgarh, Bilaspur, Hamirpur, Balrampur. The conclusion is unchanged — never key on name. |

Schema, for the ingestion code: `dtname`, `stname`, `stcode11`, `dtcode11`, `dist_lgd`, `state_lgd`,
`year_stat`, `geometry` (WKB), `bbox` (struct). `year_stat` reads `2011_c` on the sampled rows, which is a
useful warning in itself: the attribute table is keyed to Census 2011 even where the geometry is newer.

## Consequences

- **The licence chain is not yet proven.** Clause 8(xiii) makes *Survey of India* data the standard, and
  this layer is BharatMaps geometry attributed to the Local Government Directory. The CC0 declaration is
  a third party's assertion over scraped government data. Until a Survey of India cross-check is run
  (P1 task), the project should not make commercial claims resting on this layer.
- Refusing recently-changed districts is a visible product limitation. It is the correct behaviour under
  product rule 3, and it is honest: we cannot compute a statistic for a polygon we do not have.
- **Unverified:** whether CLAA 1961 now extends to the UT of Jammu and Kashmir (`indiacode.nic.in` was
  unreachable), and whether Survey of India's free district download is obtainable and redistributable.
- Using the display asset (`.pmtiles`, simplified for rendering) for zonal statistics would give wrong
  areas and wrong masks. Rendering and analysis use different files, deliberately.
