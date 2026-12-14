#!/usr/bin/env python3
"""Prove the NASA data chain works end to end (tasks P0-03 and P0-06).

    python tools/verify_earthdata.py --date 2024-07-15

Authenticates with Earthdata Login, finds one granule of each v1 product,
downloads it, opens it in xarray and reports what is actually inside: the
variable name, its units, its fill value, the grid, and the real file size.

This exists because the Phase 0 research could not measure any of it. Every NASA
endpoint redirects to Earthdata Login, so the disk budget was sized by arithmetic
alone. These are the measured numbers that confirm or replace it.

Credentials are read from ``~/_netrc`` (Windows) or ``~/.netrc``. Nothing is
printed that could expose them.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import earthaccess
import numpy as np
import xarray as xr
from earthaccess.exceptions import EulaNotAccepted

from earth_agent.config import get_settings

# India bounding box used for every subset measurement.
INDIA_BBOX = (68.0, 6.0, 98.0, 38.0)  # W, S, E, N

PRODUCTS = [
    # ADR 0005: Late is the rainfall backbone. Final stopped on 2025-09-30.
    {
        "short_name": "GPM_3IMERGDL",
        "version": "07",
        "variable": "precipitation",
        "label": "IMERG Late daily (rainfall)",
        "eula_app": "NASA GESDISC DATA ARCHIVE",
    },
    # Phase 0 findings section 4.2: daily statistics, far smaller than hourly.
    {
        "short_name": "M2SDNXSLV",
        "version": "5.12.4",
        "variable": "T2MMEAN",
        "label": "MERRA-2 daily statistics (temperature)",
        "eula_app": "NASA GESDISC DATA ARCHIVE",
    },
]


def login() -> bool:
    try:
        auth = earthaccess.login(strategy="netrc", persist=False)
    except Exception as exc:
        print(f"  FAILED: {type(exc).__name__}: {exc}")
        return False
    if not getattr(auth, "authenticated", False):
        print("  FAILED: Earthdata Login rejected the credentials in your netrc file.")
        return False
    print(f"  authenticated as {auth.username}")
    return True


def describe(path: Path, product: dict) -> dict:
    """Open the granule and report what is actually in it."""
    size_mb = path.stat().st_size / 1e6
    out: dict = {"file_mb": round(size_mb, 2), "name": path.name}
    print(f"  file         {path.name}")
    print(f"  size         {size_mb:.2f} MB (global granule)")

    ds = xr.open_dataset(path, engine="h5netcdf", decode_timedelta=False)
    try:
        var_name = product["variable"]
        if var_name not in ds.variables:
            print(f"  !! {var_name} not present. Variables: {sorted(ds.data_vars)[:12]}")
            out["error"] = f"{var_name} missing"
            return out

        var = ds[var_name]
        attrs = var.attrs
        fill = attrs.get("_FillValue", attrs.get("missing_value"))
        print(f"  variable     {var_name}  dims={dict(var.sizes)}")
        print(f"  units        {attrs.get('units', '(none declared)')}")
        print(f"  dtype        {var.dtype}")
        print(f"  fill value   {fill!r}")

        lat_name = "lat" if "lat" in ds.coords else "latitude"
        lon_name = "lon" if "lon" in ds.coords else "longitude"
        lats, lons = ds[lat_name].values, ds[lon_name].values
        res_lat = float(abs(lats[1] - lats[0]))
        res_lon = float(abs(lons[1] - lons[0]))
        print(f"  grid         {len(lats)} x {len(lons)}  ({res_lat} x {res_lon} deg)")

        w, s, e, n = INDIA_BBOX
        sub = var.sel({lat_name: slice(s, n), lon_name: slice(w, e)})
        india_cells = int(np.prod([v for k, v in sub.sizes.items() if k in (lat_name, lon_name)]))
        total_cells = len(lats) * len(lons)
        share = india_cells / total_cells
        print(
            f"  India subset {dict(sub.sizes)} = {india_cells:,} cells "
            f"({share:.2%} of {total_cells:,} global)"
        )

        # The measured number the disk budget needs.
        bytes_per_cell = var.dtype.itemsize
        india_mb = india_cells * bytes_per_cell / 1e6
        print(f"  India raw    {india_mb:.2f} MB uncompressed for this one variable/day")

        values = sub.values.astype("float64")
        if fill is not None:
            # Phase 0 finding: the IMERG fill is -9999.900390625, the float32 form
            # of -9999.9. An exact float64 comparison silently fails to mask it.
            valid = ~np.isclose(values, float(fill), rtol=0, atol=1e-3)
        else:
            valid = ~np.isnan(values)
        n_valid = int(valid.sum())
        print(f"  valid cells  {n_valid:,} / {values.size:,} ({n_valid / values.size:.1%})")
        if n_valid:
            vals = values[valid]
            print(f"  range        {vals.min():.3f} .. {vals.max():.3f}  mean {vals.mean():.3f}")

        out |= {
            "units": attrs.get("units"),
            "fill": float(fill) if fill is not None else None,
            "res_deg": [res_lat, res_lon],
            "india_cells": india_cells,
            "india_share": share,
            "india_mb_uncompressed": round(india_mb, 3),
            "valid_fraction": round(n_valid / values.size, 4),
        }
        return out
    finally:
        ds.close()


def run_product(product: dict, date: dt.date, out_dir: Path) -> dict:
    print(f"\n=== {product['label']} ===")
    print(f"  short_name   {product['short_name']}  version {product['version']}")

    results = earthaccess.search_data(
        short_name=product["short_name"],
        version=product["version"],
        temporal=(date.isoformat(), date.isoformat()),
        count=1,
    )
    if not results:
        print("  !! no granules returned for that date")
        return {"error": "no granules"}
    print(f"  granules     {len(results)} found")

    target = out_dir / product["short_name"]
    target.mkdir(parents=True, exist_ok=True)
    try:
        paths = earthaccess.download(results[:1], str(target))
    except EulaNotAccepted:
        # Authentication succeeded but the account has not authorised the archive
        # application. Phase 0 research predicted this: each DAAC requires a
        # one-time approval in the Earthdata profile, and it cannot be automated.
        print("  !! BLOCKED: the Earthdata account has not authorised this archive.")
        print(f"     Approve '{product.get('eula_app', 'the DAAC application')}' at:")
        print("     https://urs.earthdata.nasa.gov/profile -> Applications -> Authorized Apps")
        print("     This is a one-time click per DAAC and cannot be done programmatically.")
        return {"error": "eula_not_accepted", "short_name": product["short_name"]}
    if not paths:
        print("  !! download returned nothing")
        return {"error": "download failed"}

    return {"short_name": product["short_name"]} | describe(Path(paths[0]), product)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date",
        type=dt.date.fromisoformat,
        default=dt.date(2024, 7, 15),
        help="granule date, default 2024-07-15 (mid-monsoon)",
    )
    args = parser.parse_args()

    settings = get_settings()
    out_dir = settings.raw_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=== Earthdata Login ===")
    if not login():
        sys.exit(1)

    summaries = [run_product(p, args.date, out_dir) for p in PRODUCTS]

    print("\n=== measured disk budget (25 years, one variable, uncompressed) ===")
    for s in summaries:
        if "india_mb_uncompressed" in s:
            per_year = s["india_mb_uncompressed"] * 365
            print(
                f"  {s['short_name']:<14} {s['india_mb_uncompressed']:>7.3f} MB/day  "
                f"{per_year / 1000:>6.2f} GB/yr  {per_year * 25 / 1000:>6.1f} GB/25yr"
            )
    print("\nNote: these are uncompressed array sizes. Real NetCDF-4 on disk is smaller.")
    print("District aggregation reduces this enormously - the derived store holds one")
    print("number per district per day, not a grid.")


if __name__ == "__main__":
    main()
