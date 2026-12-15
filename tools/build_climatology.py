#!/usr/bin/env python3
"""Build the per-district climatology from the derived store (task P1-07).

    python tools/build_climatology.py --product GPM_3IMERGDL --variable precipitation
    python tools/build_climatology.py --baseline 2014-2023        # a requested window
    python tools/build_climatology.py --coverage                  # what the store can support

Two kinds of baseline, and this builds either.

The *reference* baseline is fixed at 2001-2020 (ADR 0013) so that every answer
saying "above normal" without naming a normal means the same thing. The
*requested* kind comes from the question - "the 10-year average", "the previous
20 years" - and is computed on demand; the gold questions use those, so they are
not an afterthought.

Daily and monthly are both written. Daily is a centred eleven-day window, because
twenty samples of "15 June" is a noisy estimate of normal June rainfall and the
same twenty years across the window is 220 samples of the same season.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.data.climatology import (
    DEFAULT_BASELINE,
    DEFAULT_WINDOW_DAYS,
    Baseline,
    ClimatologyError,
    climatology_path,
    daily_climatology,
    monthly_climatology,
    write_climatology,
)
from earth_agent.data.store import StoreError, open_store
from earth_agent.registry import get_registry


def report_coverage(connection, product, variable: str) -> int:
    rows = connection.execute(
        "SELECT year(date) AS yr, count(DISTINCT date) FROM observations GROUP BY 1 ORDER BY 1"
    ).fetchall()
    if not rows:
        print("The store is empty.")
        return 1
    print(f"=== {product.short_name} / {variable}: days per year in the store ===")
    complete = []
    for year, days in rows:
        expected = 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365
        flag = "" if days == expected else f"  <- {expected - days} missing"
        if days == expected:
            complete.append(year)
        print(f"  {year}  {days:>3}/{expected}{flag}")
    print(f"\n  complete years: {len(complete)}")
    if complete:
        print(f"  earliest {min(complete)}, latest {max(complete)}")
    covered = DEFAULT_BASELINE.within(product.record.start, product.record.end) and all(
        year in complete for year in DEFAULT_BASELINE.years
    )
    print(
        f"  reference baseline {DEFAULT_BASELINE.label}: "
        f"{'ready' if covered else 'NOT yet fully ingested'}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", default="GPM_3IMERGDL")
    parser.add_argument("--variable", default="precipitation")
    parser.add_argument("--baseline", default=DEFAULT_BASELINE.label)
    parser.add_argument("--window-days", type=int, default=DEFAULT_WINDOW_DAYS)
    parser.add_argument("--coverage", action="store_true", help="report store coverage and exit")
    args = parser.parse_args()

    product = get_registry().get(args.product)
    declared = product.variable(args.variable)

    try:
        connection = open_store(args.product, args.variable)
    except (StoreError, Exception) as exc:
        print(f"ERROR: cannot open the store: {exc}")
        print(f"Build it first: python tools/build_store.py --product {args.product}")
        return 1

    if args.coverage:
        return report_coverage(connection, product, args.variable)

    baseline = Baseline.parse(args.baseline)
    if not baseline.within(product.record.start, product.record.end):
        print(
            f"ERROR: baseline {baseline.label} is not inside {args.product}'s record "
            f"({product.record.start} to {product.record.end or 'present'})."
        )
        return 1

    print(f"=== climatology: {args.product} / {args.variable} / {baseline.label} ===")
    print(f"  window         +/-{args.window_days} days")
    print(f"  aggregation    {declared.aggregation.value} (from the registry)")
    started = time.time()

    try:
        daily = daily_climatology(connection, args.variable, baseline, args.window_days)
        monthly = monthly_climatology(
            connection, args.variable, declared.aggregation.value, baseline
        )
    except ClimatologyError as exc:
        print(f"ERROR: {exc}")
        return 1

    daily_path = climatology_path(args.product, args.variable, baseline, "daily")
    monthly_path = climatology_path(args.product, args.variable, baseline, "monthly")
    daily_bytes = write_climatology(daily, daily_path)
    monthly_bytes = write_climatology(monthly, monthly_path)

    districts = len(set(daily.column("district_id").to_pylist()))
    thin = sum(daily.column("thin").to_pylist())
    print(f"\n  districts      {districts:,}")
    print(f"  daily rows     {daily.num_rows:,}  ({daily_bytes / 1024**2:.2f} MB)")
    print(f"  monthly rows   {monthly.num_rows:,}  ({monthly_bytes / 1024**2:.2f} MB)")
    print(
        f"  thin normals   {thin:,}  ({thin / max(daily.num_rows, 1):.1%} under the sample floor)"
    )
    print(f"  built in       {time.time() - started:.0f}s")
    print(f"\n  {daily_path}")
    print(f"  {monthly_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
