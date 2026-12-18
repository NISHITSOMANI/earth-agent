"""The API reaches the agent through one door (P4-01, ADR 0010, ADR 0031).

ADR 0010's rule is that no number reaching a user may pass through anything
but the tested engine, composed by :func:`~earth_agent.agent.compose.compose`
and checked by the number guard. The cheapest way for an HTTP layer to break
that is to "just call" the engine or the composer directly for some
convenience - a second numeric path the graph, the verifier and the guard never
see. So the API package may import, from ``earth_agent``, only:

* its own modules (``earth_agent.api.*``),
* the agent layer's public facade, :mod:`earth_agent.agent.service`,
* :mod:`earth_agent.paths` (where the repository is - for default file locations),
* the package version.

Checked over every import in every API module, function-level imports
included. This complements, and does not replace, the LangGraph layering
checks in ``tests/test_spec.py`` (which already sweep ``earth_agent.api`` at
runtime, since it lives outside ``earth_agent.agent``).
"""

from __future__ import annotations

import ast
from pathlib import Path

API = Path(__file__).resolve().parent.parent / "src" / "earth_agent" / "api"

#: ``earth_agent.paths`` is repository-layout discovery with no dependencies -
#: no numbers can come from it.
_ALLOWED = ("earth_agent.api", "earth_agent.agent.service", "earth_agent.paths")


def _earth_agent_imports(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # Relative import inside earth_agent.api.
                found.append("earth_agent.api" + ("." + node.module if node.module else ""))
            elif node.module == "earth_agent":
                found.extend(f"earth_agent.{alias.name}" for alias in node.names)
            elif node.module:
                found.append(node.module)
    return [name for name in found if name.split(".")[0] == "earth_agent"]


def _allowed(module: str) -> bool:
    if module == "earth_agent.__version__":
        return True
    return any(module == root or module.startswith(root + ".") for root in _ALLOWED)


def test_the_api_package_exists_and_is_scanned() -> None:
    assert len(list(API.glob("*.py"))) >= 4


def test_the_api_imports_the_agent_only_through_its_public_service() -> None:
    violations = [
        (path.name, module)
        for path in sorted(API.rglob("*.py"))
        for module in _earth_agent_imports(path)
        if not _allowed(module)
    ]
    assert not violations, violations


def test_the_checker_would_catch_a_direct_engine_or_composer_import(tmp_path: Path) -> None:
    """A layering check that cannot fail checks nothing."""
    bad = tmp_path / "bad.py"
    bad.write_text(
        "from earth_agent.engine.analysis import analyse\n"
        "def f():\n"
        "    from earth_agent.agent.compose import compose\n"
        "    import earth_agent.data.store\n",
        encoding="utf-8",
    )
    assert [m for m in _earth_agent_imports(bad) if not _allowed(m)] == [
        "earth_agent.engine.analysis",
        "earth_agent.agent.compose",
        "earth_agent.data.store",
    ]
