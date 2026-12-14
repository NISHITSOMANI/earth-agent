"""Repository-root discovery, with no third-party dependencies.

Kept separate from :mod:`earth_agent.config` on purpose: the implementation-plan
parser and the GitHub issue importer need to know where the repository root is,
but should not require the scientific or validation stack to be installed. A
developer must be able to validate the plan on a bare checkout.
"""

from __future__ import annotations

from pathlib import Path

_MARKER = "pyproject.toml"


def find_repo_root(start: Path | None = None) -> Path:
    """Walk upwards from ``start`` to the directory holding ``pyproject.toml``.

    Falls back to the current working directory when the package is installed
    without its source tree alongside.
    """
    here = (start or Path(__file__)).resolve()
    for parent in [here, *here.parents]:
        if (parent / _MARKER).is_file():
            return parent
    return Path.cwd()


REPO_ROOT = find_repo_root()
