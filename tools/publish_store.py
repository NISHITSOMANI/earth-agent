#!/usr/bin/env python3
"""Publish the served part of the derived store as GitHub release assets (P4-13, ADR 0036).

    python tools/publish_store.py                 # dry run: what would change
    python tools/publish_store.py --apply         # upload changed files, then the manifest

The deployed API cannot carry the 137 MB store in its 225 MB function, so it
reads files on demand from a release (earth_agent.data.mirror). This tool
keeps that release in step with the local store:

* Publishes only what the API serves: each served product's Parquet files and
  its freshness report. Never raw granules, never the boundary geometry
  (ADR 0012 - statistics are not maps).
* Compares against the release's current ``manifest.json`` by SHA-256 and
  uploads only files that changed - normally one: the current year's file,
  which grows every night.
* Uploads data files first and the manifest **last**, so a reader never sees
  a manifest promising bytes that are not yet there (and the mirror re-reads
  the manifest once if it meets a file newer than its copy).

Meant to run after the nightly update (tools/update.py), on the machine that
holds the store.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from earth_agent.config import get_settings
from earth_agent.data.mirror import MANIFEST_NAME, asset_name

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SERVED_PRODUCTS = ("GPM_3IMERGDL", "M2SDNXSLV")
DEFAULT_REPO = "NISHITSOMANI/earth-agent"
DEFAULT_TAG = "store"
GH = shutil.which("gh") or r"C:\Users\NISHIT\AppData\Local\Programs\gh\gh.exe"


def served_files(derived: Path) -> list[Path]:
    files: list[Path] = []
    for product in SERVED_PRODUCTS:
        files.extend(sorted((derived / "store" / product).rglob("*.parquet")))
        freshness = derived / "freshness" / f"{product}.json"
        if freshness.is_file():
            files.append(freshness)
    return files


def build_manifest(derived: Path) -> dict:
    entries = []
    for path in served_files(derived):
        data = path.read_bytes()
        entries.append(
            {
                "path": path.relative_to(derived).as_posix(),
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return {"built_at": datetime.now(UTC).isoformat(), "files": entries}


#: What this machine last published, kept beside the store. Release downloads
#: go through release-assets.githubusercontent.com, which from the development
#: machine's network can take 20+ s to connect (found while publishing in
#: P4-13); the local record keeps a nightly publish from re-uploading
#: everything whenever that read is slow.
PUBLISHED_RECORD = ".published_manifest.json"


def published_manifest(repo: str, tag: str, derived: Path) -> dict[str, dict]:
    url = f"https://github.com/{repo}/releases/download/{tag}/{MANIFEST_NAME}"
    try:
        with urllib.request.urlopen(url, timeout=90) as response:
            return {e["path"]: e for e in json.loads(response.read())["files"]}
    except Exception as error:
        record = derived / PUBLISHED_RECORD
        if record.is_file():
            print(f"(could not read the published manifest - {error}; using the local record)")
            return {e["path"]: e for e in json.loads(record.read_text(encoding="utf-8"))["files"]}
        return {}


def gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([GH, *args], capture_output=True, text=True, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--tag", default=DEFAULT_TAG)
    parser.add_argument("--apply", action="store_true", help="actually upload (default: dry run)")
    args = parser.parse_args()

    derived = get_settings().derived_dir
    manifest = build_manifest(derived)
    published = published_manifest(args.repo, args.tag, derived)
    changed = [
        entry
        for entry in manifest["files"]
        if published.get(entry["path"], {}).get("sha256") != entry["sha256"]
    ]
    total = sum(e["size"] for e in manifest["files"])
    print(f"{len(manifest['files'])} served files, {total / 1e6:.1f} MB; {len(changed)} changed")
    for entry in changed[:20]:
        print(f"  {entry['path']}  ({entry['size'] / 1e6:.2f} MB)")
    if len(changed) > 20:
        print(f"  ... and {len(changed) - 20} more")
    if not args.apply:
        print("\nDry run. Add --apply to upload.")
        return 0

    if gh("release", "view", args.tag, "--repo", args.repo).returncode != 0:
        created = gh(
            "release",
            "create",
            args.tag,
            "--repo",
            args.repo,
            "--prerelease",
            "--title",
            "Derived store (what the deployed API serves)",
            "--notes",
            "Per-district daily statistics the deployed API reads on demand (ADR 0036): "
            "GPM IMERG Late rainfall and MERRA-2 temperature, area-weighted over LGD district "
            "boundaries. Derived from NASA data; boundary geometry is not included (ADR 0012). "
            "Updated by tools/publish_store.py; manifest.json lists every file's SHA-256.",
        )
        if created.returncode != 0:
            print(created.stderr)
            return 1

    with tempfile.TemporaryDirectory() as staging:
        staged = []
        for entry in changed:
            target = Path(staging) / asset_name(entry["path"])
            shutil.copyfile(derived / entry["path"], target)
            staged.append(str(target))
        for start in range(0, len(staged), 20):  # data files first...
            batch = staged[start : start + 20]
            result = gh("release", "upload", args.tag, *batch, "--repo", args.repo, "--clobber")
            if result.returncode != 0:
                print(result.stderr)
                return 1
            print(f"  uploaded {start + len(batch)}/{len(staged)}")
        manifest_path = Path(staging) / MANIFEST_NAME  # ...the manifest last
        manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        result = gh(
            "release", "upload", args.tag, str(manifest_path), "--repo", args.repo, "--clobber"
        )
        if result.returncode != 0:
            print(result.stderr)
            return 1
    (derived / PUBLISHED_RECORD).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"Published. Mirror URL: https://github.com/{args.repo}/releases/download/{args.tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
