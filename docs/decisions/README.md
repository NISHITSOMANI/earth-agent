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
| [0023](0023-deterministic-parser.md) | The deterministic parser is the production planner, and two wire-format gaps it surfaces | Accepted | 100% on a 400-question synthetic held-out set; all 14 gold answerable items round-trip exactly, all 8 refusal items behave as scoped. Confirms ADR 0008's choice: the model is never in the production path at all, so its 50% accuracy (ADR 0007) is moot there. |
| [0024](0024-refusal-engine-v1.md) | Refusal engine v1: clarify is not refuse, and terrain is a caveat not a refusal | Accepted | Each rule returns a reason code, a message and a suggested alternative. Adversarial review found a latency-check bug that would have silently let a too-recent rainfall query past the refusal engine — fixed and pinned before commit. |
| [0025](0025-answer-composer.md) | Answer composer: templates, a traced-facts boundary, and what "no number" means twice | Accepted | Every number passes through one `_record` choke point into `Answer.facts`. All 12 non-stale gold answerable items match `golden_v0.json` exactly; G14 correctly produces a no-number `baseline_incomplete` outcome. Adversarial review found a self-contradictory anomaly sentence from independently-rounded numbers — fixed before commit. |
| [0026](0026-number-guard.md) | The number guard: mechanical enforcement of ADR 0010's one rule | Accepted | Re-derives every number-shaped substring of composed prose and fails the answer if any isn't traceable to `Answer.facts`. Adversarial review found and closed three real Unicode-based bypasses (superscript/circled digits, zero-width-space and bidi-override characters) — none hypothetical, all pinned by regression tests. |
| [0027](0027-cli-and-gold-eval-harness.md) | The CLI, and a harness that grades the whole pipeline from English | Accepted | One command runs every gold question end to end — parse, refuse/allow, compose, guard — and reports accuracy and refusal metrics honestly (not fudged to 100% on a single verified value). Adversarial review found a mis-keyed anomaly accuracy check that would have silently corrupted the one real accuracy statistic once P5-01 lands — fixed before commit. |
| [0028](0028-latency-profiling.md) | Latency profiling: the exit-gate target is already met, by a wide margin | Accepted | p95 ~0.5–0.7s against a 90s budget (~100x+ margin), because the production path never calls a model or the network — it's a rule-based parser, refusal engine, template composer and number guard throughout. |
| [0029](0029-langgraph-orchestration.md) | LangGraph orchestration: the clarify interrupt, built — repair left structural | Accepted | A real ambiguous-district clarify-then-resume round-trips across two independently-opened `SqliteSaver`s on the same file, simulating separate processes. Adversarial review found and closed two real gaps: `Command(resume=True)` accepting `bool` as `int` and silently landing on the wrong candidate, and an unhandled `KeyError` resuming a never-started thread — plus hand-built a working LangGraph-import bypass that defeated both existing layering tests, closed with a runtime `sys.modules` sweep, not just a static check. |
| [0030](0030-transient-read-retry-and-the-nightly-update-job.md) | Transient read retry on per-granule reads, and the nightly update job | Accepted | Setting up the nightly `tools/update.py` job hit a real, live GES DISC 502 outage. Found that `_with_retry` covered CMR search/open/login but not the per-granule byte read itself, so a few seconds of DAAC trouble at the wrong moment could mark a genuinely available day missing until the next run. Added a tightly-bounded retry for 5xx/connection errors only — not for a 404 or a programming error — confirmed against the live outage. |
| [0031](0031-api-job-model-and-the-one-door-into-the-agent.md) | The API job model, and the one door into the agent | Accepted | The API reaches the agent only through `earth_agent.agent.service`, which loads LangGraph on the first job, never at import. A test proves the API's answer equals `compose()` field for field. Found that CI had been red on every push since 2026-12-15 (34 runs); fixed first, in its own commit. |
| [0032](0032-authentication-self-built-password-and-server-sessions.md) | Authentication: self-built email + password, server-side sessions | Accepted (owner's choice) | Resolves D-AUTH. argon2id (~0.1 s/login), session tokens stored only as SHA-256, HttpOnly Lax cookie plus content-type and Origin guards. Supabase Auth ruled out because free projects pause after 7 days. No password reset in v1, stated plainly. |
| [0033](0033-answer-storage-is-a-record-not-a-recomputation.md) | Answer storage is a record, not a recomputation | Accepted | Jobs move to the database so a serverless submit and poll can land on different instances (tested across two app instances). One row per turn holds the question, the exact result the client saw, code and dataset versions, and step timings. Refusals are stored too. |
| [0034](0034-quotas-rate-limits-and-the-free-tier-ceiling.md) | Quotas, rate limits and the free-tier ceiling, counted in the database | Accepted | The 21st answer in a month is blocked with a clear message; refusals never count; in-flight jobs do, so parallel submissions cannot overshoot. Rate-limit keys are HMACs, never raw IPs or emails. Ceiling sized against Vercel's 4 CPU-hours. Neon's compute hours are spent by wall-clock wake time, which the job ceiling does not bound; flagged for P5-06. |
| [0035](0035-cold-starts-show-queue-and-retry-idempotently.md) | Cold starts: say so, queue the question, retry idempotently | Accepted | A measured "waking up" banner, a queue for questions typed meanwhile, and backoff retries that stop after two minutes. Retries carry an idempotency key, because a gateway timeout after the job was created would otherwise charge the quota twice. The status page shows rainfall STALE today, because the nightly job has never run. |
| [0036](0036-deploying-to-vercel-the-real-limit-and-a-store-mirror.md) | Deploying to Vercel: the real 225 MB limit, and a store mirror on GitHub Releases | Accepted (store host: owner's choice) | **Amends 0008.** The enforced function limit is 225 MB, not 500 MB. pyarrow and numpy were taken off the serving path (identical values checked on every file), and the 137 MB store is fetched on demand from a release, SHA-256 verified. Measured on the preview: 3.5 s cold start, G01 1333.26 mm in 2.7 s. |
| [0037](0037-local-model-rewrites-unreadable-questions-user-confirms.md) | A local model rewords questions the rules cannot read, and the user confirms | Accepted (owner's choice: local model, always confirm) | Rules first; only wording failures are sent; the rewrite goes back through the same parser, may not contain a number the user did not write, and is computed only after the user says yes. Off unless `EARTH_AGENT_REWRITE_MODEL` is set, so never on Vercel. |
| [0038](0038-ai-written-report-app-fills-every-number.md) | A local model plans and writes a report around the answer; the app fills in every number | Accepted (owner's choice: app fills numbers, current small model) | The model picks extra analyses from a fixed menu and writes with placeholders it never sees the values of; the app computes each through `compose()`, drops any sentence with a digit, an unknown slot or a judgement word, fills the slots and runs the number guard. Off unless `EARTH_AGENT_REPORT_MODEL` is set, so never on Vercel. |
| [0039](0039-comparing-periods-and-periods-not-over-yet.md) | Comparing two periods; refusing comparisons the rules cannot read; offering the days so far | Accepted | "X compared to Y" splits at the marker: a normal → anomaly, a period → both computed and the gap stated, anything else → `comparison_not_understood`, never answered without it. A period not over yet → `period_not_complete` with a one-click question for the days so far, checked to parse back to the same request. |
| [0040](0040-web-design-system-v2.md) | Web design system v2: violet, custom components, separate account pages | Accepted (owner's request) | Violet brand (#6d28d9, AA everywhere), charts re-validated in violet, custom WAI-ARIA dropdown and select, separate /login, /signup and /logout pages, self-hosted Inter. |
| [0041](0041-model-server-on-oracle-always-free.md) | The online model runs on our own Oracle Cloud "Always Free" server | Accepted (owner's choice) | Ollama on an Ampere A1, behind Caddy: HTTPS via sslip.io, only /api/chat and /api/tags, only with the bearer token. The app never sends the token over plain HTTP. Vercel maxDuration 300 s. Setup and checks in deploy/model-server/. |
| [0042](0042-free-hosted-models-gemini-then-groq.md) | Online, the AI steps use the free Gemini and Groq tiers in turn | Accepted (owner's choice; amends 0041) | One JSON-in/JSON-out interface over OpenAI-compatible APIs and Ollama; a chain tries `EARTH_AGENT_LLM_ORDER` (default gemini, groq, ollama), rests a backend for 10 minutes after a 429, and ends in the plain answer. No card needed; questions go to Google and Groq. |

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
| Vercel Python cold-start time, undocumented anywhere (client-side handling built, ADR 0035) | 0008, 0035 | the P4-13 preview |
| The rainfall store holds 2012-2026 only, although the ingest ledger counts 10,537 days since 1998 - anomaly questions with pre-2012 baselines (G14) answer "cannot answer" | found in P4 | before G4 |
| The nightly update task had never run as of 2026-12-18 (first run 2026-12-19 03:00); rainfall is STALE until it does | 0030 | now |
| Final consumer brand, cleared properly | 0009 | P7-05 |
| RAG scope: how large the NASA documentation corpus really is, and whether 5–8 days is realistic | 0010 | before v1.1 |

## Writing one

Context, the decision, alternatives considered, and consequences — **including the bad ones**. Anything
not verified against a primary source is marked `[unverified]` so nobody later mistakes a plausible
assumption for a checked fact.
