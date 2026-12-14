# 8. Hosting, and the commercial posture it forces

- **Status:** Accepted — **Option A, non-commercial v1**
- **Date:** 2026-12-14
- **Phase:** D-HOST, D-LLM-PROD
- **Evidence:** [Phase 0 research findings §6](../research/phase0-findings.md)

## Context

The brief was "free tiers only". A stack exists that genuinely fits and meets the 60-second requirement:

- React static site on **Vercel Hobby**
- FastAPI on the same Vercel project, Python runtime: **2 GB RAM, 1 vCPU, 300 s max duration, no sleep**
- Per-district statistics as **Parquet read with DuckDB**, committed into the function bundle (500 MB cap)
- Nightly ingestion as a **GitHub Actions cron in a public repo** — standard runners are free and unmetered

Every alternative examined is worse for this shape of app: Render Free sleeps after 15 minutes and takes
about a minute to wake, which alone consumes the whole answer budget; Hugging Face Spaces no longer offers
free Docker or Gradio hosting; Deta is gone.

But the Vercel Hobby terms of service, §4, say:

> *"You shall only use the Services under a Hobby plan for your personal or non-commercial use."*

The PRD's business model — Pro at $15–25/month, Team/API tiers, enterprise contracts — is **incompatible
with that**. This is not a limit we can engineer around; it is a term of use.

## The decision required

**Option A — non-commercial for v1.** Stay on free tiers. Ship a free public tool, build the benchmark
and the credibility, and defer revenue entirely. Revisit when there is evidence anyone will pay.

**Option B — commercial from the start.** Move to Vercel Pro ($20/user/month), or to Railway Hobby
($5/month) or Fly.io `shared-cpu-1x` 512 MB ($3.69/month), both always-on. Cloudflare R2 and GitHub
Actions stay free either way.

**Decided: Option A.** It matches the stated budget, and the feasibility report already put revenue
6–12 months away through a slow, relationship-driven segment. Paying for hosting before there is any
evidence of willingness to pay would be spending to preserve an option we cannot yet exercise.

The non-commercial constraint is therefore a real constraint on v1, not a formality, and is stated
plainly in the README rather than left implicit. Going commercial later means moving off Vercel Hobby
(Fly.io at $3.69/month or Railway at $5/month are the cheapest always-on options) — a contained change,
because nothing in the application depends on Vercel specifically.

## Constraints that apply either way

- **The repo must live under a personal GitHub account.** Vercel Hobby cannot connect to an
  organisation-owned repo, and migrating later is painful.
- **The backend must stay I/O-bound.** The binding allowance is 4 CPU-hours/month of Active CPU, and a
  paused Hobby team *does not resume on its own*. Read pre-computed Parquet; never process raw satellite
  files at request time.
- **The ingestion workflow must commit its output back to the repo.** Scheduled Actions in a public repo
  are auto-disabled after 60 days of no repository activity, and committing resets that clock. Schedule
  off the hour (e.g. `37 4 * * *`) and make the job idempotent with a multi-day backfill window — queued
  cron runs may be dropped, so a plain "fetch yesterday" job will silently develop gaps.
- **If Parquet ever moves to Cloudflare R2** (10 GB free, zero egress), a custom domain is required before
  public launch: the `r2.dev` URL is rate-limited and documented as development-only.

## D-LLM-PROD is resolved by this

**Ollama cannot run on any free tier** — Render Free gives 512 MB with no persistent disk, Railway Free
0.5 GB and sleeps, Fly's 1 GB machine costs more than the allowance, HF Spaces needs PRO. **Ollama Cloud
explicitly does not support structured outputs.**

So production uses **the deterministic rule-based parser**, with the local model as a development and
demo tool only. If the rule parser's coverage proves too narrow, the fallback is a hosted LLM API that
supports JSON Schema — a paid dependency, which folds back into the Option A/B choice above.

This raises the priority of the rule-based parser (P3-03) from "optimisation" to "the production path",
and it means the parser must cover the full ~780-district gazetteer, not a sample.

## Consequences

- **Unverified:** Vercel's Python cold-start time is documented nowhere. Measure it early in P4 — deploy
  a trivial endpoint, leave it idle 30+ minutes, time the first request. If it exceeds ~5 s, the
  architecture needs reconsidering.
- Under Option A, the PRD's pricing section becomes aspirational rather than planned, and the plan's
  revenue-dependent risk items (R10) change shape.
