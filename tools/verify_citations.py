#!/usr/bin/env python3
"""Validate every product's citation against CMR's own metadata (task P2-08).

    python tools/verify_citations.py

Fetches each registered product's UMM-JSON from CMR's public, anonymous
``concepts`` endpoint (no Earthdata login needed - this is public collection
metadata, not data) and compares its ``CollectionCitations[0]`` fields and DOI
against ``earth_agent.registry``'s committed YAML, field by field. This is the
acceptance criterion for P2-08: "output validated against CMR metadata for
each product."

Exits non-zero if any product's registry entry disagrees with CMR today. A
pass does not mean the registry can never drift - CMR is free to republish a
collection's citation metadata - which is exactly why this script exists
rather than a one-time note: run it again whenever a product entry changes,
or periodically, the same as ``tools/check_revisions.py`` does for the data
itself.
"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json

from earth_agent.registry import get_registry

CMR_CONCEPT_URL = "https://cmr.earthdata.nasa.gov/search/concepts/{concept_id}.umm_json"


def fetch_umm(concept_id: str) -> dict:
    with urllib.request.urlopen(CMR_CONCEPT_URL.format(concept_id=concept_id), timeout=30) as resp:
        return json.load(resp)


def compare(short_name: str, registry_citation, registry_doi: str, umm: dict) -> list[str]:
    problems: list[str] = []
    cc = (umm.get("CollectionCitations") or [{}])[0]

    def check(field: str, got, want) -> None:
        if got != want:
            problems.append(f"{field}: CMR says {got!r}, registry says {want!r}")

    cmr_creators = tuple(c.strip() for c in (cc.get("Creator") or "").split(";") if c.strip())
    check("creators", cmr_creators, registry_citation.creators)
    check("title", cc.get("Title"), registry_citation.title)
    check("publisher", cc.get("Publisher"), registry_citation.publisher)
    cmr_release_date = (cc.get("ReleaseDate") or "")[:10]
    check("release_date", cmr_release_date, registry_citation.release_date.isoformat())
    check("release_place", cc.get("ReleasePlace"), registry_citation.release_place)
    check("series_name", cc.get("SeriesName"), registry_citation.series_name)
    check("version", cc.get("Version"), registry_citation.version)
    check("editor", cc.get("Editor"), registry_citation.editor)

    cmr_doi = (umm.get("DOI") or {}).get("DOI")
    check("doi", cmr_doi, registry_doi)
    return problems


def main() -> int:
    registry = get_registry()
    failed = 0
    skipped: list[str] = []
    for product in registry:
        if product.concept_id is None:
            # Schema-valid (concept_id is optional), but a product this script
            # never checked is a product the acceptance criterion - "validated
            # against CMR metadata for each product" - has not been met for.
            # Counted separately, not folded into `failed`, so the summary
            # names the gap instead of a generic failure.
            print(f"SKIP  {product.short_name}: no concept_id in the registry; NOT validated")
            skipped.append(product.short_name)
            continue
        print(f"\n=== {product.short_name} ({product.concept_id}) ===")
        try:
            umm = fetch_umm(product.concept_id)
        except Exception as exc:
            print(f"  FAIL  could not reach CMR: {exc}")
            failed += 1
            continue
        problems = compare(product.short_name, product.citation, product.doi, umm)
        if problems:
            failed += 1
            print(f"  FAIL  {len(problems)} field(s) disagree:")
            for problem in problems:
                print(f"    - {problem}")
        else:
            print("  PASS  every citation field and the DOI match CMR exactly")

    print(f"\n{'=' * 60}")
    if skipped:
        print(f"{len(skipped)} product(s) skipped, never validated: {', '.join(skipped)}")
    if failed or skipped:
        if failed:
            print(f"{failed} product(s) disagree with CMR. Fix the registry YAML before citing it.")
        return 1
    print("Every registered product's citation matches CMR.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
