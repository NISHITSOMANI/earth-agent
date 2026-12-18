# 0030 — Transient read retry on per-granule reads, and the nightly update job

## Context

Phase 1's historical backfill of `GPM_3IMERGDL` (1998–2026, 348 month-files) finished cleanly.
Setting up `tools/update.py` as the ongoing nightly incremental job (P1-10 built it; nothing had
run it against live, current-day data yet), a manual test run surfaced a real failure:

```
2026-12   0/18 days  all reads failed  0.0s/day  1 min elapsed
```

Two days genuinely new on CMR (2026-12-15, 2026-12-16) were not ingested. Direct reproduction
traced it to `data.gesdisc.earthdata.nasa.gov` returning `502 Bad Gateway` on the byte-range read
— confirmed as a live, ongoing DAAC-side outage, not a code bug, by reproducing the same 502 on an
already-ingested 2020 granule that had read cleanly during the backfill hours earlier.

## The gap

`_with_retry()` (built in Phase 1 after an earlier backfill crash on a CMR 502) wraps
`earthaccess.search_data`, `earthaccess.open`, and `earthaccess.login`. It does not wrap the
actual per-granule byte-range read inside `_read_one` — that function catches every exception and
returns `None` immediately, by design, so one bad granule cannot abort a 10,000-granule backfill.

That design is correct for a backfill (the next run retries a missing day regardless). It is a
problem for the nightly job specifically: a `502` lasting a few seconds, landing at the exact
moment a scheduled run executes, marks today's genuinely-available day as missing until tomorrow
night — and in the meantime `assess_freshness()` correctly, but needlessly, reports `STALE`.

`_with_retry`'s own catch clause (`RuntimeError, OSError, TimeoutError`) would not have caught this
regardless: `aiohttp.ClientResponseError` (the exception an HTTP error status actually raises)
is not a subclass of any of those.

## Decision

Add a second, tighter retry inside `_read_one` itself:

- Retries `aiohttp.ClientResponseError` with status in `{429, 500, 502, 503, 504}`, plus
  `aiohttp.ClientConnectionError`, `OSError`, `TimeoutError`.
- Does **not** retry a 404/403 (the granule is genuinely absent or forbidden — retrying wastes the
  batch's timeout budget for an answer that will not change) or a programming error such as
  `KeyError`/`TypeError` (retrying would hide a real bug for three attempts before failing anyway).
- Three attempts, exponential backoff capped at 10s — short enough that even a full exhaustion
  still fits inside `_read_batch`'s outer 600s timeout per handle.
- Still returns `None`, never raises, after retries are exhausted: the day stays out of the
  ledger and the next scheduled run tries again, exactly as before this change.

This does not fix every outage — the GES DISC 502 that triggered this was still ongoing several
minutes later, confirmed independently with a second manual probe. A short retry cannot ride out a
sustained DAAC-side incident; it only removes the cases where a scheduled job's bad luck is a
single blip rather than a real event.

## Consequences

- The nightly update job is now resilient to the same class of transient failure the backfill
  already was, closing an asymmetry that existed only because nothing had exercised the nightly
  path against a real failure before this.
- `STALE`/`LAGGING` alerts remain honest: they still fire for a genuine, sustained outage (as they
  correctly did during this test), and are not suppressed by retrying forever — three attempts,
  then give up and let the next scheduled run or a human notice.
- No change to backfill behavior: `_read_one` is shared by both paths, and the retry adds at most
  ~16s per already-rare transient failure, immaterial next to a 23-hour backfill.
