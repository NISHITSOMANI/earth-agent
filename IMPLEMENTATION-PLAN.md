# NASA Earth Data Agent — Implementation Plan

> **Version:** 1.0 · **Created:** 2026-12-14 · **Owner:** solo developer, full-time
> **Goal:** a public, citation-grade Earth-data Q&A product in ~26 weeks, tracked end to end in GitHub Issues/Projects.
> **Source documents:** `nasa-earth-data-agent-prd.md`, the competitive-landscape note, and `nasa-earth-data-agent-feasibility-report.md`.

---

## 1. How to use this plan

- Every task has an ID (`P1-03`), an area, an estimate in working days, dependencies and an **acceptance criterion**. A task is done only when its acceptance criterion is met.
- `tools/create_github_issues.py` reads the task lines in this file and creates the GitHub labels, milestones and issues (dry run by default).
- Each phase ends with an **exit gate**. Do not start the next phase's critical work until the gate passes or you consciously record a waiver in the decision log (§9).
- Update the progress dashboard (§11) every Friday.

---

## 2. Decisions and constraints

### 2.1 Locked by you

| # | Decision |
|---|---|
| L1 | Backend: **Python + FastAPI** |
| L2 | Frontend: **React** |
| L3 | LLM: **local model**, easy to deploy, runnable on your own machine |
| L4 | Hardware: **laptop/PC, CPU only, 16 GB+ RAM** |
| L5 | Hosting: **free tiers only** (Vercel, Render or similar) |
| L6 | Team: **solo, full-time** |
| L7 | Target: **public launch in ~6 months**, tracked in **GitHub Issues/Projects** |

### 2.2 Proposed by me — you confirm or change in Phase 0

| # | Proposal | Why |
|---|---|---|
| A1 | **Postgres** for users, quotas, answers and audit log (free tier such as Neon or Supabase, or local) | Standard, free tiers exist, easy to migrate |
| A2 | **Parquet files + DuckDB** for the derived district time-series store | Small, fast, no server, easy to version and publish |
| A3 | Local runtime **Ollama or llama.cpp** with a **7B-class 4-bit model or smaller**, chosen by a bake-off (P0-07) | I won't pick a model before measuring on your CPU |
| A4 | **No arbitrary code execution in v1.** The LLM produces a structured plan; vetted analysis functions compute; the notebook is generated from templates | See §3 |
| A5 | **Pre-computed district-level data**, built on your machine, shipped as small files | See §3 |

---

## 3. What your constraints change (read this first)

**1. A small CPU model can't be trusted to write correct xarray code.** The PRD had the LLM write Python and run it in a sandbox. On a 7B-class model on CPU, that will be slow and error-prone. So v1 uses a **tool-based design**:
- The LLM only turns the question into a structured query (JSON), constrained to a schema.
- A library of vetted, tested analysis functions does the computing.
- The re-runnable notebook is generated from templates, and a test confirms it reproduces the number.
- **Benefits:** the "LLM never states a number it didn't compute" rule becomes easier to guarantee, and there is no sandbox to escape from or host.
- **Cost:** v1 can only answer the question types in the tool library. That fits the "narrow and reliable" principle of the PRD.

**2. Free hosting can't process NASA data on demand.** Free tiers have small memory, sleep when idle and have short request limits (confirm current limits when you deploy). So the heavy work happens **offline on your machine**:
- You ingest IMERG and MERRA-2, compute per-district daily values and climatologies, and save small files.
- A rough estimate for India: ~25 years × ~780 districts × 1 value/day is tens of MB per variable. That fits free storage **[verify in P0-06]**.
- The live service only reads those files, which is cheap and fast.

**3. A local LLM can't run on free hosts.** For a public launch, the planner has to run somewhere. Options (decide at gate G3, §9):
- (a) Rule-based planner for the most common question patterns, with the LLM as a fallback only.
- (b) Your own machine behind a free tunnel (public demo only while it's on).
- (c) A free-tier hosted model API, if terms allow.
- The plan builds (a) in P3-03 so that the product still works if (b) or (c) is unavailable.

**4. Latency.** A 7B model on CPU produces only a few tokens per second **[measure in P0-07]**. The 60-second target is met by keeping the LLM output short (a ~100-token JSON), using the rule-based fast path first, and pre-computing everything else.

---

## 4. Definition of "the best usable product" at the end (v1.0)

At launch the product must satisfy **all** of these:

| # | Criterion | Measured by |
|---|---|---|
| U1 | A non-technical user can ask a plain-English question about **rainfall (IMERG Early/Late/Final)** and **2 m temperature (MERRA-2)** for **Indian districts and states**, and get an answer in **< 60 s** | P3-08, P5-06 |
| U2 | Every answer shows dataset short name, version, DOI, run type (provisional/final), date range, data cut-off date, method, a chart, a map, a BibTeX/APA citation and a **notebook that reproduces the number** | P2-08, P2-09, P4-09 |
| U3 | Every number in the answer text comes from computed results (enforced by code, not by prompting) | P3-06 |
| U4 | Out-of-scope or unsupportable questions are **refused with a reason and a suggested alternative** | P3-04, P4-10 |
| U5 | A free account gets **20 answers/month**, enforced | P4-03 |
| U6 | Public **benchmark** (≥100 questions, ≥30% unanswerable) with published results | P5-01, P7-01 |
| U7 | Recent data stays current through **automated ingestion**, with freshness monitoring and re-verification when Final data arrives | P1-09, P1-10 |
| U8 | Benchmark gates met (§6, Phase 5 exit) | P5 exit gate |
| U9 | Terms, disclaimer and privacy policy are published | P6-01 |
| U10 | Monitoring, error tracking and a status page are in place | P5-05, P7-02 |

**Not in v1.0 (backlog):** HLS/MODIS vegetation, point-level insurance triggers, batch API, Hindi/regional languages, paid tiers, MCP endpoint, two-source IMERG vs MERRA-2 rainfall comparison, arbitrary code execution.

---

## 5. Roadmap overview

| Phase | Name | Weeks | Planned days | Milestone | Exit gate |
|---|---|---|---|---|---|
| P0 | Foundations & feasibility spikes | 1–2.5 | 13 | M0 | G0: ground truth, data volume and LLM bake-off done |
| P1 | Data layer | 3–7 | 26 | M1 | G1: derived store matches Giovanni spot checks |
| P2 | Analysis engine | 8–12 | 19.5 | M2 | G2: golden tests pass; notebook reproduces numbers |
| P3 | Agent layer | 12–16 | 18 | M3 | G3: end-to-end CLI passes the 20 gold questions |
| P4 | API & web app | 16–21 | 28 | M4 | G4: usable app, quotas and refusals work |
| P5 | Benchmark & hardening | 21–23 | 11.5 | M5 | G5: benchmark and security gates |
| P6 | Private beta | 23–25 | 9.5 | M6 | G6: beta feedback resolved |
| P7 | Public launch | 26 | 4 | M7 | G7: v1.0 launched |
| | **Total** | **26** | **129.5** | | |

**Capacity:** 26 weeks × 5 days = 130 days. Planned work is 129.5 days, so **there is effectively no buffer**. §8 lists what to cut, in order, if you fall behind. If the weekly dashboard shows more than 10% slippage by the end of P2, either cut scope or move the launch date. Don't compress testing.

---

## 6. Phases in detail

Task line format (used by the issue script):
`- [ ] **ID** | area | title | days | deps | acceptance`

### Phase 0 — Foundations & feasibility spikes (weeks 1–2.5)

**Purpose:** turn the PRD's assumptions into measured facts before building on them.

- [ ] **P0-01** | infra | Create repo, folder layout, linting, tests and CI | 1d | — | CI runs lint and a sample test on every push
- [ ] **P0-02** | infra | Create the GitHub Project, labels, milestones; import this plan's tasks | 0.5d | P0-01 | Board exists with columns Backlog/Ready/In progress/In review/Done, all P0–P7 issues imported
- [ ] **P0-03** | data | Create Earthdata Login and download one IMERG file with earthaccess | 0.5d | — | A granule opens in xarray and a map plots
- [ ] **P0-04** | legal | Check Earthdata and data-use terms for a public service that serves derived statistics | 1d | — | Written conclusion in `docs/decisions/` stating what you may redistribute
- [ ] **P0-05** | data | Hand-compute ground truth: one district's monsoon rainfall total and anomaly in a notebook | 2d | P0-03 | Notebook committed; result cross-checked against Giovanni or another independent tool
- [ ] **P0-06** | data | Data-volume spike: measure download size and time for a 1-year IMERG India subset; pick the access method (earthaccess streaming, OPeNDAP or Harmony) | 2d | P0-03 | Report with GB/year, hours/year and the chosen method; full-history ingestion time estimated
- [ ] **P0-07** | agent | Local LLM bake-off on your CPU: 3 candidate models, 30 sample questions, JSON-schema output | 2d | — | Table of accuracy, tokens/sec and total latency per model; model and runtime chosen
- [ ] **P0-08** | benchmark | Write 20 gold questions with answers, including at least 6 that must be refused | 1.5d | P0-05 | File `benchmark/gold_v0.yaml` committed
- [ ] **P0-09** | data | Confirm in CMR the short names, versions, DOIs and latencies for IMERG E/L/F and MERRA-2 (T2M; precipitation collection) | 1d | P0-03 | Verified product table replaces the unverified numbers in the feasibility report
- [ ] **P0-10** | data | Choose the Indian district/state boundary source and check its license and how renamed districts are handled | 1d | — | Source and license recorded; known problems listed
- [ ] **P0-11** | infra | Record architecture decisions (ADRs) for A1–A5 and confirm or change them | 0.5d | P0-06, P0-07 | ADRs merged; §2.2 updated

**Exit gate G0:** P0-05, P0-06 and P0-07 complete; data volume fits your storage and free-tier limits; one local model meets a minimum accuracy on the sample questions (target ≥ 80% valid structured plans).
**If G0 fails:** switch to the rule-based planner as the primary path (P3-03 moves up), or revisit hosting.

### Phase 1 — Data layer (weeks 3–7)

**Purpose:** build the pre-computed, versioned district store that the whole product depends on.

- [ ] **P1-01** | data | Product registry: schema and YAML for each product (variables, units, version, DOI, resolution, latency, quality tier, limitations) | 2d | P0-09 | Registry validates against its schema; resolver can read latency and limitations
- [ ] **P1-02** | data | Ingest IMERG Final (V07, daily) for the India region over the full available history | 3d | P0-06, P1-01 | Raw subset on disk; row counts and date coverage reported
- [ ] **P1-03** | data | Ingest IMERG Late and Early as a rolling recent window | 2d | P1-02 | Recent days available with run type recorded
- [ ] **P1-04** | data | Load district and state boundaries; fix CRS, name aliases and district renames | 3d | P0-10 | Name lookup tests pass for 30 sample names including aliases
- [ ] **P1-05** | data | Zonal-statistics pipeline (area-weighted) per district per day for precipitation | 3d | P1-02, P1-04 | Output matches an independent calculation for 5 districts within tolerance
- [ ] **P1-06** | data | Derived store (Parquet/DuckDB) with provenance columns: source product, version, run type, granule range, ingest time | 2d | P1-05 | Every row traceable to its source; store size reported
- [ ] **P1-07** | data | Climatology: fixed baseline period (confirm in P0), daily and monthly, per district | 2d | P1-06 | Climatology reproduces the hand-computed value from P0-05
- [ ] **P1-08** | data | MERRA-2 2 m temperature ingestion and district statistics | 3d | P1-01, P1-04 | Daily mean/max/min per district; checked against a spot value
- [ ] **P1-09** | data | Scheduled incremental update job with freshness metadata and alerts | 2d | P1-03, P1-06 | Job appends new days, updates "latest available date", and alerts when data lags its expected latency
- [ ] **P1-10** | data | Re-version and run-upgrade detection: flag changed CMR versions; re-run stored provisional answers when Final arrives | 2d | P1-09 | Simulated upgrade flags a revised value and marks the old answer as revised
- [ ] **P1-11** | data | Validation suite vs Giovanni spot checks for rainfall and temperature | 2d | P1-05, P1-08 | 10 spot checks within a documented tolerance, report committed

**Exit gate G1:** store covers the agreed history; spot checks pass; incremental update works for at least 3 consecutive runs; store size fits free storage limits.

### Phase 2 — Analysis engine (weeks 8–12)

**Purpose:** deterministic, tested functions that produce every number, with provenance and a reproducible notebook.

- [ ] **P2-01** | engine | Query spec: JSON schema for variable, region, period, operation, run policy | 1.5d | P1-01 | Schema + validator + 20 valid/invalid examples tested
- [ ] **P2-02** | engine | Region resolver: district/state names, fuzzy matching, ambiguity handling | 2d | P1-04 | Ambiguous names return a clarification request, not a guess
- [ ] **P2-03** | engine | Analysis tools: total, mean, time series | 2d | P2-01, P1-06 | Unit tests against known values
- [ ] **P2-04** | engine | Anomaly vs climatology: absolute, percent and percentile | 2d | P2-03, P1-07 | Reproduces P0-05 ground truth exactly
- [ ] **P2-05** | engine | Threshold and consecutive-days operations (e.g. dry spells, days above 40 °C at grid-cell level) | 2d | P2-03, P1-08 | Edge cases tested (gaps, season boundaries)
- [ ] **P2-07** | engine | Verifier: units, physical bounds, fill values, coverage gaps, provisional-vs-final bias caveat, confidence level | 3d | P2-03 | Seeded bad inputs are each caught with the right message
- [ ] **P2-08** | engine | Provenance and citation builder: short name, version, DOI, run type, cut-off date, BibTeX/APA | 2d | P1-01, P1-06 | Output validated against CMR metadata for each product
- [ ] **P2-09** | engine | Notebook/script exporter from templates | 3d | P2-03, P2-08 | A test executes the exported notebook and matches the original number exactly
- [ ] **P2-10** | engine | Golden-test suite and regression runner | 2d | P2-04 | CI fails if any golden answer changes without an approved update

**Exit gate G2:** all golden tests pass; notebook reproduction passes in CI; verifier catches all seeded errors.

### Phase 3 — Agent layer (weeks 12–16)

**Purpose:** natural language in, safe structured query out, honest refusals, answers that only contain computed numbers.

- [ ] **P3-01** | agent | LLM adapter interface (local runtime by default; swappable) | 1.5d | P0-07 | Planner runs against the local model through the adapter; a fake adapter exists for tests
- [ ] **P3-02** | agent | Planner: prompt plus constrained JSON output into the query spec, with validation and repair loop | 3d | P3-01, P2-01 | ≥ 90% valid specs on the 30-question set from P0-07
- [ ] **P3-03** | agent | Rule-based fast path for the most common question patterns | 2d | P2-01, P2-02 | Common patterns resolve with no LLM call; coverage measured on the sample set
- [ ] **P3-04** | agent | Refusal engine v1: out-of-scope variable, sub-grid scale, unsupported region, future date, terrain flag, latency tier | 3d | P1-01 | Each rule has tests and returns a reason plus a suggested alternative
- [ ] **P3-05** | agent | Answer composer: prose from computed results (templates first, LLM paraphrase optional) | 3d | P2-08, P3-04 | Composer output includes chart data, map data and provenance block
- [ ] **P3-06** | agent | Number guard: any number in prose that is not in the computed results fails the answer | 1.5d | P3-05 | Tests inject invented numbers and all are rejected
- [ ] **P3-07** | agent | End-to-end CLI and evaluation harness over the gold questions | 2d | P3-02, P3-05, P0-08 | One command runs all gold questions and prints accuracy and refusal metrics
- [ ] **P3-08** | agent | Latency profiling and optimization on your CPU | 2d | P3-07 | Median < 60 s and p95 < 90 s on the gold set; hot spots documented

**Exit gate G3:** ≥ 90% numeric accuracy and ≥ 90% correct refusals on the 20 gold questions; number guard has zero known bypasses; decision made on where the planner runs in production (§9, D-LLM-PROD).

### Phase 4 — API and web app (weeks 16–21)

**Purpose:** wrap the engine in a usable product within free-tier limits.

- [ ] **P4-01** | api | FastAPI service skeleton: async job model, health check, config, error format | 2d | P3-07 | Service starts; a job can be submitted and polled
- [ ] **P4-02** | api | Authentication and user accounts | 3d | P4-01 | Sign-up/login works; provider choice recorded as a decision
- [ ] **P4-03** | api | Quotas (20 answers/month free), rate limits and a global spend/usage ceiling | 2d | P4-02 | 21st answer in a month is blocked with a clear message; tests included
- [ ] **P4-04** | api | Answer storage, history and audit log in Postgres | 2d | P4-01 | Every answer saved with inputs, outputs, versions and timings
- [ ] **P4-05** | web | React app scaffold, routing and basic design system | 2d | — | App deploys to the free host; CI builds it
- [ ] **P4-06** | web | Chat UI with progress status | 3d | P4-05, P4-01 | A question goes through and shows step-by-step status
- [ ] **P4-07** | web | Map view (district shading) | 3d | P4-06 | District result shown on a map with legend
- [ ] **P4-08** | web | Charts: time series and anomaly | 2d | P4-06 | Charts render from the API payload; accessible colors and labels
- [ ] **P4-09** | web | Provenance panel: dataset, version, DOI, run type, cut-off, citation copy, notebook download | 2d | P4-06, P2-09 | All U2 fields visible; copy-citation works
- [ ] **P4-10** | web | Refusal UX: reason plus suggested alternative questions | 1.5d | P4-06, P3-04 | Each refusal rule shows an understandable message
- [ ] **P4-11** | web | Shareable answer link with citation footer | 2.5d | P4-04, P4-09 | Link opens a read-only answer page with full provenance
- [ ] **P4-12** | infra | Free-host cold-start handling: wake-up status, queueing, retry and a status page | 2d | P4-01 | Idle-start request succeeds with a clear "waking up" state
- [ ] **P4-13** | infra | Deploy the staging environment on the free tiers | 1d | P4-01, P4-05 | Staging URL works end to end with the real derived store

**Exit gate G4:** an outside tester can sign up, ask 5 in-scope questions and 2 out-of-scope questions without help; quotas work; staging stays within free-tier limits for a week.

### Phase 5 — Benchmark and hardening (weeks 21–23)

**Purpose:** prove accuracy publicly and make the service safe to expose.

- [ ] **P5-01** | benchmark | NASA-EarthQA v0.1: ≥ 100 questions, ≥ 30% unanswerable, gold answers computed independently | 4d | P0-08, P3-07 | Dataset, gold answers and method committed; independent expert review requested
- [ ] **P5-02** | benchmark | Metrics: numeric accuracy, dataset-selection correctness, citation correctness, refusal precision/recall | 1.5d | P5-01 | One command outputs all metrics
- [ ] **P5-03** | benchmark | Baselines: run the same questions through general chatbots without tools and record results | 1.5d | P5-01 | Comparison table with dates and versions of tools used
- [ ] **P5-04** | security | Security review: input validation, prompt injection, rate limits, secrets, dependency audit | 2d | P4-13 | Checklist completed; findings fixed or accepted in writing
- [ ] **P5-05** | infra | Observability: logs, error tracking, accuracy dashboard, freshness alerts | 1.5d | P4-13, P1-09 | An induced failure produces an alert
- [ ] **P5-06** | infra | Load and soak test within free-tier constraints | 1d | P4-13 | Documented capacity; behavior at the limit is graceful

**Exit gate G5:** numeric accuracy ≥ 90% on answerable questions; refusal precision and recall ≥ 90% **[thresholds to confirm at G0]**; zero unresolved high-severity security findings; baseline comparison recorded honestly, including where the product fails.

### Phase 6 — Private beta (weeks 23–25)

**Purpose:** real users, real questions, fix what matters.

- [ ] **P6-01** | legal | Terms of service, "not a certified determination" disclaimer, privacy policy (India DPDP Act) | 1.5d | P5-04 | Published pages linked from the app; legal review requested
- [ ] **P6-02** | growth | Recruit 20–50 beta users (journalists, NGOs) and open 3 insurer/agri-lender conversations | 2d | P4-13 | Beta list with consent; conversations logged
- [ ] **P6-03** | product | Feedback loop: in-app feedback, weekly triage, wrong-answer report flow | 2d | P4-13 | Every report becomes an issue and gets a severity
- [ ] **P6-04** | agent | Fix top issues; run benchmark regression on every release | 2.5d | P6-03, P5-02 | No accuracy drop between releases
- [ ] **P6-05** | product | User guide and example gallery restricted to in-scope questions | 1.5d | P4-13 | Guide published; each example verified against the product

**Exit gate G6:** no open high-severity wrong-answer issue; benchmark unchanged or better; ≥ 60% of beta users completed at least 3 queries.

### Phase 7 — Public launch (week 26)

- [ ] **P7-01** | benchmark | Publish the benchmark, method and results | 1d | P5-03, G6 | Public page and repository tag
- [ ] **P7-02** | infra | Launch: landing page, status page, production deploy | 1.5d | G6 | Production URL live; status page reachable
- [ ] **P7-03** | infra | Post-launch watch week and hotfix process | 1d | P7-02 | Incident process documented; on-call routine set
- [ ] **P7-04** | product | Plan v1.5: HLS/MODIS, MCP endpoint, batch API, paid tiers | 0.5d | P7-02 | v1.5 backlog created from the §4 "not in v1.0" list

**Exit gate G7:** v1.0 live, U1–U10 verified, post-launch review written.

---

## 7. Quality rules for every task

A task is done only when:
1. Code is merged with tests and CI is green.
2. Its acceptance criterion is demonstrated, with evidence linked in the issue (output, screenshot or test).
3. Docs or ADRs are updated if behaviour or decisions changed.
4. Anything that changes a number is covered by a golden test.

---

## 8. Buffer and cut list

Planned 129.5 days of 130 available. If you fall behind, **cut in this order** (first = cut first):

1. P4-11 shareable link (keep a plain PNG export instead)
2. P5-03 baselines (keep two baselines only)
3. P3-03 rule-based fast path, **only if** the local model passes latency in P3-08
4. P4-07 map view (show a table and a chart only)
5. P2-05 threshold operations (rainfall totals and anomalies only)
6. P1-10 automatic re-verification (keep manual re-run script)

**Never cut:** P2-07 verifier, P3-04 refusals, P3-06 number guard, P2-09 notebook export, P5-01/02 benchmark, P6-01 terms and disclaimer.

---

## 9. Decision gates and open decisions

| ID | Decision | Needed by | Options |
|---|---|---|---|
| D-LLM-PROD | Where does the planner run in production? | G3 | (a) rule-based only plus LLM fallback, (b) your machine via free tunnel, (c) free-tier hosted model API |
| D-AUTH | Authentication provider | P4-02 | Free-tier managed auth or self-built; to choose against free limits |
| D-HOST | Backend host | P4-13 | Free tier that fits memory and job time; fall back to a cheap paid server if the free limits fail P5-06 |
| D-BASE | Climatology baseline period | P1-07 | Confirm after P0-09 (e.g. 2001–2020) |
| D-GEO | Boundary source | P0-10 | Depends on license |
| D-BUDGET | Is a small paid server acceptable at launch if free tiers can't meet U1? | G4 | Yes / No (if no, scope down) |

Record every decision in `docs/decisions/` with date and reason.

---

## 10. Tracking system (GitHub)

**Setup (done in P0-02):**
- **Milestones:** one per phase (`M0 … M7`) with the exit gate in the description.
- **Labels:** `phase:P0`…`phase:P7`; `area:data|engine|agent|api|web|infra|benchmark|legal|growth|product|security`; `type:task|bug|spike|decision`; `priority:P1|P2|P3`; `blocked`.
- **Project board columns:** Backlog → Ready → In progress → In review → Done. Limit work in progress to 2.
- **Custom fields:** Estimate (days), Actual (days), Phase, Gate.
- **Issue template:** goal, acceptance criterion, dependencies, evidence of completion.
- **Creating issues:** run `python tools/create_github_issues.py --repo OWNER/NAME` (dry run) then add `--apply`.

**Weekly rhythm (Friday, 30 minutes):**
1. Update Actual days on finished issues.
2. Update the dashboard (§11): planned vs actual days, tasks done, slippage %.
3. Review blockers and the cut list; record any scope change as a decision.
4. Write three lines: done, next week, risks.

**Health signals:**
- Slippage > 10% at any phase end → apply the cut list or move the date.
- Any exit gate failed → no new phase work until resolved or waived in writing.
- Accuracy dropped on the gold/benchmark set → stop feature work and fix first.

---

## 11. Progress dashboard (update weekly)

| Phase | Planned days | Actual days | Tasks done / total | Gate status | Notes |
|---|---|---|---|---|---|
| P0 | 13 | | 0 / 11 | ☐ G0 | |
| P1 | 26 | | 0 / 11 | ☐ G1 | |
| P2 | 19.5 | | 0 / 9 | ☐ G2 | |
| P3 | 18 | | 0 / 8 | ☐ G3 | |
| P4 | 28 | | 0 / 13 | ☐ G4 | |
| P5 | 11.5 | | 0 / 6 | ☐ G5 | |
| P6 | 9.5 | | 0 / 5 | ☐ G6 | |
| P7 | 4 | | 0 / 4 | ☐ G7 | |
| **Total** | **129.5** | | **0 / 67** | | |

---

## 12. Phase risk watchlist

| Phase | Top risk | Early warning | Response |
|---|---|---|---|
| P0 | NASA data volume too large for home internet or free storage | P0-06 estimate exceeds a few days of download or tens of GB | Narrow history or region; use server-side subsetting |
| P1 | District boundary or renaming errors | Name lookup tests fail | Alias table, manual review of top 100 districts |
| P2 | Numbers drift from independent tools | Spot checks outside tolerance | Fix before any agent work; don't proceed to P3 |
| P3 | Local model too slow or inaccurate | P0-07 / P3-08 miss targets | Rule-based path first; smaller model; hosted fallback decision |
| P4 | Free tier limits (memory, sleep, request time) | Staging fails P5-06 or cold starts exceed timeout | D-HOST fallback; async jobs |
| P5 | Benchmark accuracy below gate | < 90% | Fix by category; narrow scope rather than weaken gate |
| P6 | Too few beta users | < 20 recruited by week 23 | Reach out through journalism and NGO networks earlier (start in P4) |
| P7 | A provisional-data answer is cited, then revised | Revision notices unread | Strong provisional badge; revision email |

---

## 13. After v1.0 (v1.5 candidates, in rough priority order)

1. HLS/MODIS vegetation with cloud-cover refusal rules
2. MCP endpoint so other agents can call the verified tools
3. Batch API and the first insurer or agri-lender pilot
4. Paid tiers (Pro, Team) and billing
5. Two-source IMERG vs MERRA-2 rainfall comparison
6. Hindi and regional languages
7. Sandboxed code execution, only if a clear need appears and a safe host is available
