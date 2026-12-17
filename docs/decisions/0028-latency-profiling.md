# 28. Latency profiling: the exit-gate target is already met, by a wide margin

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** P3-08
- **Builds on:** [ADR 0025](0025-answer-composer.md), [ADR 0027](0027-cli-and-gold-eval-harness.md)

## Context

The plan's exit criterion for P3-08 is median < 60 s, p95 < 90 s on the gold set, with hot
spots documented. That budget was set against ADR 0007's measurement of the LLM path (median
28.5 s, just to produce a `QuerySpec`, before any data is touched) - but ADR 0007/0008 already
decided the model is not in production's path at all. P3-03 through P3-07 built the real
production path - a rule-based parser, a refusal engine, a template composer, a number guard -
and none of it calls a model or the network. This task measures what that path actually costs.

## Measurement (honest, before touching anything)

`tools/eval_gold.py` (P3-07) was extended to time each gold item individually (`ItemGrade.elapsed_s`,
recorded by wrapping the existing `_grade_one` dispatcher, never by touching any grading function's
own logic - timing cannot change what an item is graded as). `run()` now reports median/p95/max
separately for the ALLOW/compose path (the one that reads real Parquet/DuckDB data) and the
REFUSE path (resolved from the spec/region layer alone, no store I/O), per the module's own new
docstring section - folding the two together would understate the data-reading path by diluting
it with the much faster refusal path, which never touches the store at all.

Full gold set (22 items, one process, `.venv/Scripts/python.exe tools/eval_gold.py`):

| | n | median | p95 | max |
|---|---|---|---|---|
| ALLOW/compose path | 14 | 0.05 s | 0.41-0.48 s | 0.41-0.48 s |
| REFUSE path | 8 | 0.00 s | 0.00 s | 0.00 s |

**The exit gate was already met before any optimization**, by roughly two orders of magnitude
(p95 0.48 s against a 90 s target). This is the honest headline finding of this task: the model
was the bottleneck ADR 0007/0008 measured, and removing it from the path (P3-03-P3-06) removed
the bottleneck along with it. There is no "optimize until it passes" story to tell here - the
work was done three tasks ago, by different means than latency tuning.

## Profiling (cProfile, three representative shapes, cold process each run)

A fresh Python process per question (no shared cache), `cProfile` on `decide()` + `compose()`:

| question shape | example | cold elapsed | top cost (as first measured - **see correction below**) |
|---|---|---|---|
| scalar, one district | G01 (Surat, total) | ~0.32-0.35 s | `ParquetSource.daily()` incl. first `duckdb.connect()` (~0.10 s) |
| state aggregate | G05 (Kerala, total) | ~0.58-0.68 s | `read_district_weights()` -> `pyarrow.parquet.read_table()` (~0.52-0.60 s - 85-90% of the whole request) |
| anomaly, 20-year trailing baseline | G14 (Cuttack, anomaly) | ~0.14-0.15 s | 21 `daily()` calls (query period + 20 baseline windows), ~0.09-0.12 s total, not dominant |

**This attribution was wrong, and adversarial review caught it - see "Found by adversarial
review" below for the corrected version.** The dominant cost on a process's first state-level
call is not the Parquet *read*; it is a one-time module import (`earth_agent.config` pulling in
`pydantic_settings`) triggered by `store_root()`, unrelated to this file's size or to caching.
The real, isolated `pyarrow.parquet.read_table()` call for this file takes under 2 ms. The
20-year-baseline anomaly path's 21 `daily()` calls were correctly found to not be a hot spot.

## Decision: cache `read_district_weights`'s resolved-path read, process-wide

`earth_agent.data.store.read_district_weights` resolves its `root` argument to a concrete path
and delegates to a private `@cache`d function (`_read_district_weights_cached`) keyed on that
resolved path - never on a bare `None` (see "Found by adversarial review": the first version of
this change cached on `(short_name, None)` directly, a latent bug closed before it was ever
reachable). This, and the two test modules it touches, are the only code changes this task
makes - no change to `analysis.py`, `anomaly.py`, or `verify.py`'s arithmetic, confirmed by
running the full golden-regression suite (`tests/test_golden.py` / `earth_agent.golden.diff_golden`)
before and after every change in this task, including after the adversarial-review fix: **zero
diffs**, every run. This is the strongest available proof an I/O-layer change did not touch a
computed value - the golden suite pins every field of every gold item's computed answer, and a
caching bug that served stale or wrong weights would show up there first.

**Why this is safe against the live ingest process.** `district_weights.parquet` is a static
export from the zonal-weights pipeline (P1-05/P1-06) - one row per district, a constant total
weight for a given boundary vintage and product grid. It has no column that varies with the
daily rainfall/temperature ingest this product runs continuously; a new weights export means a
rebuilt boundary vintage, which already requires restarting the serving process to see (the
district index and region resolver are cached exactly the same way, for exactly this reason -
this task extends an existing precedent, not sets a new one). The returned `dict` is read-only
by its one caller (`earth_agent.engine.analysis.region_series`, which only indexes it) - nothing
mutates it, so sharing one cached object across every caller in the process is safe.

**Measured effect, as first reported** (before the correction in "Found by adversarial review"),
three calls to the same question in one process:

```
call 0: 0.915s  (cold: imports + first weights read)
call 1: 0.063s  (cached)
call 2: 0.060s  (cached)
```

This ~10-15x repeat-call improvement is real and reproduces under independent re-runs - but
review found that the bulk of it is **not** attributable to this task's own change. See below
for what is actually going on and what this caching change honestly buys.

## Consequences

- The exit gate (median < 60 s, p95 < 90 s) is **MET**, measured, with roughly 100-150x of margin
  that existed *before this task touched anything* - P3-03 through P3-06 already removed the
  bottleneck (the model) three tasks ago. This task's own caching change is real, safe, and worth
  keeping, but it is not why the gate is met, and the ADR said so wrongly in its first version.
- No further latency work is motivated by this measurement. A future hot spot (larger gazetteer,
  a second variable, real network latency once this moves behind an HTTP API in Phase 4) would
  need its own measurement - this ADR describes today's engine-only, in-process cost, not what
  Phase 4's API layer will cost once network and serialization enter the picture.
- `tools/eval_gold.py`'s new `latency_answerable`/`latency_refusal` fields are additive to its
  existing JSON output; nothing that read the P3-07 output format before this task had to change.
- **A genuine, separate optimization opportunity this task did not take:** `earth_agent.config`'s
  import of `pydantic_settings` costs ~0.1-0.2s on a process's first touch of anything that calls
  `store_root()`/`get_settings()`. That is a one-time cost regardless of this ADR's caching
  change, paid once per process either way, and nowhere near the 60s/90s budget - but if a future
  phase ever needs sub-100ms cold-start latency (a serverless/Vercel function per ADR 0008, which
  cold-starts per invocation rather than staying warm across requests the way this measurement's
  long-running process does), this import would be the first thing worth measuring and possibly
  deferring/lazy-loading. Flagged here, not acted on - out of this task's scope and not motivated
  by today's budget.

## Found by adversarial review

A 3-lens Workflow review (staleness risk, golden-regression proof, measurement honesty) found one
real latent bug and one significant measurement-attribution error. Both independently verified by
a second agent reproducing the claims itself, not just restating the first pass.

**1. (staleness-risk lens, CONFIRMED, fixed) Caching on a bare `None` root was a latent trap.**
The first version of this change decorated `read_district_weights(short_name, root=None)`
directly with `@cache`. Every real call site in the shipped code always passes a concrete `root`
(`ParquetSource.district_weights()` passes `self.root`, always resolved in `__init__`), so this
was unreachable in production - but a future caller passing `root=None` directly (a script, a
test, a new call site) would have cached on the literal `None` key, meaning "whatever
`store_root()` resolved to on the FIRST such call" - silently stale if `store_root()` ever
resolved differently later in the same process. **Fixed defensively**, not because it was live:
`read_district_weights` now resolves `root` to a concrete path *before* the cached function ever
sees it, so the cache can never be keyed on `None`. Regression test:
`test_read_district_weights_never_caches_on_a_bare_none_root` (monkeypatches `store_root()` to
return two different paths between two `root=None` calls and asserts the second call reads the
new data, not a cache hit on the first).

**2. (measurement-honesty lens, CONFIRMED, corrected) The cold-path cost was misattributed.**
The original profiling found a state-level question's first call dominated by
`read_district_weights` -> `pyarrow.parquet.read_table()`, "85-90% of the whole request", and
concluded the Parquet read itself was the hot spot. Independently re-profiled with the lazy
imports pre-warmed: the real, isolated `pyarrow.parquet.read_table()` call for this file (736
districts) takes **under 2 ms**. The actual one-time cost is `store_root()` importing
`earth_agent.config`, which imports `pydantic_settings` (~0.1-0.2s of module-level work),
confirmed directly with `cProfile`:
```
0.230  district_weights_path -> store_root
0.228  earth_agent/config.py:1(<module>)
0.138  pydantic_settings/__init__.py:1(<module>)
```
This cost is paid exactly once per process by Python's own module-import cache, **regardless of
whether `read_district_weights`'s own result is cached at all**. Isolating the `@cache` decorator's
own true marginal contribution (imports pre-warmed, cache manually cleared between calls): a
repeat, uncached read costs ~1.2 ms; a cached hit costs ~0 ms. **The honest conclusion: this
task's caching change saves roughly one millisecond per repeat call, not the dramatic
10-15x/0.9s-to-0.06s improvement the first version of this ADR attributed to it.** The 10-15x
figure is real and reproduces under independent re-runs, but it mostly reflects Python amortising
a one-time `pydantic_settings` import across repeat calls - something that would already happen on
any second call to anything touching `store_root()`, with or without this task's change. The
module docstrings for `read_district_weights`/`_read_district_weights_cached` have been corrected
to state this precisely rather than repeat the original misattribution.

**3. (measurement-honesty lens, CONFIRMED, documented) OS file-cache warmth is an uncontrolled
confound.** `district_weights.parquet` and the gold set's Parquet files have been read repeatedly
across this entire session's profiling and testing; Windows' page cache is warm for them
regardless of what a "cold process" framing implies about a genuinely first-ever read on a fresh
machine. This is a real, acknowledged limit of any measurement taken this way and cannot be fully
controlled for without a machine reboot between runs, which was not done. It does not change the
exit-gate conclusion (the measured numbers, even if somewhat optimistic relative to a true
first-ever-boot request, carry 100x+ of margin against the 90s target), but it is recorded here
honestly rather than omitted, per the review's finding that the original ADR did not mention it
at all.

**4. (staleness-risk and golden-regression-proof lenses, no defects found, reported for
completeness).** Confirmed clean: the cache key correctly distinguishes every real
`(short_name, root)` pair in actual use (no collision risk found); the returned dict is never
mutated anywhere in `src/`; the two new `tests/test_store.py` cases do not leak cache state
between each other or other tests (each uses its own unique `tmp_path`); an independent recomputation
of G05's (Kerala) full `AnalysisResult` with the `@cache` decorator removed matches the cached
version field-for-field, and matches `benchmark/golden_v0.json`'s committed G05-equivalent entry.
