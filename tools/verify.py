#!/usr/bin/env python3
"""Run exactly what CI runs, in the same order, and report honestly.

    python tools/verify.py

Exists because three separate commits reached the repository with failures that
CI then caught: lint errors hidden by piping ruff into `tail` (a pipeline reports
its *last* stage's status), and a formatting failure because `ruff check` and
`ruff format --check` are different commands and only one was being run.

Every step's exit code is checked directly. Nothing is piped. One command, so
there is no step to forget.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parent.parent

# Must mirror .github/workflows/ci.yml. If a step is added there, add it here.
STEPS: list[tuple[str, list[str]]] = [
    ("ruff check", [sys.executable, "-m", "ruff", "check", "."]),
    ("ruff format --check", [sys.executable, "-m", "ruff", "format", "--check", "."]),
    ("pytest", [sys.executable, "-m", "pytest", "-q", "-m", "not network and not earthdata"]),
    ("plan integrity", [sys.executable, "tools/create_github_issues.py"]),
]


def main() -> int:
    results: list[tuple[str, bool]] = []
    for name, command in STEPS:
        print(f"\n{'=' * 60}\n  {name}\n{'=' * 60}", flush=True)
        # No pipe: a pipeline would report the last stage's status, not ruff's.
        code = subprocess.run(command, cwd=REPO).returncode
        results.append((name, code == 0))
        if code != 0:
            print(f"\n  FAILED: {name} (exit {code})")

    print(f"\n{'=' * 60}")
    for name, ok in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    failed = [n for n, ok in results if not ok]
    if failed:
        print(f"\n{len(failed)} step(s) failed: {', '.join(failed)}")
        print("Do not commit until these pass — CI runs the same checks.")
        return 1
    print("\nAll checks passed. Safe to commit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
