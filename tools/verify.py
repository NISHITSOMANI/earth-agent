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

import shutil
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parent.parent


def _frontend_dir() -> Path:
    """The web app's directory, with an upper-case drive letter on Windows.

    Vitest loads itself twice - and then fails every suite with "failed to find
    the current suite" - when the working directory's drive letter is lower
    case (``l:\\...``), because Node resolves the same file under two spellings.
    Found while setting up P4-05 on this machine; harmless everywhere else.
    """
    path = str(REPO / "frontend")
    if len(path) > 1 and path[1] == ":":
        path = path[0].upper() + path[1:]
    return Path(path)


FRONTEND = _frontend_dir()
NPM = shutil.which("npm") or "npm"

# Must mirror .github/workflows/ci.yml. If a step is added there, add it here.
STEPS: list[tuple[str, list[str], Path]] = [
    ("ruff check", [sys.executable, "-m", "ruff", "check", "."], REPO),
    ("ruff format --check", [sys.executable, "-m", "ruff", "format", "--check", "."], REPO),
    (
        "pytest",
        [sys.executable, "-m", "pytest", "-q", "-m", "not network and not earthdata"],
        REPO,
    ),
    ("plan integrity", [sys.executable, "tools/create_github_issues.py"], REPO),
    # P4-05: the web app. Assumes `npm ci` has been run in frontend/ once.
    ("web typecheck", [NPM, "run", "typecheck"], FRONTEND),
    ("web tests", [NPM, "test"], FRONTEND),
    ("web build", [NPM, "run", "build"], FRONTEND),
]


def main() -> int:
    results: list[tuple[str, bool]] = []
    for name, command, cwd in STEPS:
        print(f"\n{'=' * 60}\n  {name}\n{'=' * 60}", flush=True)
        # No pipe: a pipeline would report the last stage's status, not ruff's.
        code = subprocess.run(command, cwd=cwd).returncode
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
