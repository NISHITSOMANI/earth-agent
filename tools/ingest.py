#!/usr/bin/env python3
"""Ingest a NASA product's India window, month by month (tasks P1-02, P1-03, P1-08).

    python tools/ingest.py --product GPM_3IMERGDL --start 2024-01-01 --end 2024-03-31
    python tools/ingest.py --product GPM_3IMERGDL --all          # the full backfill
    python tools/ingest.py --product GPM_3IMERGDL --status       # what is already there

Resumable by design: a month already complete in both the file and the ledger is
skipped, so re-running a finished backfill does nothing and costs nothing. An
interrupted run loses at most the month in progress.

Self-throttled to six concurrent reads. No DAAC publishes a rate limit, and
NASA's own guidance warns against parallelising across a dataset's time range -
which is exactly what a backfill does - so this stays conservative and slow
rather than fast and rude.

Needs Earthdata credentials in ~/_netrc, and a one-time browser authorisation of
the GES DISC application that cannot be automated. A failure mentioning
EulaNotAccepted means that authorisation has not been done for this account.
"""

from __future__ import annotations

import argparse
import datetime as dt
import itertools
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.data.ingest import (
    DEFAULT_BATCH,
    DEFAULT_CONCURRENCY,
    Ledger,
    india_bbox,
    ingest_months,
    month_path,
    months_between,
    product_root,
)
from earth_agent.registry import get_registry

READERS = {
    "GPM_3IMERGDL": ("earth_agent.data.imerg", "ImergReader"),
    "GPM_3IMERGDF": ("earth_agent.data.imerg", "ImergReader"),
    "M2SDNXSLV": ("earth_agent.data.merra2", "Merra2Reader"),
}


def build_reader(short_name: str):
    import importlib

    module_name, class_name = READERS[short_name]
    module = importlib.import_module(module_name)
    return getattr(module, class_name)(short_name)


def report_status(short_name: str, today: dt.date) -> int:
    product = get_registry().get(short_name)
    ledger = Ledger(product_root(short_name) / "ledger.jsonl").read()
    record_end = product.record.end or today
    expected = (record_end - product.record.start).days + 1

    print(f"=== {short_name} v{product.version} ({product.run.value}) ===")
    print(f"  record         {product.record.start} to {record_end}  ({expected} days)")
    print(f"  ingested       {len(ledger)} days ({len(ledger) / expected:.1%})")
    if not ledger:
        print("  nothing ingested yet")
        return 0

    days = sorted(dt.date.fromisoformat(d) for d in ledger)
    print(f"  earliest       {days[0]}")
    print(f"  latest         {days[-1]}  ({(today - days[-1]).days} days behind {today})")

    gaps = [(a, b) for a, b in itertools.pairwise(days) if (b - a).days > 1]
    print(f"  gaps           {len(gaps)}")
    for first, second in gaps[:10]:
        print(f"                   {(second - first).days - 1} day(s) after {first}")
    if len(gaps) > 10:
        print(f"                   ... and {len(gaps) - 10} more")

    tokens: dict[str, int] = {}
    low_coverage = 0
    no_data = 0
    for record in ledger.values():
        tokens[record.version_token] = tokens.get(record.version_token, 0) + 1
        if record.mean_observations is not None and record.mean_observations < 24:
            low_coverage += 1
        if record.valid_fraction < 0.99:
            no_data += 1
    print(f"  version tokens {tokens}")
    print(f"  days under half-observed       {low_coverage}")
    print(f"  days with any fill cells       {no_data}")

    months = list(months_between(product.record.start, record_end))
    on_disk = sum(1 for year, month in months if month_path(short_name, year, month).is_file())
    size_mb = sum(path.stat().st_size for path in product_root(short_name).rglob("*.nc4")) / 1024**2
    print(f"  month files    {on_disk} of {len(months)}")
    print(f"  on disk        {size_mb:,.0f} MB")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", default="GPM_3IMERGDL", choices=sorted(READERS))
    parser.add_argument("--start", type=dt.date.fromisoformat)
    parser.add_argument("--end", type=dt.date.fromisoformat)
    parser.add_argument("--all", action="store_true", help="the product's whole record")
    parser.add_argument("--status", action="store_true", help="report coverage and exit")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    parser.add_argument("--batch", type=int, default=DEFAULT_BATCH)
    parser.add_argument("--force", action="store_true", help="re-ingest months already complete")
    parser.add_argument(
        "--newest-first",
        action="store_true",
        help="work backwards, so an interrupted backfill leaves the recent years",
    )
    args = parser.parse_args()

    today = dt.datetime.now(dt.UTC).date()
    product = get_registry().get(args.product)

    if args.status:
        return report_status(args.product, today)

    if args.all:
        start = product.record.start
        end = product.record.end or today
    else:
        if not (args.start and args.end):
            parser.error("give --start and --end, or --all, or --status")
        start, end = args.start, args.end

    if start < product.record.start:
        print(f"  start clamped to the record start {product.record.start}")
        start = product.record.start
    if product.record.end and end > product.record.end:
        print(f"  end clamped to the record end {product.record.end}")
        end = product.record.end

    bbox = india_bbox()
    print(f"=== {args.product} v{product.version} | {start} to {end} ===")
    print(f"  bbox           {tuple(round(v, 2) for v in bbox)}  (district extent + margin)")
    print(f"  concurrency    {args.concurrency}   batch {args.batch}")
    print(f"  output         {product_root(args.product)}")
    print("  UTC days: a value dated D covers 05:30 IST on D to 05:30 IST on D+1.\n")

    from earth_agent.data.ingest import login_with_retry

    login_with_retry(strategy="netrc", persist=False)
    reader = build_reader(args.product)

    started = time.time()
    seen = {"days": 0, "months": 0}

    def progress(year: int, month: int, done: int, expected: int, note: str) -> None:
        if note == "cached":
            return
        seen["months"] += 1
        seen["days"] += done
        elapsed = time.time() - started
        rate = elapsed / seen["days"] if seen["days"] else 0.0
        print(
            f"  {year}-{month:02d}  {done:>2}/{expected:<2} days  {note:<16}"
            f"  {rate:.1f}s/day  {elapsed / 60:.0f} min elapsed"
        )

    written = ingest_months(
        reader,
        start,
        end,
        concurrency=args.concurrency,
        batch=args.batch,
        bbox=bbox,
        force=args.force,
        newest_first=args.newest_first,
        today=today,
        on_progress=progress,
    )

    elapsed = time.time() - started
    print(f"\n  wrote {len(written)} day(s) in {elapsed / 60:.1f} min")
    if written:
        tokens = sorted({record.version_token for record in written})
        worst = min(written, key=lambda r: r.valid_fraction)
        print(f"  version tokens  {tokens}")
        print(f"  cells per day   {written[0].n_cells:,}")
        print(f"  lowest coverage {worst.valid_fraction:.4%} on {worst.date}")
        partial = [
            r for r in written if r.mean_observations is not None and r.mean_observations < 24
        ]
        if partial:
            print(f"  days under half-observed: {len(partial)} (see the ledger)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
