# Phase 0 research findings

> **Date:** 2026-12-14
> **Method:** six parallel research agents, each independently fact-checked by a second agent working
> against primary sources (the CMR REST API, NASA policy documents, statute text, vendor terms pages,
> and live measurements on this machine). 12 agents, 681 tool calls, 0 errors.
> **Covers plan tasks:** P0-04, P0-06, P0-07, P0-09, P0-10, and the D-HOST / D-LLM-PROD decisions.
>
> **How to read this.** Every claim below survived adversarial checking. Where the checker corrected the
> original researcher, the corrected version is what appears here. Claims that could not be verified from
> a primary source are marked **[unverified]** and must not be built on without checking them first.

---

## Summary: five findings that change the plan

| # | Finding | Effect |
|---|---|---|
| 1 | **IMERG Final stopped on 2025-09-30.** A 440-day gap, no V08 in CMR. | The Final run cannot answer any recent question. Late becomes the backbone. |
| 2 | **"NASA Earth Data Agent" is legal exposure.** 51 U.S.C. § 20141; NASA's Advertising Guidelines prohibit the "NASA X" pattern on websites. | The product and the public repo must be renamed before launch. |
| 3 | **The boundary polygons, not the NASA data, decide what we may license.** GADM forbids commercial use; OSM's ODbL share-alike reaches derived databases. Indian law separately governs how the J&K and Arunachal boundaries may be drawn. | Boundary source is a legal decision, made before the first ingestion. |
| 4 | **`qwen2.5:3b-instruct` is under a research (non-commercial) licence.** `qwen3.5:2b-q4_K_M`, already installed, is Apache 2.0. | The model that benchmarked best cannot be shipped. |
| 5 | **Vercel's Hobby plan is non-commercial only** (ToS §4). | The free hosting plan and the PRD's paid tiers are incompatible. A strategic choice is now forced. |

---

## 1. NASA product metadata (P0-09)

### 1.1 The IMERG Final gap — the single most important finding

`GPM_3IMERGDF` (IMERG Final daily) has **no data after 2025-09-30**. CMR reports
`CollectionProgress: COMPLETE`, `EndsAtPresentFlag: false`, and the newest granule is
`3B-DAY.MS.MRG.3IMERG.20250930-S000000-E235959.V07B.nc4`. The same cutoff applies to
`GPM_3IMERGHH` (half-hourly) and `GPM_3IMERGM` (monthly).

This is deliberate. NASA stopped the V07 Final record at September 2025 because its parent products moved
to V08, and extending it "would introduce potential discontinuities in the Final record". V08 Final was
projected for fall 2026 and **has still not appeared in CMR** as of 2026-12-14. A wildcard query
(`short_name=GPM_3IMERG*`) returns 7 collections, every one at Version 07.

**Consequence.** The PRD and the feasibility report both treat Final as the citation-grade path with a
~3.5 month latency. That is no longer true: the gap is 440 days and growing.

### 1.2 Late is the only homogeneous long record

`GPM_3IMERGDL` (Late) has **10,573 granules, exactly one per day from 1998-01-01 to the present, with
zero gaps**. It is the only IMERG daily product that spans the whole record and is still flowing.

The fact-checker identified a logical flaw in the first recommendation, which was "use Final for dates up
to 2025-09-30 and Late after". Every multi-year query — every drought, monsoon or decadal question this
product exists to answer — crosses that boundary, so that rule forces exactly the silent run-mixing the
product promises never to do.

**Decision (ADR 0005): Late-only is the default backbone.** Final becomes an explicit opt-in for
pre-October-2025 research-grade work. Late is not perfectly homogeneous either — it switches V07B → V07C
at 2026-03-03 when GPROF V08 entered the hybrid run — so the answer card states both the run and the
granule-level version token.

### 1.3 Verified identifiers

| Product | Short name | CMR version | DOI | Status |
|---|---|---|---|---|
| IMERG Final daily | `GPM_3IMERGDF` | `07` | `10.5067/GPM/IMERGDF/DAY/07` | **COMPLETE, ends 2025-09-30** |
| IMERG Late daily | `GPM_3IMERGDL` | `07` | `10.5067/GPM/IMERGDL/DAY/07` | ACTIVE, current |
| IMERG Early daily | `GPM_3IMERGDE` | `07` | `10.5067/GPM/IMERGDE/DAY/07` | ACTIVE, current |
| IMERG Final monthly | `GPM_3IMERGM` | `07` | `10.5067/GPM/IMERG/3B-MONTH/07` | ends 2025-09 |
| MERRA-2 single-level hourly | `M2T1NXSLV` | `5.12.4` | `10.5067/VJAFPLI1CSIV` | ACTIVE, ~43 days behind |
| MERRA-2 **daily statistics** | `M2SDNXSLV` | `5.12.4` | `10.5067/9SC1VNTWGWV3` | ACTIVE |
| MERRA-2 fluxes | `M2T1NXFLX` | `5.12.4` | `10.5067/7MCPBJ41Y0K6` | ACTIVE |

### 1.4 Corrections to our existing documents

- **The feasibility report was right about MERRA-2 precipitation.** `PRECTOT` is *not* in `M2T1NXSLV`.
  The checker enumerated all 50 variables in that collection; there is no precipitation variable of any
  kind. Total precipitation lives in `M2T1NXFLX` as `PRECTOT` and `PRECTOTCORR`, both in kg m⁻² s⁻¹
  (× 86400 for mm/day). Use `PRECTOTCORR` — it is the gauge-corrected one.
- **`M2T1NXSLV` version 5.12.4 is correct**, and `T2M` (in kelvin) is in it.
- **`M2SDNXSLV` is a much better fit for daily temperature.** It carries `T2MMEAN`, `T2MMAX`, `T2MMIN`
  as daily aggregates at **1.59 MB per global granule against 395 MB for the hourly file — 249× smaller**.
  Twenty-five years of the *global* file is 14.2 GB, which fits the disk with no subsetting at all.
- **The daily IMERG variable is `precipitation`, units mm/day.** The V06 name `precipitationCal` no
  longer exists.
- **`_FillValue` is `-9999.900390625`**, the float32 representation of −9999.9. A float64 equality test
  (`arr == -9999.9`) will **silently fail to mask fill cells**. Use `np.isclose`, or read `_FillValue`
  from the file.
- **The daily value is not exactly the day's total.** It is `sum(valid half-hours) / count × 24` — the
  mean of *valid* half-hours scaled to 24 h. That is why `precipitation_cnt` exists, and why coverage
  must be reported.
- **Citations must read `CollectionCitations.Title`, not `EntryTitle`.** `EntryTitle` carries a trailing
  ` (GPM_3IMERGDF)` suffix. CMR also returns creators semicolon-delimited (`Tan, J.`) where NASA's own
  example is comma-delimited (`Jackson Tan`), so a naive join will not reproduce NASA's format.
- **Never hard-code `07`.** Read the version from CMR at query time. When V08 lands, DOIs change and the
  whole 1998-present record is reprocessed — every cached number and stored citation needs regenerating.

### 1.5 The UTC data-day problem — a correctness issue, not a footnote

IMERG daily granules cover **00:00:00–23:59:59 UTC** (visible in the filenames: `S000000-E235959`).
MERRA-2 daily statistics are also UTC-day. India is UTC+05:30, so a "rainfall on 12 December" answer
actually covers **05:30 IST on the 12th to 05:30 IST on the 13th**.

For a district-level product this changes every number. It is worse for `T2MMAX`/`T2MMIN`, where a
UTC-day maximum can straddle two local nights. This must be stated on the answer card, and the engine
must be explicit about which convention it uses.

### 1.6 Access and operational limits

- **There is no anonymous data access.** Every endpoint tested (GES DISC HTTPS, OPeNDAP, the
  `s3credentials` endpoint) redirects to `urs.earthdata.nasa.gov`. A purely client-side app cannot fetch
  this data.
- **Earthdata Cloud S3 is a *protected* us-west-2 bucket**, not open data. Without an AWS account in
  us-west-2, direct S3 is unavailable. HTTPS plus local caching is the path.
- **CMR limits:** `page_size` caps at 2000; deep paging needs `CMR-Search-After`. Send a descriptive
  `Client-Id` header and honour `429 Retry-After` with backoff.
- **`www.earthdata.nasa.gov` returns 403 to automated fetches** (CloudFront WAF). Do not build on
  scraping it. `cmr.earthdata.nasa.gov` is fully anonymous and reliable. Spoofing a browser user-agent
  to defeat the WAF is bad practice and brittle — do not bake it into the codebase.

---

## 2. Data licensing and NASA branding (P0-04)

### 2.1 The NASA data itself is unproblematic

IMERG and MERRA-2 are effectively CC0, with `AccessConstraints: "None"` confirmed live in CMR. Computing
district aggregates, storing them, redistributing them publicly, and charging for the service are all
permitted. Three obligations attach, and all three are cheap:

1. Acknowledge NASA as the source.
2. Cite dataset short name, version and DOI (APA style, per ESDS-RFC-055).
3. Never imply NASA endorsement.

### 2.2 The project name is a genuine legal problem

> **"NASA Earth Data Agent" as a public-facing product or service name is exposure under
> 51 U.S.C. § 20141** (which provides for civil injunction by the Attorney General), and is **directly
> prohibited by NASA's Advertising Guidelines**, which name the pattern *"NASA X (Brand Name) on
> products, promotional materials, websites, pitch presentations etc."* as prohibited.

This covers the public repository name, any domain, and the product name. An internal codename is lower
risk but leaks into URLs, package names and README text.

**What is permitted:** a neutral product name, described as *"built on NASA Earth observation data"*,
with no NASA insignia (meatball or worm) anywhere, including the favicon.

**[unverified]** No USPTO trademark search has been run on any candidate replacement name. Do that before
settling on one.

### 2.3 Earthdata Login

- **There is no public third-party OAuth registration path.** Application onboarding is restricted to
  ESDIS-approved, EOSDIS-deployed applications.
- **A dedicated machine account is explicitly fine.** NASA User Services confirmed in May 2025 that
  "there is no distinction between user accounts and service accounts".
- **Two undisclosed limits break the naive token plan:** an account may hold **at most two valid tokens**,
  and `find_or_create_token` requires HTTP Basic auth with the account password. So "mint tokens
  programmatically" really means *storing the EDL account password as a long-lived production secret*.
  A rotation job and a credential-expiry failure mode are both required.
- **Keep end users entirely off EDL-protected endpoints** by serving only stored derived statistics. This
  also avoids distorting NASA's access metrics. **[unverified]** NASA has published nothing either way on
  one machine account serving many anonymous end users; serving only derived statistics makes the question
  moot, but get it in writing before adding any raw-download or server-side re-run feature.

### 2.4 Disclaimer

No specific wording is mandated. The binding rule is the endorsement prohibition. Ship an `/about` page
and a footer carrying the NASA acknowledgment, dataset DOIs, an explicit "not endorsed by or affiliated
with NASA" line, and a liability disclaimer.

Do **not** copy NASA's LANCE boundaries disclaimer verbatim — it disclaims ESDIS's opinions about
designations in ESDIS data, which is not what this product needs. Draft our own.

---

## 3. Indian administrative boundaries (P0-10)

### 3.1 This is the bigger legal risk

District statistics are *NASA raster × somebody's boundary polygons*. The polygon licence, not the NASA
licence, determines what we may charge for and how we may license output.

| Source | Verdict | Reason |
|---|---|---|
| **GADM** | **Hard reject** | Licence forbids redistribution and commercial use |
| **FAO GAUL** | **Reject** | UN Kashmir line (note: the 2025 edition *is* CC BY 4.0, so reject on the boundary depiction, not the licence) |
| **geoBoundaries CGAZ** | **Reject** | US State Department clipping, disputed areas removed |
| **Default OSM tiles** | **Reject** | Render the de facto Line of Control; non-conformant under Indian law |
| **Natural Earth** | Reject | Far too coarse for districts |
| **ramSeraph `LGD_Districts`** | Best available | CC0 1.0, 785 districts, LGD-coded, draws India's full claimed extent |

### 3.2 Indian law on boundary depiction

Publishing a map of India that misrepresents the external boundaries engages the **Criminal Law Amendment
Act 1961, s.2(2)**, and the **DST Guidelines for Acquiring and Producing Geospatial Data (Feb 2021)**,
clause 8(xiii). The **National Geospatial Policy 2022** also applies. **[unverified]** Whether CLAA 1961
now extends to the UT of Jammu and Kashmir could not be confirmed — `indiacode.nic.in` was unreachable.

The basemap is therefore a compliance decision, not a styling one. A compliant tile source
(`openstreetmap.in`, a self-rendered instance, or a polygon-only map with no borrowed basemap) must be
chosen before the map feature ships.

### 3.3 Problems with the best available boundary file

The fact-checker parsed the recommended file and found three defects that must be designed around:

1. **The obvious primary key is not unique.** `dist_lgd` runs 0..783 with 784 distinct values over 785
   rows, and `dist_lgd = 0` appears **twice** (Muzaffarabad and Mirpur, both `state_lgd = 1`). A UNIQUE
   constraint on `(state_lgd, dist_lgd)` fails at load time.
2. **It is stale and cannot be refreshed.** The file holds 783 real districts; LGD today reports 790.
   Ladakh shows 2 instead of 7 (missing five districts inaugurated 2026-04-29) and Rajasthan shows 50
   instead of 41 (still carrying nine abolished 2024-12-28). At least 11 further changes between
   Dec 2023 and Dec 2026 were never enumerated. The upstream BharatMaps service is now token-gated
   (returns `{"error":{"code":499,"message":"Token Required"}}`), so there is **no self-service path to
   current LGD-coded district geometry**. An override table of codes cannot manufacture a polygon.
3. **The legal clearance is an over-read.** Clause 8(xiii) makes *Survey of India* published maps the
   standard. Drawing the right outer claim is necessary but not sufficient, and this layer is BharatMaps
   geometry attributed to the Local Government Directory, not SoI. The licence chain is unproven.

### 3.4 Two data-quality traps

- **Leh's polygon spans 72.51–80.35°E / 32.34–37.09°N** and is the largest feature in the file. It
  includes Aksai Chin, Gilgit-Baltistan and the Shaksgam Valley. A district mean "for Leh" would average
  terrain India does not administer, where IMERG and MERRA-2 are essentially unvalidated. Ladakh answers
  need an explicit caveat or a separate administered-area mask.
- **The median Indian district is roughly one MERRA-2 grid cell** (0.625° × 0.5°). District-level
  temperature from MERRA-2 is barely resolved. The answer card must report how many grid cells actually
  contributed — which is itself a good honesty feature.

### 3.5 Boundary change without code change

Districts have villages and tehsils transferred between them while keeping the same LGD code and name:
the geometry moves, the key does not. Caching on the code alone will silently serve stale statistics.
**Store a geometry hash per district** — a cheap fix for an otherwise invisible failure.

---

## 4. Data access and volume (P0-06)

### 4.1 Use Harmony + HOSS, not raw downloads

Server-side bbox and variable subsetting exists for both collections. CMR `service_features` for
`GPM_3IMERGDF` report `has_spatial_subsetting: true`, `has_temporal_subsetting: true`,
`has_variables: true`.

One async Harmony job per year per dataset, against `sds/HOSS-geographic` with
`subset=lat(6:38)&subset=lon(68:98)`, a variable subset, `skipPreview=true`, NetCDF-4 output. That is
~26 jobs per dataset instead of ~18,000 single requests, and turns **295 GB + 3.4 TB of global files into
roughly 6 GB on disk**.

### 4.2 The MERRA-2 half of that plan is unnecessary

Using `M2SDNXSLV` (daily statistics) instead of `M2T1NXSLV` (hourly) removes about half the Harmony jobs
and the whole "server must open a 395 MB file" latency problem. Twenty-five years of the **global** daily
file is 14.2 GB, which fits on disk with no subsetting infrastructure at all — and daily aggregates are
the correct variable shape for a daily district product anyway.

### 4.3 Package pinning

- **`earthaccess` 1.0.0 requires Python ≥ 3.12.** This confirms ADR 0002. Python 3.11.9 cannot install
  it. (The quick-start docs still say "Python 3.8 or higher"; that text is stale, PyPI metadata is
  authoritative.)
- Use `harmony-py==1.9.0` for fetching, `earthaccess==1.0.0` only for Earthdata Login and CMR metadata.
- **Pin `rioxarray==0.23.0`** — 0.24+ dropped Python 3.12.
- Aggregate districts locally with `exactextract`. Harmony's GeoJSON shapefile subsetting is one shape
  per job, so it cannot do 800 polygons.

### 4.4 Measured, 2026-12-14 — the disk budget is comfortable

The estimates above were arithmetic, because no agent could authenticate. Here are the real numbers,
from one authenticated download of each product (`tools/verify_earthdata.py`, granule date 2024-07-15):

| | IMERG Late (`GPM_3IMERGDL`) | MERRA-2 daily (`M2SDNXSLV`) |
|---|---|---|
| Global granule on disk | **32.30 MB** | **1.73 MB** |
| Grid | 1800 × 3600 @ 0.1° | 361 × 576 @ 0.5° × 0.625° |
| Variable, units | `precipitation`, **mm/day** | `T2MMEAN`, **K** |
| India box cells | 96,000 (1.48% of global) | 3,120 (1.50% of global) |
| India subset, uncompressed | **0.384 MB/day** | **0.012 MB/day** |
| **25 years, India** | **≈ 3.5 GB** | **≈ 0.1 GB** |
| Valid cells in box | 100% | 100% |

**The budget is not tight after all.** About **3.6 GB** covers 25 years of both variables over India,
against ~34 GB free. The earlier worry that disk would force a shortened history was unfounded.

Three corrections to the estimates:

- **The IMERG granule is 32.30 MB, not the ~12 MB CMR advertises** as `AverageFileSize` — a 2.7×
  underestimate. Size estimates taken from CMR metadata should not be trusted for planning.
- **`M2SDNXSLV` at 1.73 MB is confirmed** (estimated 1.59 MB). The 249× saving against the hourly
  collection holds, and it is small enough to ingest **globally** with no subsetting infrastructure at
  all — which removes Harmony from the MERRA-2 path entirely.
- **Units are as documented**: IMERG `mm/day`, MERRA-2 `K`. Temperature needs converting to °C for
  display; rainfall does not need converting at all.

One nuance on the fill value. The research correctly found `_FillValue = -9999.900390625`, and warned
that `arr == -9999.9` silently fails to mask it. Opening with xarray reports `fill value: None` because
xarray's default `mask_and_scale=True` has already converted fills to `NaN` and consumed the attribute.
Both things are true: **the warning still applies to anything reading the file through raw h5py**, and
code going through xarray should mask on `NaN`, not on the sentinel.

**[unverified]** No DAAC publishes an HTTPS rate limit or concurrency cap. Build the downloader resumable
and self-throttled to ~6 connections from day one. Note that NASA's own guidance warns specifically
against parallelising across temporal ranges *within one dataset* — which is exactly what a backfill does.

---

## 5. Local language model (P0-07)

### 5.1 The licence finding

`qwen2.5:3b-instruct` — the model already installed, which scored best — returns
**"Qwen RESEARCH LICENSE AGREEMENT"** from `/api/show`. Qwen2.5-3B is one of the sizes Alibaba withheld
from Apache 2.0, and a research licence restricts commercial use.

`qwen3.5:2b-q4_K_M`, also already on the machine, returns **Apache License 2.0**.

**Decision (ADR 0007): build on `qwen3.5:2b-q4_K_M`.** It is the licence-clean option, and the accuracy
argument for the other model did not survive checking (below).

### 5.2 The benchmark that justified the other model was invalid

- It graded **six fields, not seven** — `baseline` was omitted from the grading list. "12/12 on all 7
  fields" was actually 12 × 6. The `baseline` field is precisely what the 10-year-average feature depends
  on, and the recommended model **fails it** (returns `2021-2022` where its own prompt requires
  `2012-2021`).
- The test set was n=12, self-authored, graded by exact string match, with few-shot examples drawn from
  the same distribution as the test items — training on the test set. 12/12 at n=12 has a 95% lower bound
  near 74%, so it cannot distinguish a 100% model from an 80% one.

### 5.3 Latency numbers were artifacts, not a floor

Re-run under slightly better memory conditions, every figure moved by 3.6–4×: benchmark mean **8.0 s, not
28.9 s**; cold start **3.99 s, not 33.86 s**; prompt processing 386 tok/s, not 95.

**There is no grammar tax.** Constrained decoding measured *faster* than unconstrained (7.78 vs
6.68 tok/s) — the sign of the claimed 45% penalty even flips.

**[unverified]** All measurements were taken on battery under memory pressure. Re-benchmark on AC power
with a grading harness that scores all seven fields and a held-out question set.

### 5.4 What is safe to build on

- **Use Ollama's native `format` parameter with a JSON Schema, and add no grammar library.** Ollama's
  runner *is* llama.cpp, so `format` is GBNF. Enforcement was verified adversarially with an enum test,
  not merely by prompt compliance.
- **Always set `"think": false`.** Thinking mode turned one query into 468.7 s with empty output.
- **Set `keep_alive: -1` plus a startup warm-up.** The default is 5 minutes.
- **Cap `num_predict`** and set a timeout. This is the real guard against a runaway generation blowing the
  latency budget.
- **Schema enforcement guarantees shape and nothing about meaning.** A post-hoc validator is mandatory,
  not polish: `start_date <= end_date`, baseline parses and ends the year before the query year, region
  resolves against a real gazetteer.
- **Prompt caching makes a long system prompt nearly free** after the first call, so "keep the prompt
  short" is the wrong instinct. A richer prompt is the main accuracy lever.
- **7B dense models are ruled out by RAM**, needing ~5.0–5.4 GB resident against ~2.6 GB free.

### 5.5 Rules-first remains correct, for a different reason

The deterministic parser should still run first — but the justification is reliability and the ability to
operate with no model at all, not the 4× speed claim, which did not survive. Note the rule parser as
prototyped emits no `baseline` field at all, so an "accept when every field is filled" gate could never
accept an anomaly query. That needs designing properly.

---

## 6. Free-tier hosting (D-HOST)

### 6.1 The stack that works

React static site on **Vercel Hobby**; FastAPI on the same Vercel project using the Python runtime
(2 GB RAM, 1 vCPU, **300 s max duration, no sleep**); per-district statistics as Parquet read with DuckDB,
committed into the function bundle (500 MB limit); nightly ingestion as a **GitHub Actions cron in a
public repo**, where standard runners are free and unmetered.

### 6.2 The commercial-use blocker

> **Vercel Hobby ToS §4:** *"You shall only use the Services under a Hobby plan for your personal or
> non-commercial use."*

The PRD's business model — Pro at $15–25/month, Team/API, enterprise contracts — is **incompatible with
Vercel Hobby**. Either the project stays non-commercial, or it moves to Pro at $20/user/month. This needs
deciding now, not at launch.

### 6.3 Other hard constraints

- **Vercel Hobby cannot connect to a repo owned by a GitHub organisation.** The repo must live under a
  personal account. (Ours will.)
- **Scheduled Actions in a public repo are auto-disabled after 60 days of no repository activity**, and
  queued cron runs may be dropped under load. The ingestion job must commit its output back to the repo
  (which resets the clock), schedule off the hour (e.g. `37 4 * * *`), and be idempotent with a multi-day
  backfill window. A plain "fetch yesterday" job will silently develop gaps.
- **Vercel pauses a Hobby team that exceeds its allowance, and a paused team does not resume on its own.**
  The binding limit is 4 CPU-hours/month of Active CPU, so the backend must stay I/O-bound — read
  pre-computed Parquet, never process raw satellite files at request time.
- **Render free spins down after 15 minutes and takes about a minute to wake** — that alone consumes the
  entire 60-second budget. Fallback only.
- **Hugging Face Spaces free Docker/Gradio hosting no longer exists** for personal accounts (PRO, $9/mo).
- **Deta is dead** (`deta.space` returns HTTP 530).
- **Cloudflare R2** gives 10 GB free with zero egress, but the `r2.dev` public URL is rate-limited and
  documented as development-only; a custom domain is required before public launch.
- **Neon** free Postgres: 1 GB, 100 CU-hours/month, 5-minute auto-suspend that cannot be disabled.
  **Supabase** free projects are paused after one week of inactivity. **Render** free Postgres is deleted
  30 days after creation.

### 6.4 Ollama cannot run on any free tier

Render Free gives 512 MB with no persistent disk; Railway Free 0.5 GB and sleeps; Fly's 1 GB machine
costs $6.70/month against a $5 allowance; HF Spaces now needs PRO. **Ollama Cloud explicitly does not
support structured outputs.**

So the production path is either the deterministic parser alone, or a hosted LLM API that supports JSON
Schema. The local model stays a development and demo tool. This resolves D-LLM-PROD toward option (a).

### 6.5 Cheapest paid fallback

Railway Hobby at $5/month or Fly.io `shared-cpu-1x` 512 MB at $3.69/month, both always-on, with R2 and
GitHub Actions still free.

**[unverified]** Vercel Python cold-start time is not documented anywhere. Measure it in P4: deploy a
trivial endpoint, leave it idle 30+ minutes, time the first request. If it exceeds ~5 s, reconsider.

---

## 7. Alternatives nobody costed

The fact-checkers flagged that the whole architecture — server-side EDL credentials, token rotation,
aggressive caching — is driven by the Earthdata Login requirement, and **no credential-free alternative
was evaluated**:

- **CHIRPS** — anonymous HTTPS, 0.05° resolution, 1981–present, designed for exactly this kind of
  district rainfall work.
- **IMD gridded rainfall** — the Indian national product, and arguably the one Indian users would trust
  most.
- **ERA5 via CDS** — reanalysis, different credential model.

At minimum one of these should be benchmarked against IMERG before committing months to credential
plumbing. **This is now a P1 task.**

---

## 8. What still needs verifying

| # | Open question | Blocks |
|---|---|---|
| ~~1~~ | ~~Real India-subset file sizes~~ | **Resolved 2026-12-14** — see §4.4. ≈3.6 GB for 25 years of both variables. |
| 2 | Re-benchmark both models on AC power, grading all seven fields, held-out set | P0-07 exit, model choice |
| 3 | USPTO trademark search on candidate product names | Rename |
| 4 | Licence chain for the boundary layer; whether Survey of India's free download is obtainable and redistributable | P1-04, legal |
| 5 | Geometry for Ladakh's five new districts and the ~11 other post-2023 changes | P1-04 |
| 6 | Whether CLAA 1961 now extends to the UT of J&K | Legal |
| 7 | Vercel Python cold-start time | P4-12, the 60 s budget |
| 8 | IMERG V08 Final release date and whether V07 collections will be retired | Long-term citation stability |
| 9 | Written confirmation from Earthdata Support on one machine account serving many end users | Only if we ever proxy granules |
| 10 | The GES DISC data-guidelines page (JavaScript-rendered, unreadable to automated fetch) | Citation and terms copy |
