#!/usr/bin/env python3
"""Detect upstream reprocessing: days whose granule token has changed (task P1-10).

    python tools/check_revisions.py --product GPM_3IMERGDL
    python tools/check_revisions.py --simulate              # exercise the path with no network

NASA reprocesses. IMERG Late itself switched V07B to V07C at the 2026-03-03 data
day, inside one CMR collection version; when V08 Final eventually ships, the
whole 1998-present record is regenerated under new DOIs. Either way, a day we
already ingested can have a different granule behind it today than the one we
read - and every stored value and every stored citation for that day is now
stale, silently, unless something checks.

This queries CMR for the version token behind every day we hold (or a recent
window of them, which is the affordable default - checking all 10,574 days on
every run would be slower than ingesting them), and compares it with what the
ledger recorded. A mismatch means: re-ingest that day, and mark any stored
answer that used it as revised rather than deleting it - a revised answer is a
provenance event, not an error to erase.

--simulate exercises the same code path against a synthetic upstream with no
network, which is also how this gets tested in CI.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.data.freshness import detect_revisions
from earth_agent.data.ingest import Ledger, granule_date_and_token, product_root
from earth_agent.registry import get_registry

#: How many of the most recently ingested days to re-check against CMR. A full
#: re-check of every held day is the honest answer and also unaffordably slow on
#: every run; this trades completeness for a check that can run nightly. A wider
#: or full sweep belongs in a separate, less frequent job.
DEFAULT_RECENT_DAYS = 120


def query_upstream_tokens(product, days: list[dt.date]) -> dict[dt.date, str]:
    """The version token CMR offers today for each of ``days``."""
    import earthaccess

    if not days:
        return {}
    granules = earthaccess.search_data(
        short_name=product.short_name,
        version=product.version,
        temporal=(min(days).isoformat(), max(days).isoformat()),
        count=len(days) + 20,
    )
    wanted = set(days)
    tokens: dict[dt.date, str] = {}
    for granule in granules:
        granule_id = str(granule.data_links()[0]).rsplit("/", 1)[-1] if granule.data_links() else ""
        parsed = granule_date_and_token(product, granule_id)
        if parsed is None:
            continue
        day, token = parsed
        if day in wanted:
            tokens[day] = token
    return tokens


def query_upstream_collection_version(product) -> str:
    import earthaccess

    collections = earthaccess.search_datasets(short_name=product.short_name)
    if not collections:
        raise RuntimeError(f"CMR returned no collection for {product.short_name}")
    versions = {c["umm"]["Version"] for c in collections}
    # Multiple versions can exist in CMR at once (this is how V07 and a future
    # V08 would coexist during a transition). The product's OWN declared
    # version is what we compare against, not an assumption that only one exists.
    if product.version in versions:
        return product.version
    # Our version is gone from CMR entirely: report whichever is newest by
    # string order, which for NASA's NN.M scheme sorts correctly enough to flag
    # "something changed" even if not precisely which.
    return sorted(versions)[-1]


def run_simulation() -> int:
    """Exercise detect_revisions with a synthetic upstream. No network."""
    product = get_registry().get("GPM_3IMERGDL")
    days = [dt.date(2026, 3, 1) + dt.timedelta(days=offset) for offset in range(10)]

    class _Row:
        def __init__(self, token: str) -> None:
            self.version_token = token

    ledger = {day.isoformat(): _Row("V07B") for day in days}
    upstream = dict.fromkeys(days, "V07B")
    upstream[days[5]] = "V07C"  # simulate one day having been reprocessed

    report = detect_revisions(product, ledger, upstream, product.version, dt.datetime.now(dt.UTC))
    print("=== simulation: one day reprocessed upstream ===")
    print(f"  {report.summary()}")
    print(f"  needs_reingest: {report.needs_reingest}")
    assert report.needs_reingest
    assert report.revised_days == ((days[5].isoformat(), "V07B", "V07C"),)
    print("\n  simulation matches expectations.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", default="GPM_3IMERGDL")
    parser.add_argument("--recent-days", type=int, default=DEFAULT_RECENT_DAYS)
    parser.add_argument("--simulate", action="store_true", help="exercise the path, no network")
    parser.add_argument("--json", type=Path, help="write the full report here too")
    args = parser.parse_args()

    if args.simulate:
        return run_simulation()

    product = get_registry().get(args.product)
    ledger = Ledger(product_root(args.product) / "ledger.jsonl").read()
    if not ledger:
        print(f"Nothing ingested for {args.product}; nothing to check.")
        return 0

    held_days = sorted(dt.date.fromisoformat(key) for key in ledger)
    recent = held_days[-args.recent_days :]
    print(f"=== revision check: {args.product} ===")
    print(
        f"  checking the {len(recent)} most recently ingested day(s): {recent[0]} to {recent[-1]}"
    )

    from earth_agent.data.ingest import login_with_retry

    login_with_retry(strategy="netrc", persist=False)
    upstream_tokens = query_upstream_tokens(product, recent)
    upstream_version = query_upstream_collection_version(product)

    report = detect_revisions(
        product, ledger, upstream_tokens, upstream_version, dt.datetime.now(dt.UTC)
    )
    print(f"  {report.summary()}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(report.as_dict(), indent=2, sort_keys=True), encoding="utf-8"
        )
        print(f"  wrote {args.json}")

    if report.needs_reingest:
        print(
            "\n  ACTION: re-ingest the affected day(s) and mark stored answers using them as revised."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
