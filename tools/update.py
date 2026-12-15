#!/usr/bin/env python3
"""Scheduled incremental update: ingest new days, rebuild the store, report freshness.

    python tools/update.py --product GPM_3IMERGDL --variable precipitation
    python tools/update.py --all                          # every default product

Meant to run nightly (task P1-09). Idempotent and resumable by construction,
because it is built entirely on tools/ingest.py's month-at-a-time resume and
tools/build_store.py's year-at-a-time rebuild: a failed run leaves the store
exactly as consistent as it was before the run started, never half-updated.

Exit code is the freshness verdict, not just whether the script ran. A cron job
reading only "did this crash" would miss a feed that quietly stopped producing -
which is precisely how IMERG Final went unnoticed for 440 days. Exit 0 only when
every assessed product is CURRENT or COMPLETE; exit 1 when any product is
LAGGING, STALE or UNKNOWN, so the scheduler's own alerting fires on it.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.data.freshness import (
    assess_freshness,
    write_freshness,
)
from earth_agent.data.ingest import Ledger, ingest_months, product_root
from earth_agent.data.store import StoreError, build_store
from earth_agent.registry import get_registry

#: (product, variable, reader module, reader class). The default, non-opt-in
#: series only: IMERG Final is never updated here, because it is COMPLETE and
#: updating it would mean re-asking CMR for a collection that has stopped.
DEFAULT_TARGETS = [
    ("GPM_3IMERGDL", "precipitation", "earth_agent.data.imerg", "ImergReader"),
    ("M2SDNXSLV", "temperature_mean", "earth_agent.data.merra2", "Merra2Reader"),
]

#: How far back to re-check on every run, regardless of what the ledger says is
#: already complete. Late's ~14h nominal latency means the newest day or two can
#: still be settling when this runs, and a granule already in the ledger is not
#: guaranteed final until it has survived a few runs untouched. [unverified]:
#: NASA has not been checked for a documented revision window for Late; this is
#: a conservative margin, not a cited figure, and P1-10's revision check is the
#: backstop that would catch a later change regardless of this window's size.
RECHECK_WINDOW_DAYS = 5


def build_reader(module_name: str, class_name: str, short_name: str):
    import importlib

    module = importlib.import_module(module_name)
    return getattr(module, class_name)(short_name)


def update_one(short_name: str, variable: str, module_name: str, class_name: str, today: dt.date):
    product = get_registry().get(short_name)
    reader = build_reader(module_name, class_name, short_name)

    window_start = today - dt.timedelta(days=RECHECK_WINDOW_DAYS)
    print(f"=== {short_name} / {variable} ===")
    print(
        f"  re-checking from {window_start} (last {RECHECK_WINDOW_DAYS} days, for late corrections)"
    )

    from earth_agent.data.ingest import login_with_retry

    login_with_retry(strategy="netrc", persist=False)
    written = ingest_months(reader, window_start, today, today=today)
    print(f"  ingested {len(written)} day(s) this run")

    if written:
        years = sorted({dt.date.fromisoformat(r.date).year for r in written})
        try:
            stats = build_store(short_name, variable, years=years)
            print(f"  rebuilt {len(years)} year file(s): {stats.rows:,} rows")
        except StoreError as exc:
            print(f"  WARNING: ingested data but could not rebuild the store: {exc}")

    ledger = Ledger(product_root(short_name) / "ledger.jsonl").read()
    now = dt.datetime.now(dt.UTC)
    report = assess_freshness(product, ledger, now)
    write_freshness(report)
    print(f"  {report.summary()}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product")
    parser.add_argument("--variable")
    parser.add_argument("--all", action="store_true", help="update every default product")
    args = parser.parse_args()

    if args.all:
        targets = DEFAULT_TARGETS
    elif args.product and args.variable:
        found = [t for t in DEFAULT_TARGETS if t[0] == args.product and t[1] == args.variable]
        if not found:
            parser.error(
                f"{args.product}/{args.variable} is not a default target; see DEFAULT_TARGETS"
            )
        targets = found
    else:
        parser.error("give --product and --variable, or --all")

    today = dt.datetime.now(dt.UTC).date()
    started = time.time()
    reports = []
    for short_name, variable, module_name, class_name in targets:
        try:
            reports.append(update_one(short_name, variable, module_name, class_name, today))
        except Exception as exc:
            print(f"  ERROR updating {short_name}: {exc}")
            reports.append(None)
        print()

    print(f"=== {len(targets)} product(s) in {time.time() - started:.0f}s ===")
    failing = [r for r in reports if r is None or r.alerting]
    for report in reports:
        if report is not None:
            print(f"  {report.summary()}")
    if failing:
        print(f"\n{len(failing)} product(s) need attention.")
        return 1
    print("\nAll products current or complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
