# 36. Deploying to Vercel: the real 225 MB limit, and a store mirror on GitHub Releases

- **Status:** Accepted — store hosting chosen by the owner on 2026-12-18
- **Date:** 2026-12-18
- **Phase:** P4-13 (and P4-05's "deploys to the free host")
- **Amends:** [ADR 0008](0008-hosting-and-commercial-posture.md) — its bundle assumption was wrong
- **Builds on:** [ADR 0012](0012-boundary-licence-and-what-may-be-published.md), [ADR 0031](0031-api-job-model-and-the-one-door-into-the-agent.md), [ADR 0033](0033-answer-storage-is-a-record-not-a-recomputation.md)

## What ADR 0008 assumed, and what deploying found

ADR 0008 planned to commit the per-district Parquet "into the function bundle (500 MB cap)". Vercel's
changelog does announce a 500 MB Python limit. The first real deploy of this Hobby project failed with:

> Total bundle size (379.21 MB) exceeds the maximum function size (225 MB) even after optimizing
> dependencies.

**The enforced limit is 225 MB.** Even before that, a measurement of the real Linux (manylinux,
CPython 3.12) wheels had put the function at ~522 MB: 383 MB of packages plus the 137 MB store.

## Decisions

**1. Ship no package the request path doesn't load.** pyarrow (171 MB unzipped on Linux) was used on
the serving path for two reads only: the provenance JSON in each Parquet footer, and the weights table.
DuckDB, already the engine's reader, now does both. It was checked against pyarrow on every file of
the real store first: identical metadata in all 160 files, identical weights for all 736 districts of
both products, and the golden suite unchanged. numpy (53 MB) was loaded only because `data/store.py`
imported it at module level for its write functions, so it is now imported lazily. Answering a
question loads neither (pinned by a test in a fresh interpreter). pandas and shapely were never
needed. The function no longer ships any of the four.

**2. The store lives outside the function, in a mirror read on demand.** With packages trimmed the
function is well under 225 MB, but the 137 MB store still can't fit. Options put to the owner: GitHub
Releases, Vercel Blob, Cloudflare R2, or pause. **Chosen: GitHub Releases**, a `store` pre-release on
this public repo, published by `tools/publish_store.py` (162 files, 142.5 MB). It contains only
per-district statistics, day provenance, weights (an id and a number each) and freshness reports.
**No boundary geometry**, per ADR 0012.

`earth_agent.data.mirror` reads it. A `manifest.json` lists every file with its size and SHA-256. The
first time the engine needs a file it is downloaded, **verified against the manifest**, and written
atomically into `/tmp` (the only writable directory on the host). Every later read is an ordinary local
file read, so the engine is unchanged: same bytes, same numbers. The manifest is re-read hourly, a file
whose hash changed (the current year grows nightly) is fetched again, and a file met mid-publish
triggers one manifest re-read. The publisher uploads data first and the manifest last, and uploads only
changed files. With no `EARTH_AGENT_STORE_URL` the mirror is a no-op, so development, CI and ingestion
are unaffected.

**Proved, not assumed:** five gold questions answered from an *empty* data directory through the mirror
equal the local answers field for field, including prose, facts, every chart point, DOI, cut-off, and
G14's "cannot answer" (`tests/test_mirror.py`).

**3. Deployment shape.** `api/index.py` is the function, `frontend/dist` is static, and the region is
`bom1` (Mumbai, where the users and the questions are). The project is **not** connected to the GitHub
repo, so pushes don't deploy; previews are deployed deliberately with `--target=preview` and protected
by Vercel Authentication (an anonymous request gets a 302 to Vercel's login, checked).
`pyproject.toml` is *not* uploaded: when present, Vercel installs its three base dependencies instead
of `requirements.txt`, and the function failed with "No module named 'fastapi'". Found on the second
deploy.

## Measured on the deployed preview (2026-12-18, bom1)

| | |
|---|---|
| Cold start, first `/api/health` | **3.5 s** (ADR 0008's open question; under its ~5 s threshold) |
| Warm `/api/health` | 0.4 s |
| `/api/status` on a fresh instance (manifest + two freshness files from GitHub) | 2.4 s |
| G01 Surat, first answer on the instance | 2.7 s, **1333.26 mm** (the independently verified value) |
| G03 Latur anomaly (11 yearly files fetched) | 3.7 s |
| Refusals (R01, R02) | 0.2 s |
| Notebook download | 0.2 s; embeds the 1333.26 shown |

Release downloads from **this development machine** take ~21 s per file: `release-assets.githubusercontent.com`
takes ~21 s to *connect* while github.com connects in 0.06 s. That is a local network problem, not the
mirror: from Vercel the same downloads take a fraction of a second. The publisher keeps a local record of
what it published so the nightly run doesn't depend on reading the manifest back over that slow path.

## Still open

- ~~**Durable shared state needs Neon.**~~ **Done 2026-12-18.** The first preview ran on SQLite in one
  instance's `/tmp`, and a session was lost when an instance recycled. With Neon (pooled endpoint,
  ap-southeast-1) as both the database and the LangGraph checkpointer, and the function moved to `sin1`
  to sit beside it, the same check passes after a 5-minute wait: the session holds, the quota holds,
  and a clarification paused before the wait resumes after it. Neon cold start 3.8 s, G01 in 4.1 s,
  G03 (11 yearly files fetched cold) in 9.6 s.
- **The nightly job must also publish**, or the deployed data freezes at the last manual publish. That
  means `tools/update.py` then `tools/publish_store.py --apply`, a change to the owner's scheduled task.
  Done 2026-12-18 with the owner's approval: `EarthAgentNightlyUpdate` runs the publish after the
  update whether or not the update succeeded. That is safe because a failed update leaves the store
  exactly as consistent as before, and the publish uploads only files whose hash changed. It also
  means one failing product does not freeze the other. Both steps write to the same nightly log.
- The release makes the derived statistics publicly downloadable. That was intended, and fits a
  provenance-first product, but it is now true.
