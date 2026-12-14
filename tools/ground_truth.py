#!/usr/bin/env python3
"""Compute a district rainfall total from first principles (task P0-05).

    python tools/ground_truth.py --inspect
    python tools/ground_truth.py --district Surat --start 2023-06-01 --end 2023-09-30

This is the reference implementation everything downstream is checked against, so
it is written to be *verifiable by hand* rather than fast or general. The method
is stated in full in the output, every intermediate is printed, and nothing is
hidden behind a library call.

Method
------
For each day, the district's rainfall is the **area-weighted mean** of the IMERG
cells that intersect its polygon:

    district_mm = sum(cell_mm * w) / sum(w)
    w           = intersection_area_in_degrees_squared * cos(cell_centre_latitude)

The ``cos(latitude)`` term converts degree-squared into something proportional to
true ground area; a degree of longitude shrinks towards the poles while a degree
of latitude does not. Omitting it over-weights the northern cells of a district.

Seasonal total is then the sum of the daily district means, which is valid
because IMERG's daily variable is already ``mm/day``.

Access
------
A monsoon season is 122 global granules at ~32 MB each - 3.9 GB to compute one
number for 61 cells. Measured at roughly 3 minutes per granule, that is about six
hours.

Instead the granules are opened **lazily** over HTTP range requests
(``earthaccess.open``), and only the bytes covering the district's bounding box
are ever transferred. Measured at ~10 s per granule, an 18x improvement, and
nothing is written to disk at all.

Caveat recorded in the output, not buried here: IMERG days are **UTC**. For India
(UTC+5:30) a "1 June" value actually covers 05:30 IST on 1 June to 05:30 IST on
2 June. That shift is a property of the product, not of this script.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import earthaccess
import numpy as np
import pyarrow.parquet as pq
import xarray as xr
from shapely import box, from_wkb
from shapely.geometry.base import BaseGeometry

from earth_agent.config import get_settings

BOUNDARY_FILE = "LGD_Districts.parquet"
SHORT_NAME = "GPM_3IMERGDL"  # ADR 0005: Late is the backbone
VERSION = "07"
DOI = "10.5067/GPM/IMERGDL/DAY/07"
VARIABLE = "precipitation"


BATCH = 20  # granules opened per earthaccess.open call


def granule_date(granule) -> dt.date | None:
    """Pull the data day out of a granule's filename: ...3IMERG.20230601-S000000..."""
    name = granule.data_links()[0].rsplit("/", 1)[-1] if granule.data_links() else ""
    match = re.search(r"\.(\d{8})-S", name)
    return dt.datetime.strptime(match.group(1), "%Y%m%d").date() if match else None


def boundary_path() -> Path:
    return get_settings().boundaries_dir / BOUNDARY_FILE


def inspect_boundaries() -> None:
    """Print the boundary file's schema and a sample, before trusting any column."""
    table = pq.read_table(boundary_path())
    print(f"rows: {table.num_rows}")
    print("columns:")
    for name, typ in zip(table.schema.names, table.schema.types, strict=True):
        print(f"  {name:<24} {typ}")
    print("\nfirst 3 rows (geometry omitted):")
    cols = [c for c in table.schema.names if "geom" not in c.lower()]
    for row in table.select(cols).slice(0, 3).to_pylist():
        print(f"  {row}")


def load_district(name: str) -> tuple[BaseGeometry, dict]:
    """Find one district by name and return its geometry plus its attributes."""
    table = pq.read_table(boundary_path())
    cols = table.schema.names
    geom_col = next(c for c in cols if "geom" in c.lower())
    name_cols = [c for c in cols if c.lower() in ("district", "dtname", "name", "dist_name")]
    if not name_cols:
        name_cols = [c for c in cols if "name" in c.lower() or "dist" in c.lower()]

    data = table.to_pylist()
    matches = [
        r
        for r in data
        if any(str(r.get(c, "")).strip().casefold() == name.casefold() for c in name_cols)
    ]
    if not matches:
        candidates = sorted({str(r.get(name_cols[0], "")) for r in data})[:15]
        raise SystemExit(
            f"no district named {name!r} in column(s) {name_cols}.\nexamples present: {candidates}"
        )
    if len(matches) > 1:
        states = [r.get("state") or r.get("STATE") or r.get("state_name") for r in matches]
        print(
            f"  NOTE: {len(matches)} districts named {name!r} (states: {states}); using the first."
        )

    row = matches[0]
    geometry = from_wkb(row[geom_col])
    attrs = {k: v for k, v in row.items() if k != geom_col}
    return geometry, attrs


def cell_weights(geometry: BaseGeometry, lats: np.ndarray, lons: np.ndarray) -> list[tuple]:
    """Intersection weights for every grid cell touching the district.

    ``lats``/``lons`` are the coordinates of the **subset** actually read, so the
    returned indices are local to that window, not to the global grid.

    Returns (lat_index, lon_index, weight) with weight proportional to true area.
    """
    res_lat = float(abs(lats[1] - lats[0]))
    res_lon = float(abs(lons[1] - lons[0]))

    weights = []
    for i in range(len(lats)):
        for j in range(len(lons)):
            cell = box(
                lons[j] - res_lon / 2,
                lats[i] - res_lat / 2,
                lons[j] + res_lon / 2,
                lats[i] + res_lat / 2,
            )
            if not cell.intersects(geometry):
                continue
            overlap = cell.intersection(geometry).area
            if overlap <= 0:
                continue
            weights.append((int(i), int(j), overlap * float(np.cos(np.deg2rad(lats[i])))))
    return weights


def subset_window(geometry: BaseGeometry, margin: float = 0.25) -> tuple[slice, slice]:
    """Lat/lon slices covering the district, with a margin for partial edge cells."""
    minx, miny, maxx, maxy = geometry.bounds
    return (slice(miny - margin, maxy + margin), slice(minx - margin, maxx + margin))


def read_subset(handle, lat_sl: slice, lon_sl: slice):
    """Read only the district's window from a lazily-opened granule.

    ``handle`` is a file-like object from ``earthaccess.open``. xarray reads it
    through HTTP range requests, so only the chunks covering this window are
    transferred - roughly 10 s per granule against ~180 s to fetch the whole 32 MB
    global file.
    """
    ds = xr.open_dataset(handle, engine="h5netcdf", decode_timedelta=False)
    try:
        grid = ds[VARIABLE].isel(time=0).sel(lat=lat_sl, lon=lon_sl)
        # IMERG stores (lon, lat); transpose so [lat, lon] indexing is unambiguous.
        grid = grid.transpose("lat", "lon")
        return grid["lat"].values, grid["lon"].values, grid.values
    finally:
        ds.close()


def weighted_mean(values: np.ndarray, weights: list[tuple]) -> tuple[float, int]:
    """Area-weighted district mean, and how many cells actually contributed."""
    total = weight_sum = 0.0
    contributing = 0
    for i, j, w in weights:
        v = values[i, j]
        if np.isnan(v):  # xarray has already turned _FillValue into NaN
            continue
        total += float(v) * w
        weight_sum += w
        contributing += 1
    return (total / weight_sum if weight_sum else float("nan")), contributing


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", action="store_true", help="print the boundary schema and exit")
    parser.add_argument("--district", default="Surat")
    parser.add_argument("--start", type=dt.date.fromisoformat, default=dt.date(2023, 6, 1))
    parser.add_argument("--end", type=dt.date.fromisoformat, default=dt.date(2023, 9, 30))
    parser.add_argument("--keep", action="store_true", help="do not delete granules after use")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    if args.inspect:
        inspect_boundaries()
        return

    print(f"=== district: {args.district} ===")
    geometry, attrs = load_district(args.district)
    print(f"  bounds      {tuple(round(b, 4) for b in geometry.bounds)}")
    interesting = {
        k: v for k, v in attrs.items() if isinstance(v, (str, int, float)) and v not in (None, "")
    }
    print(f"  attributes  {json.dumps(interesting, default=str)[:300]}")

    print("\n=== authenticating ===")
    earthaccess.login(strategy="netrc", persist=False)

    n_days = (args.end - args.start).days + 1
    print(f"\n=== {SHORT_NAME} v{VERSION} | {args.start} to {args.end} ({n_days} days) ===")
    print("  streaming each granule's district window over HTTP range requests\n")

    granules = earthaccess.search_data(
        short_name=SHORT_NAME,
        version=VERSION,
        temporal=(args.start.isoformat(), args.end.isoformat()),
        count=n_days + 10,
    )
    print(f"  granules found: {len(granules)}")

    lat_sl, lon_sl = subset_window(geometry)
    weights: list[tuple] | None = None
    series: dict[str, float] = {}
    missing: list[str] = []
    started = time.time()

    for index in range(0, len(granules), BATCH):
        batch = granules[index : index + BATCH]
        handles = earthaccess.open(batch)
        for granule, handle in zip(batch, handles, strict=False):
            day = granule_date(granule)
            if day is None or not (args.start <= day <= args.end):
                continue
            try:
                lats, lons, values = read_subset(handle, lat_sl, lon_sl)
            except Exception as exc:
                print(f"  !! {day}: {type(exc).__name__}: {exc}")
                missing.append(day.isoformat())
                continue

            if weights is None:
                weights = cell_weights(geometry, lats, lons)
                print(f"  window read: {len(lats)} x {len(lons)} cells")
                print(f"  cells intersecting the district: {len(weights)}")
                print(f"  total weight: {sum(w for *_, w in weights):.6f}\n")

            value, contributing = weighted_mean(values, weights)
            series[day.isoformat()] = value
            done = len(series)
            if done % 20 == 0 or done == 1:
                rate = (time.time() - started) / done
                left = (len(granules) - done) * rate / 60
                print(
                    f"  {day}  {value:7.3f} mm  ({contributing}/{len(weights)} cells)"
                    f"   {rate:.1f}s/granule, ~{left:.0f} min left"
                )

    for offset in range(n_days):
        day = (args.start + dt.timedelta(days=offset)).isoformat()
        if day not in series and day not in missing:
            missing.append(day)

    values = np.array(list(series.values()))
    total_mm = float(np.nansum(values))
    mean_mm = float(np.nanmean(values))
    wettest = max(series, key=lambda d: series[d])

    print("\n=== GROUND TRUTH ===")
    print(f"  district          {args.district}")
    print(f"  period            {args.start} to {args.end}  ({len(series)} days with data)")
    print(f"  product           {SHORT_NAME} v{VERSION}")
    print(f"  DOI               {DOI}")
    print(f"  variable          {VARIABLE} (mm/day)")
    print("  method            area-weighted mean, cos(lat) corrected")
    print(f"  grid cells        {len(weights or [])}")
    print(f"  SEASON TOTAL      {total_mm:.2f} mm")
    print(f"  daily mean        {mean_mm:.3f} mm/day")
    print(f"  wettest day       {wettest} at {series[wettest]:.2f} mm")
    if missing:
        print(f"  MISSING DAYS      {len(missing)}: {missing[:5]}")
    print("\n  CAVEAT: IMERG days are UTC. For IST (UTC+5:30) each value covers")
    print("  05:30 on the stated day to 05:30 the next. Run type is LATE, which is")
    print("  NOT gauge-calibrated (ADR 0005).")
    print("\n  Cross-check this against Giovanni before using it as gold.")

    if args.out:
        args.out.write_text(
            json.dumps(
                {
                    "district": args.district,
                    "attributes": interesting,
                    "product": {
                        "short_name": SHORT_NAME,
                        "version": VERSION,
                        "doi": DOI,
                        "variable": VARIABLE,
                        "units": "mm/day",
                        "run": "late",
                    },
                    "period": {"start": args.start.isoformat(), "end": args.end.isoformat()},
                    "method": "area-weighted mean of intersecting cells, cos(latitude) corrected",
                    "n_cells": len(weights or []),
                    "n_days": len(series),
                    "season_total_mm": total_mm,
                    "daily_mean_mm": mean_mm,
                    "missing_days": missing,
                    "series": series,
                },
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        print(f"\n  wrote {args.out}")


if __name__ == "__main__":
    main()
