# 35. Cold starts: say so, queue the question, retry idempotently

- **Status:** Accepted
- **Date:** 2026-12-18
- **Phase:** P4-12
- **Builds on:** [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0031](0031-api-job-model-and-the-one-door-into-the-agent.md), [ADR 0034](0034-quotas-rate-limits-and-the-free-tier-ceiling.md)

## Context

The API runs on a free serverless tier (ADR 0008). After a quiet spell the first request pays for a
cold start: a fresh process, imports, and on staging a Neon database waking from scale-to-zero. P4-01
measured ~3.6 s for a fresh local process's first job; Vercel's own cold start is still unmeasured
(ADR 0008's open item, measured once P4-13 deploys). Either way, a user staring at a spinner for
several seconds with no explanation will assume the product is broken.

## Decisions

**Measure, then say so.** On load the web app pings `/api/health`, which loads no LangGraph,
engine or database (ADR 0031, tested in a fresh interpreter). If it hasn't answered within 1.5 s the
app shows *"Waking up the server… free hosting sleeps when nobody is using it; the first request can
take up to a minute."* The banner comes from a measurement, not a guess, and disappears the moment the
server answers.

**Retry through start-up failures, then stop.** Network errors and gateway 502/504s while a function
starts are retried with exponential backoff (1 s → 8 s cap) for up to two minutes. After that the
app says *"The server isn't answering"* and offers a retry and the status page — never an endless
spinner.

**Queue, don't block.** A question typed while the server wakes is shown as *"Queued — it will be sent
as soon as the server is awake"* and sent the moment the health check succeeds.

**Retries are idempotent, so a retry never costs a second answer.** A gateway can time out *after*
the function created the job. A blind retry would then create a duplicate, run the question twice and
charge the user's quota twice (ADR 0034). Each submission therefore carries a client-generated
`client_request_id`. The server returns the existing job for a repeated key (same owner, same
question), refuses a reused key with a different question (409), and a unique index settles two racing
copies. Only *transient* failures are retried: a network error, 502, 504, or a 503 that is not
`at_capacity`. A 500 (the server ran and failed), a 429 (a limit) and `at_capacity` (the server is up
and has said no) are definite answers, and retrying them would just be hammering.

**A public status page.** `/status` shows whether the service is up, how long it took to answer,
when the process started (*"just woke up"* after a cold start), whether the data store is present,
and each dataset's freshness exactly as the monitor last recorded it (P1-09), including STALE.
`unknown` is shown as a problem, never as fine. `/api/status` reads two small JSON files and never
touches the database, so it answers while the database sleeps (tested with an unreachable
database URL).

## Consequences

- At the time of writing the status page truthfully shows **rainfall STALE** (store ends 2026-12-14,
  3 days behind, past the 72 h alert) and temperature LAGGING. The nightly update task had not yet
  run once (its first run is scheduled for 2026-12-19 03:00). It is reported to the owner, not hidden.
- Real Vercel cold-start timings, and whether two minutes of retries is the right ceiling, are measured
  on the deployed preview (P4-13) and recorded in its ADR.
