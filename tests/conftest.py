"""Shared test configuration.

**The ``store`` marker.** A test marked ``@pytest.mark.store`` reads the real
derived store under ``data/derived/store`` (built by the Phase 1 ingestion
pipeline). That directory is never committed - ``data/`` is reproducible from
code and is excluded by ``.gitignore`` - so it exists on a developer machine
that has run the backfill, and never in CI.

Before this hook existed, CI had been red on every push since 2026-12-15
(found at the start of Phase 4): the workflow installed only ``.[dev]``, so the
engine tests failed to import numpy, and even with the extras installed, these
tests failed outright on an empty store rather than skipping. A test that can
only ever pass on one machine is still worth keeping - it is the real
end-to-end check against real data - but it must say *why* it did not run
elsewhere, not fail for a reason that has nothing to do with the code.

The skip is decided once, from the same settings the product reads
(``EARTH_AGENT_DATA_DIR`` included), and is reported with its reason in the
pytest summary. On a machine where the store *is* present, nothing is skipped:
a store-backed test that breaks locally still fails loudly.
"""

from __future__ import annotations

import os

import pytest

# ADR 0037: a developer's .env may turn on the local-model rewrite step. Tests
# never call a model - the ones that exercise rewriting pass a fake rewriter
# explicitly - so it is forced off here, before any settings are cached.
# An environment variable outranks .env in pydantic-settings.
os.environ["EARTH_AGENT_REWRITE_MODEL"] = ""
# ADR 0038: the same for the report step.
os.environ["EARTH_AGENT_REPORT_MODEL"] = ""
# ADR 0042: nor a hosted one, whatever keys a developer's .env holds.
os.environ["EARTH_AGENT_GEMINI_API_KEY"] = ""
os.environ["EARTH_AGENT_GROQ_API_KEY"] = ""
# The product's default is unlimited (ADR 0044), and a developer's .env may
# set anything. The quota tests test the cap itself, so they get one: 20.
# tests/test_limits.py::TestUnlimitedAnswers tests the unlimited default.
os.environ["EARTH_AGENT_API_FREE_ANSWERS_PER_MONTH"] = "20"


#: Products whose per-day files the store-backed tests read. Both must be
#: present, since the gold set covers rainfall and temperature questions.
_REQUIRED_PRODUCTS = ("GPM_3IMERGDL", "M2SDNXSLV")


def _store_present() -> bool:
    from earth_agent.config import get_settings

    store = get_settings().derived_dir / "store"
    return all((store / product / "days.parquet").is_file() for product in _REQUIRED_PRODUCTS)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if _store_present():
        return
    skip = pytest.mark.skip(
        reason="reads the real derived store (data/derived/store), which is never committed "
        "and so is absent here - see tests/conftest.py"
    )
    for item in items:
        if "store" in item.keywords:
            item.add_marker(skip)
