# Phase 0 retrospective

> **Period:** 2026-12-14 to 2026-12-15 · **Status:** complete, 11/11 tasks, milestone M0 closed
> **Repository:** https://github.com/NISHITSOMANI/earth-agent · **Board:** [projects/1](https://github.com/users/NISHITSOMANI/projects/1)

Phase 0 existed to answer one question: **are the assumptions this project is built on actually true?**
It found that several were not, and two of those would have wasted months had they surfaced in Phase 3
instead.

---

## 1. What Phase 0 was for

The plan budgeted 9.5 days across 11 tasks to replace assumptions with measurements before any
infrastructure was built on them. The feasibility report had flagged a list of claims as `[unverified]`;
the PRD contained figures nobody had checked; and the whole architecture rested on three guesses — that
a local model could plan queries, that NASA's Final rainfall product was current, and that disk space
would be the binding constraint.

All three turned out to be wrong, in different directions.

---

## 2. What was delivered

| | |
|---|---|
| Tasks completed | **11 / 11** |
| Commits | 19 |
| Code churn | +6,608 / −237 lines across 80 file-changes |
| Python files | 23 (2,473 lines) |
| **Tests** | **54, all passing** |
| Architecture decision records | 9 |
| GitHub issues created | 69, across 8 milestones |
| CI | green |

### By task

| Task | Delivered |
|---|---|
| **P0-01** | Python 3.12 scaffold, ruff + pytest, CI on every push |
| **P0-02** | 69 issues, 8 milestones, 16 labels, project board with 4 dashboard fields |
| **P0-03** | Earthdata Login verified end to end: auth → CMR search → download → open in xarray |
| **P0-04** | Data licensing and NASA branding researched; ADRs 0004 and 0009 |
| **P0-05** | Ground truth: Surat 2023 monsoon = **1333.26 mm**, 61 cells, 122 days, no gaps |
| **P0-06** | Real file sizes measured, replacing arithmetic estimates |
| **P0-07** | Planner benchmark on a held-out set, grading all seven fields |
| **P0-08** | `gold_v0.yaml` — 22 questions, 8 of which must be refused (36%) |
| **P0-09** | Every product identifier verified against the CMR API |
| **P0-10** | Boundary source chosen, licence checked, defects found by parsing the file |
| **P0-11** | All nine ADRs reconciled against evidence; `docs/decisions/README.md` index |

---

## 3. Exit gate G0: two criteria passed, one failed

| Criterion | Target | Result | |
|---|---|---|---|
| Ground truth computed | — | 1333.26 mm, two independent access paths agreeing | **PASS** |
| Data volume fits disk | < ~34 GB | 3.6 GB for 25 years of both variables | **PASS** |
| Local model accuracy | ≥ 80% | **50%** (11/22), 28.5 s median latency | **FAIL** |

The model gate failing is the gate working. The plan's own fallback applied — the deterministic parser
becomes the planner — and that was already the conclusion of ADR 0008 for an unrelated reason: no free
hosting tier can run a model at all. Two independent lines of evidence reached the same place.

---

## 4. The five findings that changed the plan

### 4.1 IMERG Final stopped producing 440 days ago

The PRD, the feasibility report and the original plan all treated **IMERG Final** as the citation-grade
rainfall product with a ~3.5 month latency. Querying CMR directly showed `GPM_3IMERGDF` marked
`CollectionProgress: COMPLETE`, with its newest granule dated **2025-09-30**. NASA stopped the V07 Final
record deliberately when its parent products moved to V08, and V08 Final — projected for autumn 2026 —
still had not appeared.

**Consequence:** the product as designed could not have answered any question about the preceding
14 months. A nightly ingestion job pointed at that collection would have polled forever and returned
nothing, silently, until somebody noticed.

**Resolution (ADR 0005):** IMERG **Late** becomes the backbone. It is the only daily product spanning
1998 to the present with no gaps — 10,573 granules, one per day.

The obvious repair, *"Final for old dates, Late for new"*, was **rejected**. Every multi-year query this
product exists to answer crosses 2025-09-30, so a date-triggered switch would mix runs inside a single
chart series, at a discontinuity the user cannot see. That is precisely the silent substitution the
product's third rule forbids.

### 4.2 The project name was a legal problem

Research against primary sources found that **51 U.S.C. § 20141** restricts use of NASA's name in a
manner implying endorsement, and that NASA's own Advertising Guidelines explicitly prohibit the
*"NASA X (Brand Name)"* pattern on websites and products.

The intended public repository name was `nasa-earth-data-agent`. The data itself carries no such
restriction — it is effectively CC0, and commercial use is permitted. Only the *name* was the problem.

**Resolution (ADR 0009):** renamed to `earth-agent` before the first public push. Candidate distinctive
names were each checked rather than chosen on sound, and **every one was contested**:

| Candidate | Why rejected |
|---|---|
| Pramaan | `e-Pramaan` is a Government of India platform; a registered `PRAMAN` mark covers Class 42 *"Agriculture and forestry; Platform as a service"* |
| Varuna | Semantically ideal (waters, and truth), but multiple Class 42 filings and PyPI taken |
| Varsha | "Varsha Mitra" is already a pre-monsoon flood intelligence platform |
| Anvaya | PyPI taken |

Real brand clearance was deferred to P7-05, with an attorney and the official registries. Nothing here
was a clearance opinion, and the ADR says so.

### 4.3 The boundary polygons, not NASA, govern licensing

A district statistic is *NASA raster × somebody's polygons*. The NASA half is free. The polygon half is
not, and it determines what may be charged for and how output may be licensed. GADM forbids commercial
use; OpenStreetMap's ODbL share-alike reaches derived databases; Indian law separately constrains how
the external boundaries may be drawn at all.

Having chosen a CC0 source, **the file was parsed rather than trusted** — and three defects confirmed:

- **`(state_lgd, dist_lgd)` is not unique.** 784 distinct keys across 785 rows, colliding on `(1, 0)`:
  Muzaffarabad and Mirpur. A `UNIQUE` constraint fails at load.
- **Ladakh holds 2 districts, not 7.** The five inaugurated in April 2026 are absent, and the upstream
  source is now token-gated, so there is no self-service path to current geometry.
- **Rajasthan holds 50, not 41.**

**Resolution (ADR 0006):** surrogate key, geometry hash per district, and districts changed since the
file's 2023 vintage are **refused rather than approximated** — because we cannot compute a statistic for
a polygon we do not have.

### 4.4 The best-scoring local model could not be shipped

The initial bake-off recommended `qwen2.5:3b-instruct`. Checking its licence through Ollama's own API
returned **"Qwen RESEARCH LICENSE AGREEMENT"** — non-commercial. The alternative already installed,
`qwen3.5:2b-q4_K_M`, is Apache 2.0.

The accuracy argument did not survive either: the original harness **graded six fields, not seven**,
silently omitting `baseline` — the exact field the ten-year-average feature depends on — and the
recommended model gets it wrong.

**Resolution (ADR 0007):** build on the Apache-2.0 model, with a harness that imports its field list
from the schema so a field cannot be dropped silently again.

### 4.5 Vercel's free tier forbids commercial use

Vercel Hobby ToS §4: *"You shall only use the Services under a Hobby plan for your personal or
non-commercial use."* That collides with the PRD's paid tiers.

**Resolution (ADR 0008):** non-commercial v1, stated plainly in the README rather than left implicit.
Going commercial later means Fly.io at $3.69/month or Railway at $5/month — contained, because nothing
depends on Vercel specifically.

---

## 5. Measurements that replaced guesses

### Disk: the worry was unfounded

| | IMERG Late | MERRA-2 daily |
|---|---|---|
| Global granule | 32.30 MB | 1.73 MB |
| India subset | 0.384 MB/day | 0.012 MB/day |
| **25 years** | **≈3.5 GB** | **≈0.1 GB** |

About **3.6 GB** against ~34 GB free. The feasibility report's concern that disk would force a shortened
history was wrong.

**Correction worth carrying forward:** CMR advertises the IMERG granule as ~12 MB. It is **32.30 MB** —
a 2.7× underestimate. CMR metadata should not be used for capacity planning.

### The planner model

| | |
|---|---|
| Exact match (all 7 fields) | **11/22 — 50%** |
| Latency | median **28.5 s**, range 16–51 s |

Field failures: `operation` 5, `baseline` 4, `start_date` 3, `end_date` 3, and one each for
`region_type`, `region`, `variable`.

**`operation` and `baseline` caused 9 of 18 errors** — the two fields the earlier harness had failed to
grade. And both are the most *rule-shaped*: "the N-year average ends the year before the query year" is
mechanical. A parser gets it right every time; a 2B model got it wrong four times in 22. That argues for
the rules, not against the schema.

### Ground truth

**Surat, 2023 monsoon: 1333.26 mm**, 61 cells, 122 days, no gaps.

| Month | mm |
|---|---|
| June | 284.84 |
| July | 595.33 |
| **August** | **39.92** |
| September | 413.17 |

Two checks give confidence. The streaming and full-download paths produce **identical** numbers over the
same seven days, so the result does not depend on how the bytes arrived. And August's collapse against
July is consistent with reports that August 2023 was India's driest on record — weak evidence the
pipeline reads real signal.

**It is recorded as PROVISIONAL, not gold.** The number came from our own reference implementation. If
the P2 engine is built on the same method and then graded against it, the benchmark confirms only that
the two agree. The Giovanni cross-check in P1-11 breaks that circularity, and a test now *enforces* the
distinction: every gold value must declare PROVISIONAL or VERIFIED and name what would settle it.

---

## 6. Problems hit, and how they were handled

### Environment and tooling

| Problem | Handling |
|---|---|
| `gh` CLI not installed; MSI needed admin (exit 1602) | Installed the portable binary to a user directory — no elevation |
| Earthdata downloads failed with `EulaNotAccepted` | **Not a bug.** Each DAAC needs a one-time browser authorisation. Recorded in ADR 0004 because the ingestion machine account will need the same, so provisioning it is not purely a secrets task |
| `pip install` stalled 25 minutes at 30 s CPU | Killed, installed in smaller stages — succeeded immediately |
| Boundary download at **9 KB/s** | PowerShell's `Invoke-WebRequest`, not the connection. `curl` ran at ~1 MB/s — **100× faster** |
| Ground truth projected at **~6 hours** | Rewrote to stream granule windows over HTTP range requests: **~11 s/granule instead of ~180 s**. Validated by agreement with the download path |

### Mistakes I made

These are recorded because the process failures are more instructive than the technical ones.

**1. Killed the benchmark by mistake.** While stopping a stalled download I misread which PIDs belonged
to which job and killed the wrong process. Cost ~20 minutes. The partial data I had was also
contaminated by transport errors I nearly drew a firm conclusion from — the re-run showed 7/10 where the
first had shown 5/17.

**2. Committed a partial 22 MB binary to a public repository.** `data/` was only partly gitignored and I
used `git add -A`. Untracked now, and `data/` is ignored wholesale — but **the blob remains in history**.
Removing it needs a rewrite, which force-push rules correctly blocked, and which is the owner's call.

**3. Three commits reached the repository with failures CI then caught.** Twice because I piped
`ruff check` into `tail` — a pipeline reports its *last* stage's status, so a non-zero exit was silently
discarded. Once because `ruff check` and `ruff format --check` are different commands and I was only
running one.

Patching each symptom was not working, so the cause got fixed: **`tools/verify.py`** runs exactly what CI
runs, in the same order, checking every exit code and piping nothing. It found a real bug on its first
run — the issue importer crashed on Windows with `UnicodeEncodeError` because task titles contain `≥`
and en dashes that cp1252 cannot encode. CI runs on Linux under UTF-8 and would never have caught it:
the tool worked in CI and crashed on the machine it is meant to be used from.

**4. Built a safety check that failed open.** The benchmark's battery guard existed to prevent a repeat
of measurements taken on battery. Its first real run printed `on_ac=None` and **benchmarked anyway**,
because its PowerShell probe failed and the failure path returned "unknown", which the guard read as
permission to proceed. Rewritten to read the Win32 API through `ctypes` — no subprocess, no PATH lookup,
no JSON parsing — and a probe failure now *refuses*. A check that passes when it cannot measure is not a
check.

### Where the tests earned their keep

Writing tests for the query schema caught a real design bug before any code depended on it. A single
record-start constant of 1998 is wrong: **IMERG begins in 1998 but MERRA-2 begins in 1980**, so a 30-year
temperature climatology is legitimate while a 30-year rainfall climatology does not exist and must be
refused. Record start is now per-variable, with a test pinning the asymmetry.

The benchmark-file test also caught malformed YAML and an invalid baseline in my own hand-written
expectations, on its first run.

---

## 7. What remains open

| Question | Where | Closes in |
|---|---|---|
| Boundary licence chain: Survey of India conformance, and whether CC0 holds for geometry scraped from BharatMaps | ADR 0006 | P1-13 |
| Geometry for districts created after the file's 2023 vintage | ADR 0006 | P1-13 |
| Giovanni cross-check of the ground-truth number | gold_v0 G01 | P1-11 |
| Whether to drop the Earthdata dependency for a credential-free source (CHIRPS, IMD) | ADR 0004 | P1-12 |
| Vercel Python cold-start time, undocumented anywhere | ADR 0008 | P4-12 |
| Final consumer brand, cleared against official registries | ADR 0009 | P7-05 |

**Two manual items:**

- The project board's Status column options cannot be set from the CLI; they need renaming once by hand
  to Backlog → Ready → In progress → In review → Done.
- The 22 MB blob in git history, if it is judged worth a rewrite.

**One memory note:** `earthaccess.open()` held **1.1 GB RSS** while streaming 20 granules at a time. The
P1 ingestion job will do this at far larger scale on a machine with ~3 GB free, so batch size needs
watching.

---

## 8. Schedule

Phase 0 was budgeted at 9.5 days and ran in roughly one working day of elapsed time, because the research
was parallelised across agents. That is not a repeatable rate: Phase 1's work is sequential ingestion and
validation that cannot be fanned out the same way.

The plan now stands at **69 tasks, 128.5 days against 130 available** — 1.5 days of buffer. Phase 0's
additions (two P1 tasks for the boundary and credential-free questions) were paid for by cutting
threshold operations from Phase 2, on the grounds that the median Indian district is about one MERRA-2
grid cell, so "days above 40 °C in district X" is not a number this data can honestly support.

---

## 9. The judgement that matters

Phase 0's value was not the code. It was discovering, in week one rather than month three, that:

- the product's primary data source had stopped producing 440 days earlier;
- its intended name carried legal exposure;
- its licensing hinged on a file nobody had opened;
- and its planner could not do the job on the hardware available.

Each of those would have been found eventually. Found in Phase 3, with ingestion, analysis and UI already
built on top, the first alone would have cost weeks of rework.

The gate failing is the system working.
