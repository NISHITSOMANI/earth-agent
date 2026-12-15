#!/usr/bin/env python3
"""Rebuild the committed district index from the boundary file (task P1-04).

    python tools/build_district_index.py            # rebuild and write
    python tools/build_district_index.py --check    # report drift, write nothing

The boundary file is 34 MB and is never committed. The index this produces is a
small CSV that *is* committed: surrogate key, names, LGD and Census codes,
bounding box, planar area, and a hash of each polygon.

Committing the hashes is the point. Districts have villages and tehsils moved
between them while keeping the same LGD code and the same name - the geometry
changes and the key does not. If the upstream file is ever replaced, ``--check``
names exactly which districts moved, and the change arrives as a diff in a
review rather than as a quietly different rainfall total.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.data.boundaries import (
    INDEX_PATH,
    BoundaryError,
    build_index_rows,
    default_boundary_path,
    index_is_current,
    load_district_index,
    write_index,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report drift and write nothing")
    parser.add_argument("--boundary", type=Path, default=None, help="override the boundary file")
    args = parser.parse_args()

    boundary_path = args.boundary or default_boundary_path()

    try:
        if args.check:
            problems = index_is_current(boundary_path)
            if problems:
                print(f"{len(problems)} difference(s) between the index and {boundary_path.name}:")
                for problem in problems:
                    print(f"  {problem}")
                print("\nRe-run without --check to accept them, and review the diff carefully:")
                print("a changed geometry hash means a district's polygon moved.")
                return 1
            print(f"The committed index matches {boundary_path.name}. No drift.")
            return 0

        rows = build_index_rows(boundary_path)
        write_index(rows)
        print(f"Wrote {len(rows)} districts to {INDEX_PATH.relative_to(Path.cwd())}")
    except BoundaryError as exc:
        print(f"ERROR: {exc}")
        return 1

    index = load_district_index()
    answerable = index.answerable
    print(f"\n  districts in the file      {len(index)}")
    print(f"  answerable                 {len(answerable)}")
    print(f"  refused (post-vintage)     {len(index) - len(answerable)}")
    print(f"  states                     {len(index.states)}")
    print(f"  with a mandatory caveat    {sum(1 for d in index if d.caveats)}")
    print(f"  not administered by India  {sum(1 for d in index if not d.administered)}")
    print(
        f"  boundary vintage           {index.vintage['vintage']} ({index.vintage['completeness']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
