#!/usr/bin/env python3
"""Check or update the golden-answer regression file (task P2-10).

    python tools/golden.py            # check: fail if anything changed, print every diff
    python tools/golden.py --update   # recompute and commit the new golden file

The check mode is what CI runs (via ``tests/test_golden.py``, and directly
here for a human). It never writes anything. ``--update`` is the only way the
committed file changes, and is a deliberate, human-reviewed act: run it, read
the diff ``git diff`` shows, and commit only if every change is one you meant.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.golden import (
    DEFAULT_GOLDEN_PATH,
    build_golden,
    diff_golden,
    load_committed,
    write_golden,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update", action="store_true", help="recompute and overwrite the committed golden file"
    )
    args = parser.parse_args()

    live = build_golden()

    if args.update:
        write_golden(live)
        print(f"wrote {DEFAULT_GOLDEN_PATH} ({len(live['entries'])} entries)")
        print("Review the diff (`git diff benchmark/golden_v0.json`) before committing.")
        return 0

    committed = load_committed()
    diffs = diff_golden(committed, live)
    if not diffs:
        print(f"OK: {len(live['entries'])} golden answers match the committed file exactly.")
        return 0

    by_item: dict[str, list] = {}
    for diff in diffs:
        by_item.setdefault(diff.item_id, []).append(diff)
    print(f"{len(by_item)} golden answer(s) changed:\n")
    for item_id, item_diffs in sorted(by_item.items()):
        print(f"  {item_id}")
        for diff in item_diffs:
            print(f"    {diff}")
    print(
        "\nIf every change above is expected, run `python tools/golden.py --update`, "
        "review the diff, and commit benchmark/golden_v0.json with an explanation of why."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
