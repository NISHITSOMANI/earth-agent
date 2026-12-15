"""The two scheduled-job scripts: what can be tested without a network.

tools/update.py and tools/check_revisions.py are both CMR-and-earthaccess-driven
end to end, which is exactly what the ``network`` marker exists to keep out of
CI. What is tested here is everything that decides what those scripts DO with
real data, isolated from fetching it: which products are wired up, how a
collection-version mismatch is resolved when CMR reports more than one version,
and the simulation path that exercises detect_revisions with no network at all -
which is also how an operator would sanity-check the tool after an edit.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import check_revisions
import update
from earth_agent.registry import get_registry

# --- tools/update.py: the wiring is sound ------------------------------------


def test_every_default_target_names_a_real_product_and_variable():
    """A typo in DEFAULT_TARGETS would not fail until the nightly job ran
    against it, at which point it fails silently from a cron log nobody reads."""
    registry = get_registry()
    for short_name, variable, _module, _cls in update.DEFAULT_TARGETS:
        product = registry.get(short_name)
        product.variable_for(variable)  # raises KeyError if not served


def test_every_default_target_reader_module_is_importable():
    import importlib

    for _short_name, _variable, module_name, class_name in update.DEFAULT_TARGETS:
        module = importlib.import_module(module_name)
        assert hasattr(module, class_name)


def test_imerg_final_is_never_a_default_target():
    """Final is opt-in and COMPLETE; updating it would mean re-asking CMR for a
    collection that has permanently stopped producing (ADR 0005)."""
    short_names = {t[0] for t in update.DEFAULT_TARGETS}
    assert "GPM_3IMERGDF" not in short_names


def test_recheck_window_is_wider_than_zero():
    """A window of zero would mean "only ever ingest days we have never seen",
    which can never catch a late correction to a day already ingested."""
    assert update.RECHECK_WINDOW_DAYS > 0


# --- tools/check_revisions.py: version resolution and the simulation --------


def test_the_simulation_runs_with_no_network_and_passes():
    """This is both a test and the tool's own self-check: an operator who edits
    detect_revisions runs --simulate to see the same assertions."""
    assert check_revisions.run_simulation() == 0


def test_the_simulation_is_reachable_as_a_subprocess():
    """The actual entry point a cron job or a human would invoke."""
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).parents[1] / "tools" / "check_revisions.py"),
            "--simulate",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0
    assert "reprocessed upstream" in result.stdout


def test_collection_version_resolution_prefers_our_own_declared_version():
    """CMR can carry more than one collection version during a transition (this
    is how V07 and a future V08 would briefly coexist). If ours is among them,
    that is the answer - not "whichever sorts last"."""

    class _FakeCollection:
        def __init__(self, version: str) -> None:
            self._version = version

        def __getitem__(self, key):
            if key == "umm":
                return {"Version": self._version}
            raise KeyError(key)

    product = get_registry().get("GPM_3IMERGDL")

    import earthaccess

    def fake_search(*, short_name):
        return [_FakeCollection("07"), _FakeCollection("08")]

    original = earthaccess.search_datasets
    earthaccess.search_datasets = fake_search
    try:
        assert check_revisions.query_upstream_collection_version(product) == "07"
    finally:
        earthaccess.search_datasets = original


def test_collection_version_resolution_flags_a_change_when_ours_is_gone():
    """If CMR no longer offers our version at all, something has changed and we
    report the newest one found rather than silently assuming ours still holds."""

    class _FakeCollection:
        def __init__(self, version: str) -> None:
            self._version = version

        def __getitem__(self, key):
            if key == "umm":
                return {"Version": self._version}
            raise KeyError(key)

    product = get_registry().get("GPM_3IMERGDL")

    import earthaccess

    def fake_search(*, short_name):
        return [_FakeCollection("08")]

    original = earthaccess.search_datasets
    earthaccess.search_datasets = fake_search
    try:
        resolved = check_revisions.query_upstream_collection_version(product)
    finally:
        earthaccess.search_datasets = original
    assert resolved == "08"
    assert resolved != product.version


def test_an_empty_cmr_response_raises_rather_than_silently_passing():
    product = get_registry().get("GPM_3IMERGDL")

    import earthaccess

    original = earthaccess.search_datasets
    earthaccess.search_datasets = lambda **kwargs: []
    try:
        with pytest.raises(RuntimeError, match="no collection"):
            check_revisions.query_upstream_collection_version(product)
    finally:
        earthaccess.search_datasets = original


def test_default_recent_days_is_affordable_but_not_trivial():
    """Checking all 10,574 days on every run would be slower than ingesting
    them; checking zero would check nothing. The default is a stated trade-off,
    not an arbitrary number, and this pins it inside sane bounds."""
    assert 30 <= check_revisions.DEFAULT_RECENT_DAYS <= 365
