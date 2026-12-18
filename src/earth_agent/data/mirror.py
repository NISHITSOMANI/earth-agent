"""A read-through mirror of the derived store, for hosts that cannot carry it (P4-13, ADR 0036).

The deployed API function has a 225 MB size limit, and the derived store alone
is 137 MB. So on the host the store is not bundled; it is published as GitHub
release assets (``tools/publish_store.py``) and fetched on demand:

* ``manifest.json`` lists every published file by its path relative to the
  derived directory (``store/GPM_3IMERGDL/precipitation/precipitation_2023.parquet``,
  ``freshness/M2SDNXSLV.json``, ...), with its size and SHA-256.
* :func:`ensure_local` downloads a listed file the first time it is needed,
  **verifies its SHA-256 against the manifest** and writes it into the local
  derived directory atomically. Every later read is a plain local file read,
  so the engine is unchanged: same files, same bytes, same numbers.
* :func:`listed` answers "which files match this pattern" from the manifest,
  for the one place the engine lists a directory (the latest year held).
* The manifest is re-read at most every :data:`MANIFEST_TTL_SECONDS`; a cached
  file whose published hash has since changed (the current year's file grows
  every night) is fetched again on its next use.

With no ``store_url`` configured - development, CI, the ingestion machine -
every function here is a no-op and the local store is used as it always was.
A file that is neither local nor listed is simply absent, exactly as a missing
local file was before: the engine's own "store does not cover this" handling
applies, never a guess.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
import urllib.request
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

__all__ = [
    "MANIFEST_NAME",
    "MANIFEST_TTL_SECONDS",
    "MirrorError",
    "asset_name",
    "ensure_local",
    "listed",
]

log = logging.getLogger("earth_agent.data.mirror")

MANIFEST_NAME = "manifest.json"
MANIFEST_TTL_SECONDS = 3600
_TIMEOUT_SECONDS = 30

_lock = threading.Lock()
_manifest: dict[str, dict] | None = None
_manifest_at = 0.0
#: relative path -> sha256 of the copy this process downloaded
_fetched: dict[str, str] = {}


class MirrorError(RuntimeError):
    """A published file could not be fetched, or did not match its manifest."""


def asset_name(relative: str) -> str:
    """Release assets are a flat namespace: ``a/b/c.parquet`` -> ``a__b__c.parquet``."""
    return relative.replace("/", "__")


def _settings():
    from earth_agent.config import get_settings

    return get_settings()


def _base_url() -> str | None:
    url = _settings().store_url
    return url.rstrip("/") if url else None


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "earth-agent-store-mirror"})
    with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
        return response.read()


def _current_manifest(*, force: bool = False) -> dict[str, dict] | None:
    global _manifest, _manifest_at
    base = _base_url()
    if base is None:
        return None
    with _lock:
        if force or _manifest is None or time.monotonic() - _manifest_at > MANIFEST_TTL_SECONDS:
            try:
                payload = json.loads(_download(f"{base}/{MANIFEST_NAME}"))
            except Exception as error:
                if _manifest is None:
                    raise MirrorError(f"could not read the store manifest: {error}") from error
                # Keep serving from the manifest we have; a blip is not an outage.
                log.warning("store manifest refresh failed, keeping the previous one: %s", error)
            else:
                _manifest = {entry["path"]: entry for entry in payload["files"]}
            _manifest_at = time.monotonic()
        return _manifest


def _relative(path: Path) -> str | None:
    try:
        return PurePosixPath(
            Path(path).resolve().relative_to(_settings().derived_dir.resolve())
        ).as_posix()
    except ValueError:
        return None


def ensure_local(path: Path) -> bool:
    """Make ``path`` (inside the derived directory) present locally if it is published.

    Returns whether the file now exists. Without a mirror configured this is
    just ``path.is_file()``.
    """
    path = Path(path)
    manifest = _current_manifest()
    if manifest is None:
        return path.is_file()
    relative = _relative(path)
    if relative is None or relative not in manifest:
        return path.is_file()
    if path.is_file() and _fetched.get(relative) == manifest[relative]["sha256"]:
        return True
    try:
        _fetch(relative, path, manifest[relative])
    except MirrorError:
        # The publisher uploads data files before the manifest, so a reader
        # holding the previous manifest can meet a file that was just
        # replaced. Re-read the manifest once and try again before failing.
        manifest = _current_manifest(force=True) or {}
        if relative not in manifest:
            return path.is_file()
        _fetch(relative, path, manifest[relative])
    return True


def _fetch(relative: str, path: Path, entry: dict) -> None:
    data = _download(f"{_base_url()}/{asset_name(relative)}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != entry["sha256"] or len(data) != entry["size"]:
        raise MirrorError(
            f"{relative}: downloaded {len(data)} bytes with sha256 {digest[:12]}..., "
            f"but the manifest promises {entry['size']} bytes with {entry['sha256'][:12]}..."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".part")
    with os.fdopen(handle, "wb") as out:
        out.write(data)
    os.replace(temporary, path)  # atomic: a reader never sees half a file
    _fetched[relative] = digest


def listed(directory: Path, pattern: str) -> list[Path]:
    """Files in ``directory`` matching ``pattern``: local ones, plus published ones.

    Paths only - nothing is downloaded until :func:`ensure_local` is asked for it.
    """
    directory = Path(directory)
    found = {p for p in directory.glob(pattern) if p.is_file()}
    manifest = _current_manifest()
    relative_dir = _relative(directory)
    if manifest is not None and relative_dir is not None:
        root = _settings().derived_dir
        for relative in manifest:
            parent, _, name = relative.rpartition("/")
            if parent == relative_dir and fnmatch(name, pattern):
                found.add(root / relative)
    return sorted(found)


def _reset_for_tests() -> None:
    global _manifest, _manifest_at
    with _lock:
        _manifest, _manifest_at = None, 0.0
        _fetched.clear()
