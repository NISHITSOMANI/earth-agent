#!/usr/bin/env python3
"""Spot-check MERRA-2 district temperature against IMD's gridded 1-degree field (task P1-11).

    python tools/imd_temperature_crosscheck.py --maxt-file MaxT_2023.GRD --mint-file MinT_2023.GRD

This is NOT presented as validating MERRA-2's accuracy, and the reason is
recorded rather than glossed over. P1-12's research found IMD's 1-degree
gridded temperature to be the weaker of the two candidates evaluated:

  "REJECT IMD gridded temperature for district statistics entirely. It is
  1 deg only, post-2008 it rests on about 180 stations, and for the cell
  containing Leh it reports 11.87 C on 1 Jan 2024 against IMD's own Leh
  station January mean max of 1.9 C."

So a large MERRA-2/IMD disagreement in a hilly or sparsely-gauged district is
expected and is not evidence that either product is wrong. What this script
DOES establish, honestly: whether the two broadly track each other in the
districts where both should be reasonably well resolved (plains, moderate
terrain), which is the most that a same-resolution-class gridded comparison
can respectably claim. Districts in hilly terrain are flagged, not hidden.

Format, from IMD's own published layout: raw little-endian float32, no header,
31 x 31 cells at 1 degree (lat 7.5-37.5N, lon 67.5-97.5E), one frame per day of
the year, fill sentinel 99.9 (not -999, unlike the rainfall product).
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import numpy as np

from credential_free_crosscheck import PERIOD_END, PERIOD_START, SAMPLE_DISTRICTS, agreement_stats

#: IMD's 1x1 degree temperature grid, as published - not a guess: confirmed by
#: the file's own float32 element count (365 days x 31 x 31) on 2026-12-15.
IMD_TEMP_LAT = np.arange(7.5, 7.5 + 31, 1.0)
IMD_TEMP_LON = np.arange(67.5, 67.5 + 31, 1.0)
FILL_SENTINEL = 99.9

#: Districts the research flagged as poorly resolved by a 1-degree grid -
#: hilly terrain, or (Ladakh) refused anyway and never in SAMPLE_DISTRICTS.
#: Reported separately so a wide disagreement there does not read as a MERRA-2
#: problem.
HILLY_DISTRICTS = {"kerala/wayanad", "uttarakhand/dehradun"}


def read_imd_temperature(path: Path, year: int) -> dict[str, np.ndarray]:
    """One IMD GRD file -> {date: (31, 31) array in Celsius, fill as NaN}."""
    data = np.fromfile(path, dtype="<f4")
    n_days = 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365
    expected = n_days * 31 * 31
    if data.size != expected:
        raise SystemExit(
            f"{path}: {data.size} floats, expected {expected} ({n_days} days x 31x31); "
            "the file layout does not match what this script assumes"
        )
    frames = data.reshape(n_days, 31, 31)
    frames = np.where(np.isclose(frames, FILL_SENTINEL, atol=0.01), np.nan, frames)
    start = dt.date(year, 1, 1)
    return {(start + dt.timedelta(days=i)).isoformat(): frames[i] for i in range(n_days)}


def district_series(frames: dict[str, np.ndarray], districts, geometries) -> dict[str, dict]:
    from earth_agent.data.zonal import build_weights, zonal_mean

    weights = build_weights(IMD_TEMP_LAT, IMD_TEMP_LON, districts, geometries)
    series: dict[str, dict[str, float]] = {d.district_id: {} for d in districts}
    for day, grid in frames.items():
        if not (PERIOD_START.isoformat() <= day <= PERIOD_END.isoformat()):
            continue
        result = zonal_mean(weights, grid)
        for district_id, value in result.as_dict().items():
            series[district_id][day] = value
    return series


def merra2_district_series(districts, geometries) -> dict[str, dict]:
    """Stream MERRA-2 T2MMEAN directly, independent of the derived store,
    the same way the rainfall cross-check streams IMERG directly."""
    import earthaccess
    import xarray as xr

    from earth_agent.data.ingest import READ_TIMEOUT_SECONDS, _read_batch, login_with_retry
    from earth_agent.data.zonal import build_weights, zonal_mean

    login_with_retry(strategy="netrc", persist=False)
    n_days = (PERIOD_END - PERIOD_START).days + 1
    granules = earthaccess.search_data(
        short_name="M2SDNXSLV",
        version="5.12.4",
        temporal=(PERIOD_START.isoformat(), PERIOD_END.isoformat()),
        count=n_days + 10,
    )
    print(f"  MERRA-2 granules found: {len(granules)}")

    west = min(g.bounds[0] for g in geometries.values()) - 0.5
    south = min(g.bounds[1] for g in geometries.values()) - 0.5
    east = max(g.bounds[2] for g in geometries.values()) + 0.5
    north = max(g.bounds[3] for g in geometries.values()) + 0.5

    weights = None
    series: dict[str, dict[str, float]] = {d.district_id: {} for d in districts}
    processed = 0

    def read_one(handle):
        dataset = xr.open_dataset(handle, engine="h5netcdf", decode_timedelta=False)
        try:
            grid = (
                dataset["T2MMEAN"].isel(time=0).sel(lat=slice(south, north), lon=slice(west, east))
            )
            return grid["lat"].values, grid["lon"].values, grid.values.copy()
        finally:
            dataset.close()

    import contextlib
    import re

    BATCH = 12
    for batch_start in range(0, len(granules), BATCH):
        batch = granules[batch_start : batch_start + BATCH]
        handles = earthaccess.open(batch)
        try:
            frames = _read_batch(read_one, handles, concurrency=6, timeout=READ_TIMEOUT_SECONDS)
            for granule, frame in zip(batch, frames, strict=False):
                if frame is None:
                    continue
                name = granule.data_links()[0].rsplit("/", 1)[-1] if granule.data_links() else ""
                match = re.search(r"\.(\d{8})\.nc4", name)
                if not match:
                    continue
                day = dt.datetime.strptime(match.group(1), "%Y%m%d").date()
                if not (PERIOD_START <= day <= PERIOD_END):
                    continue

                lats, lons, values = frame
                if weights is None:
                    weights = build_weights(lats, lons, districts, geometries)

                # Kelvin to Celsius, same conversion the engine will use.
                result = zonal_mean(weights, values - 273.15)
                for district_id, value in result.as_dict().items():
                    series[district_id][day.isoformat()] = value

                processed += 1
                if processed % 30 == 0:
                    print(f"    {processed}/{len(granules)} granules read")
        finally:
            for handle in handles:
                with contextlib.suppress(Exception):
                    handle.close()

    return series


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maxt-file", type=Path, required=True)
    parser.add_argument("--mint-file", type=Path, required=True)
    args = parser.parse_args()

    from earth_agent.data.boundaries import get_district_index, load_geometries

    index = get_district_index()
    districts = [index.get(d) for d in SAMPLE_DISTRICTS]
    geometries = load_geometries(district_ids=set(SAMPLE_DISTRICTS))

    print(f"=== IMD 1deg temperature vs MERRA-2, {PERIOD_START} to {PERIOD_END} ===")
    print("  NOTE: this is a coarse, same-resolution-class comparison, not a")
    print("  validation of either product's absolute accuracy. IMD's 1 degree")
    print("  grid was found unreliable in hilly terrain (P1-12 research); a")
    print("  large disagreement in a hilly district is expected, not a MERRA-2 defect.\n")

    maxt_frames = read_imd_temperature(args.maxt_file, PERIOD_START.year)
    imd_max_series = district_series(maxt_frames, districts, geometries)

    print("--- streaming MERRA-2 T2MMEAN for the same districts and period ---")
    merra2_series = merra2_district_series(districts, geometries)

    print("\n--- agreement, by district (IMD max-temp vs MERRA-2 mean-temp, degC) ---")
    print("  (comparing MAX against MEAN: the best same-source comparison available")
    print("   without MERRA-2's own T2MMAX stream, so treat correlation, not bias, as")
    print("   the informative number here)\n")
    for district in districts:
        flag = (
            " [HILLY - large disagreement expected]"
            if district.district_id in HILLY_DISTRICTS
            else ""
        )
        stats = agreement_stats(
            imd_max_series[district.district_id], merra2_series[district.district_id]
        )
        if "note" in stats:
            print(f"  {district.label:<32} {stats['note']}{flag}")
            continue
        print(
            f"  {district.label:<32} r={stats['correlation']:.3f}  "
            f"bias={stats['bias_pct']:+.1f}%  rmse={stats['rmse_mm']:.2f} degC{flag}"
        )

    print("\n--- recommendation ---")
    print("  This is a corroborating spot check, not a temperature validation suite.")
    print("  No credential-free product at adequate resolution exists for that (P1-12).")
    print("  MERRA-2's own published validation is the literature comparisons recorded")
    print("  in ADR 0014 (e.g. Goteti & Famiglietti 2024): treat those as the stronger")
    print("  evidence, and this script's agreement as a sanity check only.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
