# Architecture decision records

Every choice that would be expensive to reverse, with the reasoning that produced it and the evidence
that confirmed or corrected it. A reversed decision is marked **Superseded by NNNN** rather than edited
away, so the trail survives. See [ADR 0001](0001-use-architecture-decision-records.md).

## Status after Phase 0

Phase 0 existed to replace assumptions with measurements before Phase 1 was built on them. Of the nine
decisions below, **four were confirmed by direct measurement, two were changed outright by what the
research found, and one failed its own acceptance gate** — which is the gate working, not the plan
failing.

| # | Decision | Status | What Phase 0 did to it |
|---|---|---|---|
| [0001](0001-use-architecture-decision-records.md) | Keep decision records | Accepted | — |
| [0002](0002-target-python-3-12.md) | Target Python 3.12 | **Confirmed** | `earthaccess 1.0.0` really does require ≥3.12. The machine's default 3.11.9 cannot install it. |
| [0003](0003-llm-plans-code-computes.md) | The model plans, tested code computes | **Strengthened** | Superseded the PRD's sandboxed code execution. The benchmark then showed the model scoring 50% on a *translation* task — far below what trusting it with analysis code would need. |
| [0004](0004-earthdata-credentials.md) | One machine account; users never touch it | **Confirmed, and extended** | Login worked first time. Downloads then failed until a DAAC application was authorised **by hand in a browser** — a step that cannot be automated and that the ingestion account will also need. |
| [0005](0005-imerg-late-run-as-backbone.md) | IMERG Late is the backbone, Final is opt-in | **Forced by discovery** | IMERG Final stopped on 2025-09-30, a 440-day gap, with no V08 in CMR. The product as originally designed could not have answered anything recent. |
| [0006](0006-boundary-source-and-district-key.md) | Boundary source, surrogate key, honest refusals | **Verified against the file** | Parsed rather than trusted: `(state_lgd, dist_lgd)` really is non-unique (Muzaffarabad/Mirpur both `(1,0)`), Ladakh holds 2 districts not 7, Rajasthan 50 not 41. |
| [0007](0007-planner-model-and-decoding.md) | `qwen3.5:2b` under Apache 2.0, native schema decoding | **Measured; model gate failed** | 11/22 (50%) exact match, 28.5 s median. Below G0's ≥80% bar and half the latency budget. The licence finding stands: the better-scoring alternative is non-commercial. |
| [0008](0008-hosting-and-commercial-posture.md) | Non-commercial v1 on free tiers; deterministic parser in production | Accepted | Independently confirmed by 0007: no free tier can host a model, and the model is not good enough anyway. |
| [0009](0009-project-naming.md) | `earth-agent` as the working name | Accepted | Every distinctive candidate was contested. Real brand clearance deferred to P7-05, with an attorney. |
| [0010](0010-langgraph-orchestration-and-deferred-rag.md) | LangGraph in Phase 3; RAG deferred to v1.1 | Accepted | Adopted where each earns its place, and bounded: **no number may pass through a model, chain, graph node or retrieval**. |
| [0011](0011-district-currency-and-the-four-refusals.md) | District currency: four kinds of refusal | **Amends 0006** | Enumerated every post-2023 district change against LGD's own list. Found that Delhi — 11 districts, reorganised into 13 — was being answered for, and that Ladakh has **eight** districts, not seven. |
| [0012](0012-boundary-licence-and-what-may-be-published.md) | Boundary licence, and the three meanings of "publish" | **Amends 0006** | Survey of India does publish free district boundaries, but coarser and no more current, and commercial use is unconfirmed. Statistics are not maps: only the map is regulated. |
| [0013](0013-climatology-baseline.md) | Climatology baseline 2001–2020, plus requested windows | Accepted | Resolves D-BASE. The gold questions ask for *trailing* windows ("the 10-year average"), so a single fixed normal was never going to be enough — both kinds are first-class. |
| [0014](0014-credential-free-alternative-evaluated-and-rejected.md) | CHIRPS and IMD evaluated; Earthdata dependency stays | Accepted | CHIRPS daily is IMERG Late redistributed, by CHC's own README — ruled out before any agreement statistic matters. IMD has no current-year file and reproduces the Leh problem. |
| [0015](0015-giovanni-cross-check-of-the-ground-truth.md) | Giovanni cross-check: 3 of 4 numbers | Accepted, gate open | Our polygon mean reproduces the gold value exactly; cos-weighting and the polygon/bbox gap are both measured. Harmony's independent averaging service could not be reached — open, not failed. |
| [0016](0016-production-query-spec.md) | The production query spec; three kinds of baseline | Accepted | **Resolves 0013's deferred tension.** `reference` and `explicit` baselines may overlap the query (flagged); `trailing` ends the year before by definition. The planner's wire format keeps the strict rule, because an overlap from the model is the error 0007 measured. |
| [0017](0017-region-resolution-never-guesses.md) | Region resolution: exact or ask; a state is answered whole or not at all | Accepted | Only spelling resolves; similarity only suggests. A state resolves only if every district inside it does. Adversarial review found three real guessing paths — a merged UT reachable by a former component's name, former district names reused elsewhere, and a non-Latin word silently dropped by normalisation — each closed before commit. |
| [0018](0018-analysis-and-anomaly-engine.md) | The analysis and anomaly engine | Accepted | A state's daily value is the weighted mean of its districts; an anomaly compares the natural per-variable aggregate over the same calendar window, not the daily climatology. Adversarial review found two real bugs — a completeness check blind to partial grid-cell weight, and a percentile formula that broke its own documented bound — both fixed and pinned by a new `tests/test_anomaly.py` before commit. |
| [0019](0019-the-verifier.md) | The verifier: scoped to the daily series, reject vs caveat, confidence as resolution | Accepted | Bounds/fill checks run on daily values only, never an aggregate. Confidence measures resolution and sample size, not the product's provisional tier (that's a caveat). Adversarial review found five real defects — most seriously, a baseline window's own days were never checked, so a corrupted baseline year was silently averaged into an anomaly's normal — all fixed and pinned before commit. |
| [0020](0020-provenance-and-citations.md) | Provenance and citation builder: CMR-validated, store-consistent, store-cut-off | Accepted | All three products' citations checked live against CMR — exact match, committed with the raw responses. Cut-off date is the store's own latest day, not the query's end date. Adversarial review found four real defects, most notably that the real M2SDNXSLV title's own underscores would break LaTeX compilation unescaped — all fixed and pinned before commit. |
| [0021](0021-notebook-and-script-export.md) | Notebook and script export: re-run the same code, check honestly, never reimplement | Accepted | Exported code calls the same engine functions the product calls, never a reimplementation. A mismatch on rerun is reported, not hidden or hard-asserted. Found and fixed before commit: embedding a region name in a hand-wrapped `r'''...'''` literal let a crafted name break out and inject arbitrary Python — now embedded via `repr()`, correct for any string. |
| [0022](0022-golden-regression-runner.md) | Golden-test suite: regression first, correctness where it exists, honest about the rest | Accepted | A golden entry is whatever the engine says today, value or refusal alike — nothing is skipped for lacking coverage yet. Lives outside `earth_agent.engine` on purpose, since it bridges the agent wire format and the engine. Adversarial review found five real defects, including a time series' entire answer being invisible to the regression check and a bug-hiding `except Exception` — all fixed and pinned before commit. |
| [0030](0030-transient-read-retry-and-the-nightly-update-job.md) | Transient read retry on per-granule reads, and the nightly update job | Accepted | Setting up the nightly `tools/update.py` job hit a real, live GES DISC 502 outage. Found that `_with_retry` covered CMR search/open/login but not the per-granule byte read itself, so a few seconds of DAAC trouble at the wrong moment could mark a genuinely available day missing until the next run. Added a tightly-bounded retry for 5xx/connection errors only — not for a 404 or a programming error — confirmed against the live outage. |

*(ADRs 0023–0029, covering Phase 3's agent layer, exist as files but are not yet indexed here — added
by concurrent work in progress; not backfilled by this entry to avoid conflicting with it.)*

## The two that changed the product

**0005 — IMERG Final stopped producing.** The PRD, the feasibility report and the original plan all
treated Final as the citation-grade path at ~3.5 months latency. It had in fact ended 440 days earlier.
The obvious repair — Final for old dates, Late for new — was rejected because every multi-year query
crosses that boundary and would silently mix runs inside one chart series.

**0007 — the local model is not good enough, and cannot be hosted anyway.** It failed on exactly the
fields the earlier bake-off had forgotten to grade: `operation` and `baseline`, 9 of 18 field errors
between them. Both are mechanical rules a parser applies correctly every time.

## The boundary that governs the architecture

[ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md) states the rule every later decision has to
respect:

> **No number reaching a user may pass through a language model, a chain, a graph node, or a retrieval.**

Frameworks sit *around* the numeric core, never inside it. LangGraph orchestrates clarification and
repair cycles; RAG will ground explanatory prose in NASA's own documentation. Neither touches a
computed value. The measurement behind that rule is in
[ADR 0007](0007-planner-model-and-decoding.md): the planner model scored 50%, failing almost entirely
on arithmetic and keyword matching.

## What is still open

| Question | Where | Needed by |
|---|---|---|
| Written answer from Survey of India on commercial redistribution of OVSF/1M/7 | 0012 | before the map feature, and before any commercial posture |
| A hand download of SoI's OVSF/1M/7 (free, but captcha-gated, so a person must click it) | 0012 | geometry cross-check |
| Inter-state boundary alterations — the Assam–Arunachal agreement of 2023-04-20 is not enumerated | 0011 | unscheduled |
| Whether to drop the Earthdata dependency for a credential-free source (CHIRPS, IMD) | 0004 | P1-12 |
| Vercel Python cold-start time, undocumented anywhere | 0008 | P4-12 |
| Final consumer brand, cleared properly | 0009 | P7-05 |
| RAG scope: how large the NASA documentation corpus really is, and whether 5–8 days is realistic | 0010 | before v1.1 |

## Writing one

Context, the decision, alternatives considered, and consequences — **including the bad ones**. Anything
not verified against a primary source is marked `[unverified]` so nobody later mistakes a plausible
assumption for a checked fact.
