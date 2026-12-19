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
| A1 | **Postgres** for users, quotas, answers and audit log. Neon free: 1 GB, 100 CU-hours/mo, 5-min auto-suspend that cannot be disabled. Not Supabase — free projects are paused after a week idle | Resolved, [ADR 0008](docs/decisions/0008-hosting-and-commercial-posture.md) |
| A2 | **Parquet + DuckDB** for the derived district store, committed into the Vercel function bundle (500 MB cap) | Resolved, ADR 0008 |
| A3 | **`qwen3.5:2b-q4_K_M`** (Apache 2.0) via Ollama's native `format` schema decoding. Not `qwen2.5:3b` — it is under a non-commercial research licence | Resolved, [ADR 0007](docs/decisions/0007-planner-model-and-decoding.md) |
| A4 | **No arbitrary code execution in v1.** The model produces a structured plan; vetted analysis functions compute; notebooks come from templates | Resolved, [ADR 0003](docs/decisions/0003-llm-plans-code-computes.md) |
| A5 | **Pre-computed district-level data**, built on your machine, ingested nightly by GitHub Actions cron | Resolved, ADR 0008 |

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
| U1 | A non-technical user can ask a plain-English question about **rainfall (IMERG Late, 1998–present)** and **daily temperature (MERRA-2 M2SDNXSLV)** for **Indian districts and states**, and get an answer in **< 60 s** | P3-08, P5-06 |
| U2 | Every answer shows dataset short name, version, DOI, run type (provisional/final), date range, data cut-off date, method, a chart, a map, a BibTeX/APA citation and a **notebook that reproduces the number** | P2-08, P2-09, P4-09 |
| U3 | Every number in the answer text comes from computed results (enforced by code, not by prompting) | P3-06 |
| U4 | Out-of-scope or unsupportable questions are **refused with a reason and a suggested alternative** | P3-04, P4-10 |
| U5 | A free account gets **20 answers/month**, enforced. **Changed 2026-12-19 by the owner: unlimited answers for every user** ([ADR 0044](docs/decisions/0044-unlimited-answers-for-every-user.md)); the cap still exists as a setting | P4-03 |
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
| P0 | Foundations & feasibility spikes | 1–2.5 | 9.5 | M0 | G0: ground truth, measured data volume and model bake-off done |
| P1 | Data layer | 3–7 | 29 | M1 | G1: derived store matches Giovanni spot checks |
| P2 | Analysis engine | 8–12 | 17.5 | M2 | G2: golden tests pass; notebook reproduces numbers |
| P3 | Agent layer | 12–16 | 20 | M3 | G3: gold questions pass; ambiguous input clarifies, never guesses |
| P4 | API & web app | 16–21 | 28 | M4 | G4: usable app, quotas and refusals work |
| P5 | Benchmark & hardening | 21–23 | 11.5 | M5 | G5: benchmark and security gates |
| P6 | Private beta | 23–25 | 9.5 | M6 | G6: beta feedback resolved |
| P7 | Public launch | 26 | 4 | M7 | G7: v1.0 launched |
| | **Total** | **26** | **129.5** | | |

> **Updated 2026-12-14** after Phase 0 research. See [`docs/research/phase0-findings.md`](docs/research/phase0-findings.md)
> for the evidence and [`docs/decisions/`](docs/decisions/) for ADRs 0004–0009. Five findings changed this plan:
> IMERG Final stopped on 2025-09-30 (Late is now the backbone); the project must be renamed before public
> release; the boundary polygons, not the NASA data, govern licensing; the best-scoring local model is
> non-commercial; and Vercel's free tier forbids commercial use.

**Capacity:** 26 weeks × 5 days = 130 days. Planned work is 129.5 days, so **buffer is 0.5 days**. §8 lists what to cut, in order, if you fall behind. If the weekly dashboard shows more than 10% slippage by the end of P2, either cut scope or move the launch date. Don't compress testing.

---

## 6. Phases in detail

Task line format (used by the issue script):
`- [ ] **ID** | area | title | days | deps | acceptance`

### Phase 0 — Foundations & feasibility spikes (weeks 1–2.5)

**Purpose:** turn the PRD's assumptions into measured facts before building on them.

- [x] **P0-01** | infra | Create repo, folder layout, linting, tests and CI | 1d | — | CI runs lint and a sample test on every push
- [x] **P0-02** | infra | Create the GitHub Project, labels, milestones; import this plan's tasks | 0.5d | P0-01 | Board exists with columns Backlog/Ready/In progress/In review/Done, all P0–P7 issues imported
- [x] **P0-03** | data | Create Earthdata Login and download one IMERG file with earthaccess | 0.5d | — | A granule opens in xarray and a map plots
- [x] **P0-04** | legal | Act on the data-terms research: confirm the rename and the credential model | 0.5d | — | ADR 0004 and ADR 0009 merged; findings recorded in `docs/research/phase0-findings.md` §2
- [x] **P0-05** | data | Hand-compute ground truth: one district's monsoon rainfall total and anomaly in a notebook | 2d | P0-03 | Notebook committed; result cross-checked against Giovanni or another independent tool
- [x] **P0-06** | data | Measure the REAL India-subset size: one authenticated Harmony/HOSS job per dataset for one day | 1d | P0-03 | Actual compressed MB/day for IMERG Late and M2SDNXSLV; disk budget confirmed or redone (research §4 sized this by arithmetic only)
- [x] **P0-07** | agent | Re-benchmark the planner models on AC power, grading all 7 fields against a held-out set | 1d | — | qwen3.5:2b vs granite4:7b-a1b-h on a question set not used for prompt examples; `baseline` field graded; ADR 0007 confirmed or revised
- [x] **P0-08** | benchmark | Write 20 gold questions with answers, including at least 6 that must be refused | 1.5d | P0-05 | File `benchmark/gold_v0.yaml` committed
- [x] **P0-09** | data | Verify in CMR the short names, versions, DOIs and latencies for IMERG and MERRA-2 | 0.5d | P0-03 | Verified product table in research §1.3; ADR 0005 records the IMERG Final gap and the Late-run decision
- [x] **P0-10** | data | Choose the Indian boundary source; check its licence, currency and legal conformance | 0.5d | — | ADR 0006 merged: source chosen, the non-unique key found, and the stale-district problem documented
- [x] **P0-11** | infra | Record architecture decisions and confirm or change them | 0.5d | P0-06, P0-07 | ADRs 0001–0009 merged; §2.2 updated

**Exit gate G0:** P0-05, P0-06 and P0-07 complete; measured data volume fits the disk and free-tier limits; one Apache-2.0-licensed local model meets ≥ 80% valid structured plans on a held-out set, grading all seven fields.

> **G0 ASSESSED 2026-12-15: all 11 tasks complete. One criterion passed, one failed.**
>
> **Ground truth (P0-05): PASSED.** Surat 2023 monsoon = **1333.26 mm** over 61 IMERG cells and
> 122 days with no gaps. Two independent access paths (full download, and range-request
> streaming) produced identical numbers. Marked PROVISIONAL until the Giovanni cross-check in
> P1-11, because a gold value from our own reference implementation cannot grade an engine built
> on the same method without circularity.
>
> **Data volume (P0-06): PASSED comfortably.** 3.6 GB for 25 years of both variables over India,
> against ~34 GB free. The feasibility report's concern was unfounded.
>
> **Model accuracy (P0-07): FAILED, deliberately and informatively.**
> `qwen3.5:2b` scored **11/22 (50%)** on the held-out set with a **28.5 s median** latency
> ([ADR 0007](docs/decisions/0007-planner-model-and-decoding.md)). The gate's own fallback therefore
> applies: **the deterministic parser becomes the planner**, which is already the production path under
> ADR 0008 because no free tier can host a model at all. Data volume passed comfortably — 3.6 GB for
> 25 years of both variables against ~34 GB free.
>
> This is the gate working as intended. It converted "a local model will probably do" into a measured
> "it will not", before Phase 3 was built around it.

### Phase 1 — Data layer (weeks 3–7)

**Purpose:** build the pre-computed, versioned district store that the whole product depends on.

- [x] **P1-01** | data | Product registry: schema and YAML for each product (variables, units, version, DOI, resolution, latency, quality tier, limitations) | 2d | P0-09 | Registry validates against its schema; resolver can read latency and limitations
- [x] **P1-02** | data | Ingest IMERG **Late** (GPM_3IMERGDL) 1998–present for the India bbox via Harmony/HOSS, one async job per year | 3d | P0-06, P1-01 | Resumable, self-throttled (~6 connections); granule-level version token (V07B/V07C) stored per day; row counts and coverage reported
- [x] **P1-03** | data | Optional IMERG **Final** backfill (GPM_3IMERGDF, 1998 to 2025-09-30) as the opt-in research-grade series | 2d | P1-02 | Final stored as a separate series, never merged into Late; opt-in path tested end to end
- [x] **P1-04** | data | Load district boundaries: surrogate key, geometry hash, name aliases, Leh caveat flag | 3d | P0-10 | Loads without a unique-constraint failure (dist_lgd is NOT unique); lookup tests pass for 30 names; districts changed since the file's vintage are flagged unanswerable
- [x] **P1-05** | data | Zonal-statistics pipeline (area-weighted) per district per day for precipitation | 3d | P1-02, P1-04 | Output matches an independent calculation for 5 districts within tolerance
- [x] **P1-06** | data | Derived store (Parquet/DuckDB) with provenance columns: source product, version, run type, granule range, ingest time | 2d | P1-05 | Every row traceable to its source; store size reported
- [x] **P1-07** | data | Climatology: fixed baseline period (confirm in P0), daily and monthly, per district | 2d | P1-06 | Climatology reproduces the hand-computed value from P0-05
- [x] **P1-08** | data | MERRA-2 daily temperature from **M2SDNXSLV** (T2MMEAN/T2MMAX/T2MMIN), global file, no subsetting | 2d | P1-01, P1-04 | Daily per-district values with contributing grid-cell count recorded; 249x smaller than the hourly collection, so the global file is ingested directly
- [x] **P1-09** | data | Scheduled incremental update job with freshness metadata and alerts | 2d | P1-03, P1-06 | Job appends new days, updates "latest available date", and alerts when data lags its expected latency
- [x] **P1-10** | data | Re-version and run-upgrade detection: flag changed CMR versions; re-run stored provisional answers when Final arrives | 2d | P1-09 | Simulated upgrade flags a revised value and marks the old answer as revised
- [x] **P1-11** | data | Validation suite vs Giovanni spot checks for rainfall and temperature | 2d | P1-05, P1-08 | 10 spot checks within a documented tolerance, report committed
- [x] **P1-12** | data | Evaluate a credential-free alternative (CHIRPS, IMD gridded) against IMERG Late over Indian districts | 1.5d | P1-05 | Agreement statistics for 10 districts; recommendation on whether to keep the Earthdata dependency or drop it
- [x] **P1-13** | data | Boundary currency: source geometry for post-2023 district changes and cross-check against Survey of India | 2.5d | P1-04 | Ladakh's 5 new and Rajasthan's 9 abolished districts resolved or explicitly refused; SoI conformance check run; licence chain documented

**Exit gate G1:** store covers the agreed history; spot checks pass; incremental update works for at least 3 consecutive runs; store size fits free storage limits.

### Phase 2 — Analysis engine (weeks 8–12)

**Purpose:** deterministic, tested functions that produce every number, with provenance and a reproducible notebook.

- [x] **P2-01** | engine | Query spec: JSON schema for variable, region, period, operation, run policy | 1.5d | P1-01 | Schema + validator + 20 valid/invalid examples tested
- [x] **P2-02** | engine | Region resolver: district/state names, fuzzy matching, ambiguity handling | 2d | P1-04 | Ambiguous names return a clarification request, not a guess
- [x] **P2-03** | engine | Analysis tools: total, mean, time series | 2d | P2-01, P1-06 | Unit tests against known values
- [x] **P2-04** | engine | Anomaly vs climatology: absolute, percent and percentile | 2d | P2-03, P1-07 | Reproduces P0-05 ground truth exactly
- [x] **P2-07** | engine | Verifier: units, physical bounds, fill values, coverage gaps, provisional-vs-final bias caveat, confidence level | 3d | P2-03 | Seeded bad inputs are each caught with the right message
- [x] **P2-08** | engine | Provenance and citation builder: short name, version, DOI, run type, cut-off date, BibTeX/APA | 2d | P1-01, P1-06 | Output validated against CMR metadata for each product
- [x] **P2-09** | engine | Notebook/script exporter from templates | 3d | P2-03, P2-08 | A test executes the exported notebook and matches the original number exactly
- [x] **P2-10** | engine | Golden-test suite and regression runner | 2d | P2-04 | CI fails if any golden answer changes without an approved update

**Exit gate G2:** all golden tests pass; notebook reproduction passes in CI; verifier catches all seeded errors.

> **G2 ASSESSED 2026-12-16: all 8 tasks complete (P2-05/P2-06 cut per §8, as planned). Two
> criteria passed outright; one passes locally but not yet inside the hosted CI job.**
>
> **Golden tests (P2-10): PASSED.** `tests/test_golden.py` recomputes every gold question and
> fails on any drift from `benchmark/golden_v0.json` unless approved via `tools/golden.py
> --update`; a correctness check layers on top for G01, the one question with an independently
> verified value (P0-05).
>
> **Verifier (P2-07): PASSED.** Every seeded bad input (a leaked fill value, a physical-bound
> violation, insufficient or thinly-weighted coverage, a corrupted baseline year) is caught with
> a stable, named code, pinned by 29 tests.
>
> **Notebook reproduction (P2-09): PASSED locally, not yet "in CI" as literally written.**
> `tests/test_notebook.py` executes the exported notebook through `nbclient` against the real
> derived store and confirms it reproduces the P0-05 ground truth exactly — but both it and the
> golden regression test (P2-10) skip when no derived store is present, and GitHub Actions' hosted
> job has no multi-gigabyte store to check against (the same limitation every store-dependent test
> since Phase 1 has had). The gate's intent — the reproduction is tested, automatically, not by
> hand — is met; "in CI" specifically is not, and would need either a small committed store
> subset or a self-hosted runner, neither built here. Recorded as a waiver, not silently passed.
>
> Every Phase 2 module that touches a number was reviewed by three independent adversarial lenses
> before commit (ADRs 0016–0022); together they found and fixed real defects in every one of the
> eight tasks, several on data this phase already ships (M2SDNXSLV's own title breaking LaTeX
> unescaped; a region name breaking out of a generated code string) rather than on hypothetical
> inputs. Each ADR's "Found by adversarial review" section is the exact count and fix for its task.

### Phase 3 — Agent layer (weeks 12–16)

**Purpose:** natural language in, safe structured query out, honest refusals, answers that only contain computed numbers.

- [x] **P3-01** | agent | ~~Finish the LLM adapter: fake adapter for tests, timeout and retry policy~~ **CUT** | 0.5d | P0-07 | Cut per the dashboard note at G3: `planner.py` already existed from P0-07 and the production path (P3-03) never calls it, so there was nothing left to build
- [x] **P3-02** | agent | ~~Shrink the planner schema to phrases and derive dates/baseline/operation in code~~ **CUT** | 2d | P3-01, P2-01 | Cut per the dashboard note at G3: `agent/schema.py`'s `Query` already derives these fields (P2-01), and the production parser (P3-03, ADR 0023) emits the full schema directly from phrases
- [x] **P3-03** | agent | Deterministic parser over the FULL ~780-district gazetteer — this is the production planner (ADR 0008) | 3d | P2-01, P2-02 | Emits every field including `baseline`; coverage measured on a held-out set; works with no model running at all — `agent/parser.py`, 100% on a 400-question synthetic held-out set, all 14 gold answerable items round-trip exactly, all 8 refusal items behave as scoped; ADR 0023
- [x] **P3-04** | agent | Refusal engine v1: out-of-scope variable, sub-grid scale, unsupported region, future date, terrain flag, latency tier | 3d | P1-01 | Each rule has tests and returns a reason plus a suggested alternative
- [x] **P3-05** | agent | Answer composer: prose from computed results (templates first, LLM paraphrase optional) | 3d | P2-08, P3-04 | Composer output includes chart data, map data and provenance block — `agent/compose.py`, every number traced through one `_record` choke point into `Answer.facts`; all 12 non-stale gold answerable items match `golden_v0.json` exactly, G14 correctly produces a no-number `baseline_incomplete` outcome; ADR 0025
- [x] **P3-06** | agent | Number guard: any number in prose that is not in the computed results fails the answer | 1.5d | P3-05 | Tests inject invented numbers and all are rejected
- [x] **P3-07** | agent | End-to-end CLI and evaluation harness over the gold questions | 2d | P3-02, P3-05, P0-08 | One command runs all gold questions and prints accuracy and refusal metrics
- [x] **P3-08** | agent | Latency profiling and optimization on your CPU | 2d | P3-07 | Median < 60 s and p95 < 90 s on the gold set; hot spots documented (MET: p95 ~0.5-0.7s, ~100x+ margin - see ADR 0028)
- [x] **P3-09** | agent | LangGraph orchestration: clarification interrupt, verify-repair cycle, checkpointed state | 3d | P3-05, P3-06 | Ambiguous district (5 names are duplicated across states) interrupts and resumes with state intact; failed verification routes to repair or refusal; checkpoints serve as the audit trail (ADR 0010) — `agent/orchestrate.py`, `langgraph==1.3.4`; a real Aurangabad clarify-then-resume round-trips across two independently opened `SqliteSaver`s on the same file (simulating two processes); verify/compose failure takes a real, distinct "repair/refuse" edge, honestly left as refusal-only since no repair strategy exists yet; extended layering test (static + a genuine runtime import sweep) confirms LangGraph never loads outside `agent/`; ADR 0029

**Exit gate G3:** ≥ 90% numeric accuracy and ≥ 90% correct refusals on the 20 gold questions; number guard has zero known bypasses; an ambiguous district clarifies rather than guesses; **no module outside `earth_agent.agent` imports LangGraph**, so the numeric path stays framework-free (ADR 0010).

> **G3 ASSESSED 2026-12-17: all 9 tasks complete (P3-01/P3-02 cut per the dashboard note — `planner.py`/`schema.py`
> already existed from P0-07/P2-01). Two of four criteria PASSED; one is honestly UNMET on today's evidence; one
> PASSED with a caveat closed by this task's own review.**
>
> **Refusal accuracy: PASSED.** 100% (8/8) on the gold refusal set (`tools/eval_gold.py`, P3-07) — every refusal
> reaches the matching `reason_code`, every required word, a real suggested alternative.
>
> **Numeric accuracy: NOT MET — honestly, not fudged.** `gold_v0.yaml` carries an independently-verified
> `expect.value` for exactly one answerable item (G01); the rest are `value: null` pending P5-01's benchmark. One
> correct answer is not a 90% measurement of anything; P3-07's harness says so explicitly rather than reporting a
> 100%-of-one number as if it met the bar. This is the one gate criterion Phase 3 cannot close by itself — it needs
> P5-01's independent gold values, which is out of this phase's scope by design (`gold_v0.yaml`'s own header says
> so from P0-08 onward).
>
> **Number guard: PASSED, zero known bypasses.** P3-06's own adversarial review found three real Unicode-based
> bypasses (superscript/circled digits outside `\d`'s matched category; zero-width-space and bidi-override
> characters splitting or reordering digits from separate real facts into an unlisted number) and closed all three
> with an unconditional pre-check rejecting invisible/bidi-control/non-ASCII-numeric characters anywhere in
> composed prose, each pinned by a regression test. This task's own review re-attempted a bypass from a different
> angle (resuming a clarification, forcing a compose failure) and found none.
>
> **Ambiguous district clarifies rather than guesses: PASSED.** `decide()` already returned `Outcome.CLARIFY`
> rather than guessing (P3-04); this task proves the full human-in-the-loop round trip actually works end to end —
> a real "What was the rainfall in Aurangabad during the 2023 monsoon?" interrupts with the resolver's own
> `Clarification` (not a paraphrase), and resuming with the Maharashtra candidate's index reaches a real composed
> answer ("Chhatrapati Sambhajinagar, Maharashtra ... 655.04 mm"), proven across two independently-opened
> `SqliteSaver` checkpointers on the same file (simulating separate processes, not just one Python session holding
> live objects). Adversarial review found and closed a real gap here too: `Command(resume=True)` previously passed
> Python's own `isinstance(x, int)` (bool is an int subclass) and silently landed on index 1; fixed with an
> explicit bool exclusion, pinned by a regression test, alongside a separate fix for an unhandled `KeyError` when
> resuming a thread that was never started.
>
> **No module outside `earth_agent.agent` imports LangGraph: PASSED, with the enforcement itself strengthened.**
> Adversarial review built a working bypass by hand — `importlib.import_module("langgraph" + ".graph")` placed in
> `earth_agent.data` — and confirmed BOTH existing AST-based layering tests passed anyway, since neither can see a
> dynamic import. No such bypass exists anywhere in the repo today (confirmed by grep and by a real runtime import
> sweep), but the enforcement mechanism had a real hole for the one invariant this whole task exists to guarantee.
> Closed two ways: an AST check for `importlib.import_module`/`__import__` calls naming a forbidden root, and —
> the load-bearing fix, since string-built import targets defeat even that —
> `test_no_module_outside_the_agent_layer_ever_loads_langgraph_at_runtime`, which actually imports every module
> under `engine`/`registry`/`data`/the top-level package in one process and asserts `langgraph`/`langchain` never
> appear in `sys.modules` afterward.
>
> Every Phase 3 module that touches a number or a refusal reason was reviewed by three independent adversarial
> lenses before commit (ADRs 0023–0029); together they found and fixed real defects in every one of the nine
> tasks — among them a latency-check bug that would have silently allowed a too-recent rainfall query past the
> refusal engine (P3-04), a self-contradictory anomaly sentence from independently-rounded numbers (P3-05), the
> three number-guard bypasses above (P3-06), a mis-keyed anomaly accuracy check that would have silently corrupted
> the one real accuracy statistic once P5-01 lands (P3-07), and the resume/layering gaps above (P3-09). Each ADR's
> "Found by adversarial review" section is the exact count and fix for its task.

### Phase 4 — API and web app (weeks 16–21)

**Purpose:** wrap the engine in a usable product within free-tier limits.

- [x] **P4-01** | api | FastAPI service skeleton: async job model, health check, config, error format | 2d | P3-07 | Service starts; a job can be submitted and polled
- [x] **P4-02** | api | Authentication and user accounts | 3d | P4-01 | Sign-up/login works; provider choice recorded as a decision
- [x] **P4-03** | api | Quotas (20 answers/month free), rate limits and a global spend/usage ceiling | 2d | P4-02 | 21st answer in a month is blocked with a clear message; tests included
- [x] **P4-04** | api | Answer storage, history and audit log in Postgres | 2d | P4-01 | Every answer saved with inputs, outputs, versions and timings
- [x] **P4-05** | web | React app scaffold, routing and basic design system | 2d | — | App deploys to the free host; CI builds it
- [x] **P4-06** | web | Chat UI with progress status | 3d | P4-05, P4-01 | A question goes through and shows step-by-step status
- [x] **P4-07** | web | ~~Map view (district shading)~~ **CUT to table + chart** | 3d | P4-06 | Cut per §8 item 4, chosen by the owner 2026-12-18: [ADR 0012](docs/decisions/0012-boundary-licence-and-what-may-be-published.md) found a published map of India is the regulated act and LGD_Districts cannot back one until Survey of India answers in writing. The result is shown as a table beside the chart; no boundary geometry is deployed at all. **Re-opened 2026-12-19 by the owner's decision:** [ADR 0043](docs/decisions/0043-explore-india-district-map-and-pages.md) adds an Explore India map and district pages drawn from LGD_Districts. Every figure is a composed answer; the browser gets a projected drawing, never the polygons
- [x] **P4-08** | web | Charts: time series and anomaly | 2d | P4-06 | Charts render from the API payload; accessible colors and labels
- [x] **P4-09** | web | Provenance panel: dataset, version, DOI, run type, cut-off, citation copy, notebook download | 2d | P4-06, P2-09 | All U2 fields visible; copy-citation works
- [x] **P4-10** | web | Refusal UX: reason plus suggested alternative questions | 1.5d | P4-06, P3-04 | Each refusal rule shows an understandable message
- [x] **P4-11** | web | Shareable answer link with citation footer | 2.5d | P4-04, P4-09 | Link opens a read-only answer page with full provenance
- [x] **P4-12** | infra | Free-host cold-start handling: wake-up status, queueing, retry and a status page | 2d | P4-01 | Idle-start request succeeds with a clear "waking up" state
- [x] **P4-13** | infra | Deploy the staging environment on the free tiers | 1d | P4-01, P4-05 | Staging URL works end to end with the real derived store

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
- [ ] **P7-05** | legal | Final consumer brand: clear a name against the IP India and USPTO registries | 0.5d | P7-01 | Name cleared by a trademark search of the official registries, not aggregators; ADR 0009 superseded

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
| D-NAME | The product and public repo name | ~~push~~ | **Resolved:** `earth-agent` as the working name; distinctive candidates were all contested. Final brand deferred to P7-05. [ADR 0009](docs/decisions/0009-project-naming.md) |
| D-COMMERCIAL | Commercial or non-commercial for v1? | ~~P4-13~~ | **Resolved: non-commercial v1.** Keeps Vercel Hobby and the whole free stack legitimate. Revisit when there is evidence of willingness to pay. ADR 0008 |
| D-LLM-PROD | Where does the planner run in production? | ~~G3~~ | **Resolved:** deterministic parser. Ollama runs on no free tier, and Ollama Cloud has no structured output. ADR 0008 |
| D-HOST | Backend host | ~~P4-13~~ | **Resolved:** Vercel Hobby Python runtime (2 GB, 300 s, no sleep) + GitHub Actions cron. ADR 0008 |
| D-GEO | Boundary source | ~~P0-10~~ | **Resolved:** ramSeraph `LGD_Districts` (CC0), with a surrogate key. [ADR 0006](docs/decisions/0006-boundary-source-and-district-key.md) |
| D-AUTH | Authentication provider | ~~P4-02~~ | **Resolved:** self-built email + password (argon2id) with server-side sessions in Postgres. Clerk and Supabase Auth evaluated; Supabase's free projects pause after 7 days, at odds with G4. No password reset in v1. [ADR 0032](docs/decisions/0032-authentication-self-built-password-and-server-sessions.md) |
| D-BASE | Climatology baseline period | ~~P1-07~~ | **Resolved:** 2001–2020 fixed reference normal, plus first-class `trailing` and `explicit` windows. [ADR 0013](docs/decisions/0013-climatology-baseline.md), refined by [ADR 0016](docs/decisions/0016-production-query-spec.md) |
| D-ALT | Keep the Earthdata dependency, or move to a credential-free source (CHIRPS/IMD)? | ~~P1-12~~ | **Resolved: keep Earthdata.** CHIRPS daily is IMERG Late redistributed by CHC's own README (not independent); IMD has no current-year file and reproduces the Leh problem. [ADR 0014](docs/decisions/0014-credential-free-alternative-evaluated-and-rejected.md) |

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
| P0 | 9.5 | 9.5 | 11 / 11 | ⚠ G0 (waived) | Model gate FAILED at 50% (ADR 0007) → deterministic parser adopted instead (ADR 0008); data-volume gate passed |
| P1 | 29 | | 13 / 13 | ✅ G1 | Full 1998–2026 history backfilled (both products, independently re-verified end to end, 2026-12-17); +P1-12 (credential-free alternative evaluated, Earthdata kept), +P1-13 (boundary currency) |
| P2 | 17.5 | | 8 / 8 | ✅ G2 (1 waiver) | Golden tests and verifier passed outright; notebook reproduction waived "in CI" specifically (passes locally, no store in the hosted job). P2-05/06 cut: a district is ~1 MERRA-2 cell |
| P3 | 20 | | 9 / 9 | ✅ G3 (1 criterion deferred) | Refusal accuracy, number guard, clarify-not-guess and the LangGraph layering boundary all PASSED; ≥90% numeric accuracy formally NOT MET — only one gold item (G01) has an independently-verified value, the rest need P5-01's benchmark by design. +P3-09 LangGraph orchestration (ADR 0010). P3-01/02 cut: already built in P0-07/P2-01 |
| P4 | 28 | | 13 / 13 | ☐ G4 | **All 13 tasks done** (P4-07 cut to table + chart, ADR 0012). A protected Vercel preview (sin1) runs on Neon Postgres with the store mirrored from a GitHub release (ADR 0036): cold start 3.8 s, G01 1333.26 mm, sessions and paused clarifications survive instance restarts. **G4 still open:** it needs an outside tester and a week within free-tier limits on staging |
| P5 | 11.5 | | 0 / 6 | ☐ G5 | |
| P6 | 9.5 | | 0 / 5 | ☐ G6 | |
| P7 | 4.5 | | 0 / 5 | ☐ G7 | |
| **Total** | **129.5** | | **54 / 70** | | **0.5 days of buffer.** Anything added now must displace something |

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

1. **RAG over NASA's technical documentation (v1.1 — the first thing after launch).**
   Index the IMERG ATBD, MERRA-2 file specifications, DAAC READMEs and known-issues pages, so a caveat
   or refusal cites the source that supports it instead of asserting it. Today the agent says "IMERG is
   unreliable over complex terrain"; with this it names the ATBD section that says so. Citation-grade
   numbers and citation-grade *explanations*. Embeddings are computed offline and a small index shipped,
   matching how district statistics are handled — no embedding model runs at request time
   ([ADR 0010](docs/decisions/0010-langgraph-orchestration-and-deferred-rag.md)).
   **Estimated 5–8 days, unverified** — NASA ATBDs are large technical PDFs and acquisition plus chunking
   may run longer. Scope it before committing to a date.
2. HLS/MODIS vegetation with cloud-cover refusal rules
3. Semantic product routing once the registry outgrows a lookup table (needs 1)
4. MCP endpoint so other agents can call the verified tools
5. Batch API and the first insurer or agri-lender pilot
6. Paid tiers (Pro, Team) and billing
7. Two-source IMERG vs MERRA-2 rainfall comparison
8. Hindi and regional languages
9. Sandboxed code execution, only if a clear need appears and a safe host is available
