"""Tests for the read-through store mirror (P4-13, ADR 0036)."""

from __future__ import annotations

import hashlib
import json

import pytest

from earth_agent.config import get_settings
from earth_agent.data import mirror

BASE = "https://example.invalid/releases/download/store"


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A fake published mirror: assets in a dict, served by a patched _download.
    The local derived directory starts empty."""
    local = tmp_path / "data"
    monkeypatch.setenv("EARTH_AGENT_DATA_DIR", str(local))
    monkeypatch.setenv("EARTH_AGENT_STORE_URL", BASE)
    get_settings.cache_clear()
    mirror._reset_for_tests()
    assets: dict[str, bytes] = {}
    calls: list[str] = []

    def publish(files: dict[str, bytes]) -> None:
        assets.clear()
        for relative, data in files.items():
            assets[mirror.asset_name(relative)] = data
        assets[mirror.MANIFEST_NAME] = json.dumps(
            {
                "files": [
                    {"path": r, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()}
                    for r, d in files.items()
                ]
            }
        ).encode()

    def download(url: str) -> bytes:
        calls.append(url.rsplit("/", 1)[1])
        return assets[url.rsplit("/", 1)[1]]

    monkeypatch.setattr(mirror, "_download", download)
    yield local / "derived", publish, assets, calls
    get_settings.cache_clear()
    mirror._reset_for_tests()


class TestEnsureLocal:
    def test_without_a_mirror_it_is_just_is_file(self, tmp_path, monkeypatch) -> None:
        monkeypatch.delenv("EARTH_AGENT_STORE_URL", raising=False)
        get_settings.cache_clear()
        mirror._reset_for_tests()
        present = tmp_path / "x.parquet"
        present.write_bytes(b"x")
        assert mirror.ensure_local(present) is True
        assert mirror.ensure_local(tmp_path / "missing.parquet") is False

    def test_a_published_file_is_fetched_once_and_verified(self, remote) -> None:
        derived, publish, _, calls = remote
        publish({"store/P/v/v_2023.parquet": b"year-2023"})
        path = derived / "store/P/v/v_2023.parquet"
        assert mirror.ensure_local(path) is True
        assert path.read_bytes() == b"year-2023"
        assert mirror.ensure_local(path) is True
        assert calls.count("store__P__v__v_2023.parquet") == 1  # cached after the first fetch

    def test_an_unlisted_file_is_simply_absent_never_guessed(self, remote) -> None:
        derived, publish, _, calls = remote
        publish({"store/P/v/v_2023.parquet": b"x"})
        assert mirror.ensure_local(derived / "store/P/v/v_1975.parquet") is False
        assert "store__P__v__v_1975.parquet" not in calls

    def test_bytes_that_do_not_match_the_manifest_are_refused(self, remote) -> None:
        derived, publish, assets, _ = remote
        publish({"store/P/v/v_2023.parquet": b"genuine"})
        assets["store__P__v__v_2023.parquet"] = b"tampered"
        path = derived / "store/P/v/v_2023.parquet"
        with pytest.raises(mirror.MirrorError, match="manifest promises"):
            mirror.ensure_local(path)
        assert not path.exists()  # nothing half-trusted is left behind

    def test_a_file_replaced_mid_publish_is_picked_up_by_rereading_the_manifest(
        self, remote
    ) -> None:
        derived, publish, _assets, _ = remote
        publish({"store/P/v/v_2026.parquet": b"day-350"})
        path = derived / "store/P/v/v_2026.parquet"
        mirror.ensure_local(path)
        mirror._fetched.clear()  # a new process with the old manifest cached...
        publish({"store/P/v/v_2026.parquet": b"day-351"})  # ...meets a newer file
        mirror._manifest = {  # still holding the previous manifest
            "store/P/v/v_2026.parquet": {
                "path": "store/P/v/v_2026.parquet",
                "size": 7,
                "sha256": hashlib.sha256(b"day-350").hexdigest(),
            }
        }
        assert mirror.ensure_local(path) is True
        assert path.read_bytes() == b"day-351"

    def test_listing_merges_published_names_without_downloading(self, remote) -> None:
        derived, publish, _, calls = remote
        publish({f"store/P/v/v_{y}.parquet": b"x" for y in (2024, 2025, 2026)})
        found = mirror.listed(derived / "store/P/v", "v_*.parquet")
        assert [p.name for p in found] == ["v_2024.parquet", "v_2025.parquet", "v_2026.parquet"]
        assert all("parquet" not in call for call in calls)


_ANSWER_SCRIPT = r"""
import datetime as dt, hashlib, json, sys
from pathlib import Path
real_derived = Path(sys.argv[1])
mirrored = len(sys.argv) > 2
if mirrored:
    from earth_agent.data import mirror
    files = {}
    for product in ("GPM_3IMERGDL", "M2SDNXSLV"):
        for f in sorted((real_derived / "store" / product).rglob("*.parquet")):
            files[f.relative_to(real_derived).as_posix()] = f
    manifest = {"files": [
        {"path": r, "size": f.stat().st_size, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
        for r, f in files.items()]}
    by_asset = {mirror.asset_name(r): f for r, f in files.items()}
    fetched = []
    def download(url):
        name = url.rsplit("/", 1)[1]
        fetched.append(name)
        return json.dumps(manifest).encode() if name == "manifest.json" else by_asset[name].read_bytes()
    mirror._download = download
from earth_agent.agent.compose import compose
from earth_agent.agent.refuse import decide
out = []
for q in sys.stdin.read().splitlines():
    a = compose(decide(q, today=dt.date(2026, 12, 18)))
    out.append([a.ok, a.reason_code, a.prose, a.facts,
                [[p.date.isoformat(), p.value] for p in a.chart_data],
                a.provenance.doi if a.provenance else None,
                str(a.provenance.data_cutoff) if a.provenance else None])
print(json.dumps({"answers": out, "fetched": len(fetched) if mirrored else 0}))
"""

QUESTIONS = [
    "How much rain fell in Surat district during the 2023 monsoon?",
    "Was the 2024 monsoon in Latur wetter or drier than the 10-year average?",
    "How much rain did Kerala get during the 2022 monsoon?",
    "Minimum temperature in Shimla in January 2023.",
    "Rainfall in Cuttack during kharif 2021 compared with the previous 20 years.",
]


@pytest.mark.store
def test_answers_from_an_empty_data_dir_through_the_mirror_are_identical(tmp_path) -> None:
    """The deployment's real situation: no local store at all, every file
    fetched (and SHA-256 checked) through the mirror. Same bytes must mean the
    same answers - prose, facts, every chart point, provenance and cut-off."""
    import os
    import subprocess
    import sys

    real = get_settings().derived_dir
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("EARTH_AGENT_")}

    def run(env: dict, *extra: str) -> dict:
        result = subprocess.run(
            [sys.executable, "-c", _ANSWER_SCRIPT, str(real), *extra],
            input="\n".join(QUESTIONS),
            capture_output=True,
            text=True,
            timeout=300,
            env={**base_env, **env},
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    local = run({"EARTH_AGENT_DATA_DIR": str(real.parent)})
    mirrored = run(
        {"EARTH_AGENT_DATA_DIR": str(tmp_path / "data"), "EARTH_AGENT_STORE_URL": BASE},
        "mirror",
    )
    assert mirrored["answers"] == local["answers"]
    assert any(a[0] for a in local["answers"])  # real answers were compared, not just refusals
    assert mirrored["fetched"] > 1  # and they really came through the mirror
