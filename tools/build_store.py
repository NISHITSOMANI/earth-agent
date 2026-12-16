#!/usr/bin/env python3
"""Build the per-district derived store from ingested months (task P1-06).

    python tools/build_store.py --product GPM_3IMERGDL --variable precipitation
    python tools/build_store.py --product GPM_3IMERGDL --variable precipitation --years 2024 2025
    python tools/build_store.py --size
    python tools/build_store.py --product M2SDNXSLV --weights-only

This is the step between "we have the India window on disk" and "the product can
answer a question". It applies the cached zonal weights to every ingested day and
writes one Parquet file per year, with provenance attached.

Re-running rebuilds only the years named, so the nightly incremental update
touches about 2 MB rather than the whole store.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.data.store import (
    StoreError,
    build_store,
    fact_table_path,
    read_metadata,
    store_root,
    store_size,
    write_district_weights,
)

#: Vercel's function bundle limit, which the store has to fit inside along with
#: everything else (ADR 0008).
BUNDLE_LIMIT_MB = 500


def report_size() -> int:
    root = store_root()
    if not root.exists():
        print(f"No store yet at {root}")
        return 0
    total = store_size()
    print(f"=== derived store: {root} ===")
    for product_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        product_bytes = sum(p.stat().st_size for p in product_dir.rglob("*.parquet"))
        print(f"  {product_dir.name:<16} {product_bytes / 1024**2:>8,.1f} MB")
        for variable_dir in sorted(p for p in product_dir.iterdir() if p.is_dir()):
            files = sorted(variable_dir.glob("*.parquet"))
            size = sum(p.stat().st_size for p in files)
            print(f"    {variable_dir.name:<22} {size / 1024**2:>7,.1f} MB  {len(files)} file(s)")
    print(f"\n  TOTAL            {total / 1024**2:>8,.1f} MB")
    print(f"  free-tier budget {BUNDLE_LIMIT_MB:>8,} MB  (Vercel function bundle, ADR 0008)")
    headroom = BUNDLE_LIMIT_MB - total / 1024**2
    print(f"  headroom         {headroom:>8,.1f} MB")
    if headroom < 0:
        print("\n  OVER BUDGET. The store cannot ship inside the function bundle.")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", default="GPM_3IMERGDL")
    parser.add_argument("--variable", default="precipitation")
    parser.add_argument("--years", type=int, nargs="*", default=None)
    parser.add_argument("--size", action="store_true", help="report store size and exit")
    parser.add_argument(
        "--weights-only",
        action="store_true",
        help="export each district's total zonal weight (needed for state answers) and exit",
    )
    args = parser.parse_args()

    if args.size:
        return report_size()
    if args.weights_only:
        try:
            print(f"wrote {write_district_weights(args.product)}")
        except StoreError as exc:
            print(f"ERROR: {exc}")
            return 1
        return 0

    print(f"=== building {args.product} / {args.variable} ===")
    started = time.time()

    def progress(year: int, rows: int, size: int) -> None:
        print(
            f"  {year}  {rows:>9,} rows  {size / 1024**2:>6.2f} MB"
            f"  {time.time() - started:>5.0f}s elapsed"
        )

    try:
        stats = build_store(args.product, args.variable, years=args.years, on_progress=progress)
    except StoreError as exc:
        print(f"ERROR: {exc}")
        return 1

    # Exported on every build, so a state answer can never pair this build's
    # district values with an older build's weights.
    weights_path = write_district_weights(args.product)

    print(f"\n{stats.report()}")
    print(f"  district weights {weights_path.name}")
    print(f"  built in         {(time.time() - started) / 60:.1f} min")

    sample = fact_table_path(args.product, args.variable, stats.years[0])
    metadata = read_metadata(sample)
    print("\n  file provenance (one copy per file, not per row):")
    for key in (
        "short_name",
        "collection_version",
        "doi",
        "run",
        "units",
        "method",
        "boundary_vintage",
        "time_convention",
    ):
        print(f"    {key:<22} {metadata[key]}")
    print(f"    limitation_codes       {metadata['limitation_codes']}")

    total_mb = store_size() / 1024**2
    print(f"\n  whole store      {total_mb:,.1f} MB of a {BUNDLE_LIMIT_MB} MB budget")
    return 0


if __name__ == "__main__":
    sys.exit(main())
