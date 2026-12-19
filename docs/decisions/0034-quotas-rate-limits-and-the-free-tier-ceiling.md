# 34. Quotas, rate limits and the free-tier ceiling — counted in the database

- **Status:** Accepted. **Amended by [ADR 0044](0044-unlimited-answers-for-every-user.md):** the monthly quota is now unlimited by default; the rate limits and the global ceiling stand
- **Date:** 2026-12-18
- **Phase:** P4-03
- **Builds on:** [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0032](0032-authentication-self-built-password-and-server-sessions.md),
  [ADR 0033](0033-answer-storage-is-a-record-not-a-recomputation.md)

## Context

U5 promises a free account 20 answers a month, enforced. The plan adds rate limits and "a global
spend/usage ceiling". There is no spend to cap — v1 runs entirely on free tiers (ADR 0008) — so the
ceiling's real job is protecting those tiers. A Vercel Hobby team that exceeds its allowance is
paused and **does not resume on its own**.

## Decisions

**Three limits, each protecting something different.**

| Limit | Protects | Default | Response |
|---|---|---|---|
| Monthly quota (U5) | fairness | 20 *answered* turns per UTC calendar month | 429 `quota_exceeded`, `Retry-After` = seconds to the reset |
| Rate limits | the service from bursts and guessing | 6 submissions/min and 100/day per user; 10 failed logins per email and 30 per client per 15 min; 5 sign-ups per client per hour | 429 `rate_limited`, `Retry-After` |
| Global ceiling | the free tier itself | 400 jobs/day and 6,000/month across all users; 500 accounts | 503 `at_capacity`, `Retry-After: 3600` |

**Only an answer counts against the quota.** A refusal, a clarifying question or a "cannot answer
yet" gave the user no number, so it costs them nothing. Their message says so ("Refusals and
clarifying questions never count against it"). The quota is checked when a job is submitted and
when a clarification is resumed, since a resume can produce an answer. **Jobs still in flight count
as used**, so twenty parallel submissions cannot slip a 21st answer past a check made before any of
them finished (tested with a held runner). The free daily rate limit, not the quota, is what bounds
someone scripting refusals.

**Everything is counted in the database, never in memory.** On a serverless host each instance would
keep its own counter, and a limit that any instance can reset is not a limit. The quota is counted
from `answers` and `jobs`; rate limits from a small `rate_events` table pruned to the last day.

**No raw address or email is stored for rate limiting.** A key is an HMAC of the client address (or the
email, for login failures) under the server's secret key. A plain hash of an IPv4 address can be
reversed by enumerating the address space; an HMAC can't without the key. On staging and production
the key **must** be set explicitly, because a random per-instance key would give every serverless
instance its own counts. Settings validation refuses to start without it. Proxy headers
(`X-Real-IP`/`X-Forwarded-For`) are read only when `trust_proxy_headers` is on, i.e. behind Vercel,
which sets them. Anywhere else a client could forge them, so that is tested.

**A login lock-out applies even to the right password.** Once an email has 10 failures in 15 minutes,
further attempts are refused before the password is checked. Otherwise the lock-out would just be a
signal telling an attacker when to stop guessing.

**Checks run cheapest and most global first:** capacity, then rate, then quota. A service at capacity
says so before anyone is told they personally hit a limit.

## How the ceiling was sized — and what it does not cover

Vercel Hobby allows 4 CPU-hours (14,400 CPU-seconds) of Active CPU a month. ADR 0028 measured ~0.1–0.7 s
per warm answer, and P4-01 measured ~3.6 s for a cold process's first job. At a deliberately pessimistic
~1 CPU-second per job averaged over cold starts, 6,000 jobs is ~1.7 CPU-hours, under half the
allowance, which leaves headroom for polling, logins and health checks. 400/day stops one bad day
from using a month's budget.

**Not covered — Neon's compute hours.** Neon's free plan gives 100 CU-hours a month and scales to zero
after 5 minutes idle. That budget is spent by *how many hours the database is awake*, not by how many
jobs run. A trickle of requests across the whole day could keep it awake around the clock, and at
0.25 CU that is ~186 CU-hours a month, above the allowance, without ever reaching the job ceiling.
For a 20–50 person beta that's unlikely. P5-06's soak test should measure it rather than this ADR
guessing further.

## Consequences

- Every default is a setting (`EARTH_AGENT_API_*`), so the beta can be tuned without code changes.
- Rate-limit and quota blocks are audited (`rate.limited`, `quota.blocked`, `capacity.reached`), so
  the owner can see whether limits are biting real users.
- No paid tier exists to lift the quota (ADR 0008, non-commercial v1); `users.plan` is stored now so
  one can be added without a migration.
