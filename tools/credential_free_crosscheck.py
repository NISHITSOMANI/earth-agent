#!/usr/bin/env python3
"""Evaluate a credential-free alternative against IMERG Late (task P1-12).

    python tools/credential_free_crosscheck.py --imd-file path/to/ind2023_rfp25.nc

Two candidates were researched: CHIRPS and IMD gridded rainfall. Both are
genuinely credential-free - plain anonymous HTTPS, no Earthdata Login. Neither
replaces IMERG Late as the backbone, for reasons specific to each, verified
against primary sources rather than inferred:

**CHIRPS is not an independent daily product.** CHC's own README, fetched and
quoted verbatim: "Daily CHIRPS values are derived from the pentadal product.
There is no separate daily station-blending step... Agreement between [CHIRPS]
sat and IMERG is expected by construction and is not independent validation."
The internal TIFF metadata of the v3 daily "sat" product literally names its own
lineage: "/home/CHIRPS/v3.0/daily/prelim/IMERGlate-v07/...". Computing an
"agreement statistic" against it would be comparing IMERG Late against a
redistribution of IMERG Late, and reporting that as independent validation
would be the exact false-provenance claim this project exists to avoid. It is
not used here for that reason, not out of caution - the primary source rules it
out.

**IMD gridded rainfall is genuinely independent, genuinely free, and genuinely
unusable as a backbone.** This script runs the comparison that IS honest: IMD's
0.25-degree gauge-based daily rainfall against IMERG Late, over the same
district polygons, for a completed historical year. The reasons it cannot
replace IMERG Late are orthogonal to whether it agrees: the gauge-only archive
has no current-year file (rebuilt about once a year, with lags as long as 2.6
years previously observed), it reproduces rather than solves the Leh problem
(its mask follows India's claimed extent over Gilgit, Skardu and Aksai Chin, the
same unadministered territory IMERG and MERRA-2 are already flagged for), and
its licence is non-commercial-with-attribution only, never confirmed open.

Both data sources are read at the same resolution they are published at and
compared over the same district polygons using the same area-weighted zonal
method this project uses everywhere else - so a disagreement is a property of
the data, not of two different ways of asking the same question.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import numpy as np

#: Ten districts spanning coast, interior, desert, hill and northeast monsoon
#: regimes - deliberately not all wet, not all flat, and none of them refused
#: (ADR 0011) or carrying the Leh unadministered-territory caveat, since IMD's
#: mask reproduces that problem rather than settling it.
SAMPLE_DISTRICTS = [
    "gujarat/surat",  # Phase 0's own ground-truth district
    "kerala/wayanad",  # wet, mountainous, Western Ghats
    "west-bengal/kolkata",  # small, urban, few cells either way
    "madhya-pradesh/indore",  # central, mid-sized
    "maharashtra/nagpur",  # central-east, moderate monsoon
    "rajasthan/barmer",  # desert, low and erratic rainfall
    "assam/kamrup-metro",  # northeast monsoon regime
    "karnataka/bengaluru-urban",  # Deccan plateau, rain-shadow adjacent
    "kerala/thiruvananthapuram",  # coastal south, two monsoons
    "uttarakhand/dehradun",  # sub-Himalayan foothill
]

PERIOD_START = dt.date(2023, 6, 1)
PERIOD_END = dt.date(2023, 9, 30)


def read_imd(path: Path):
    """IMD's 0.25 deg daily rainfall NetCDF. Lat ascending, lon ascending, mm,
    fill -999 (not present as an attribute, so masked explicitly)."""
    import xarray as xr

    dataset = xr.open_dataset(path, engine="netcdf4", decode_times=False)
    origin = dt.date(1900, 12, 31)
    dates = [origin + dt.timedelta(days=float(t)) for t in dataset["TIME"].values]
    values = dataset["RAINFALL"].values
    values = np.where(values < -900, np.nan, values)
    return dataset["LATITUDE"].values, dataset["LONGITUDE"].values, dates, values


def imd_district_series(lats, lons, dates, values, districts, geometries):
    from earth_agent.data.zonal import build_weights, zonal_mean

    weights = build_weights(lats, lons, districts, geometries)
    series: dict[str, dict[str, float]] = {d.district_id: {} for d in districts}
    for index, day in enumerate(dates):
        if not (PERIOD_START <= day <= PERIOD_END):
            continue
        result = zonal_mean(weights, values[index])
        for district_id, value in result.as_dict().items():
            series[district_id][day.isoformat()] = value
    return series, weights


def imerg_district_series(districts, geometries):
    """Stream IMERG Late granules directly for the same period and districts,
    independent of whatever the backfill has reached so far - this script must
    give the same answer whether or not the derived store already covers 2023.
    """
    import earthaccess
    import xarray as xr

    from earth_agent.data.ingest import READ_TIMEOUT_SECONDS, _read_batch, login_with_retry
    from earth_agent.data.zonal import build_weights, zonal_mean

    login_with_retry(strategy="netrc", persist=False)
    n_days = (PERIOD_END - PERIOD_START).days + 1
    granules = earthaccess.search_data(
        short_name="GPM_3IMERGDL",
        version="07",
        temporal=(PERIOD_START.isoformat(), PERIOD_END.isoformat()),
        count=n_days + 10,
    )
    print(f"  IMERG granules found: {len(granules)}")

    west = min(g.bounds[0] for g in geometries.values()) - 0.25
    south = min(g.bounds[1] for g in geometries.values()) - 0.25
    east = max(g.bounds[2] for g in geometries.values()) + 0.25
    north = max(g.bounds[3] for g in geometries.values()) + 0.25

    weights = None
    series: dict[str, dict[str, float]] = {d.district_id: {} for d in districts}
    processed = 0

    # Opened and read in small batches, not all at once: a batch of 20 held
    # 1.1 GB resident in Phase 0, and an unbatched version of this script grew
    # past 1 GB and was still climbing when it was killed. Each handle is
    # closed as soon as its granule is read, so memory stays bounded by the
    # batch size rather than by the length of the whole period.
    def read_one(handle):
        dataset = xr.open_dataset(handle, engine="h5netcdf", decode_timedelta=False)
        try:
            grid = (
                dataset["precipitation"]
                .isel(time=0)
                .sel(lat=slice(south, north), lon=slice(west, east))
                .transpose("lat", "lon")
            )
            return grid["lat"].values, grid["lon"].values, grid.values.copy()
        finally:
            dataset.close()

    BATCH = 12
    for batch_start in range(0, len(granules), BATCH):
        batch = granules[batch_start : batch_start + BATCH]
        handles = earthaccess.open(batch)
        try:
            # Bounded, like the production ingestion path: an earlier run of
            # this script hung indefinitely on a single stuck HTTP read, with
            # nothing timing out, because this hand-written loop predated
            # READ_TIMEOUT_SECONDS. Reusing _read_batch means a future fix to
            # that bound covers this script too, instead of two places to
            # remember to fix.
            frames = _read_batch(read_one, handles, concurrency=6, timeout=READ_TIMEOUT_SECONDS)
            for granule, frame in zip(batch, frames, strict=False):
                if frame is None:
                    continue
                import re

                name = granule.data_links()[0].rsplit("/", 1)[-1] if granule.data_links() else ""
                match = re.search(r"\.(\d{8})-S", name)
                if not match:
                    continue
                day = dt.datetime.strptime(match.group(1), "%Y%m%d").date()
                if not (PERIOD_START <= day <= PERIOD_END):
                    continue

                lats, lons, values = frame
                if weights is None:
                    weights = build_weights(lats, lons, districts, geometries)

                result = zonal_mean(weights, values)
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


def agreement_stats(imd: dict[str, float], imerg: dict[str, float]) -> dict:
    """Correlation, bias and RMSE over the days both series hold a value."""
    common = sorted(set(imd) & set(imerg))
    if len(common) < 10:
        return {"n_days": len(common), "note": "too few overlapping days"}
    x = np.array([imd[d] for d in common])
    y = np.array([imerg[d] for d in common])
    correlation = (
        float(np.corrcoef(x, y)[0, 1]) if np.std(x) > 0 and np.std(y) > 0 else float("nan")
    )
    bias_pct = float((y.sum() - x.sum()) / x.sum() * 100) if x.sum() else float("nan")
    rmse = float(np.sqrt(np.mean((y - x) ** 2)))
    return {
        "n_days": len(common),
        "imd_total_mm": float(x.sum()),
        "imerg_total_mm": float(y.sum()),
        "correlation": correlation,
        "bias_pct": bias_pct,
        "rmse_mm": rmse,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--imd-file", type=Path, required=True, help="downloaded IMD yearly NetCDF")
    args = parser.parse_args()

    if not args.imd_file.is_file():
        print(f"ERROR: {args.imd_file} not found.")
        print("Download it first (anonymous, no credentials):")
        print(
            "  curl -o ind2023_rfp25.nc https://imdpune.gov.in/cmpg/Griddata/RF25/ind2023_rfp25.nc"
        )
        return 1

    from earth_agent.data.boundaries import get_district_index, load_geometries

    index = get_district_index()
    districts = [index.get(district_id) for district_id in SAMPLE_DISTRICTS]
    for district in districts:
        if not district.status.answerable:
            print(
                f"ERROR: {district.district_id} is refused ({district.status.value}); pick another"
            )
            return 1
    geometries = load_geometries(district_ids=set(SAMPLE_DISTRICTS))

    print(
        f"=== credential-free cross-check: IMD 0.25deg vs IMERG Late, {PERIOD_START} to {PERIOD_END} ==="
    )
    print(f"  districts: {len(districts)}\n")

    print("--- reading IMD (anonymous HTTPS, already downloaded) ---")
    lats, lons, dates, values = read_imd(args.imd_file)
    print(f"  grid: {len(lats)} x {len(lons)} at 0.25 degrees")
    imd_series, _imd_weights = imd_district_series(lats, lons, dates, values, districts, geometries)

    print("\n--- streaming IMERG Late (Earthdata Login) for the same period ---")
    imerg_series = imerg_district_series(districts, geometries)

    print("\n--- agreement, by district ---")
    rows = []
    for district in districts:
        stats = agreement_stats(
            imd_series[district.district_id], imerg_series[district.district_id]
        )
        rows.append((district, stats))
        if "note" in stats:
            print(f"  {district.label:<32} {stats['note']}")
            continue
        print(
            f"  {district.label:<32} r={stats['correlation']:.3f}  "
            f"bias={stats['bias_pct']:+.1f}%  rmse={stats['rmse_mm']:.2f} mm/day  "
            f"IMD={stats['imd_total_mm']:.0f}mm  IMERG={stats['imerg_total_mm']:.0f}mm"
        )

    valid = [s for _, s in rows if "correlation" in s]
    if valid:
        mean_r = np.mean([s["correlation"] for s in valid])
        mean_bias = np.mean([s["bias_pct"] for s in valid])
        print(f"\n  mean correlation: {mean_r:.3f}")
        print(f"  mean bias (IMERG vs IMD): {mean_bias:+.1f}%")

    print("\n--- recommendation (ADR 0014) ---")
    print("  KEEP the Earthdata Login dependency. Neither candidate replaces IMERG Late:")
    print("  - CHIRPS daily is not independent of IMERG (CHC's own README; not computed here)")
    print("  - IMD has no current-year data, reproduces the Leh problem, and its licence")
    print("    is non-commercial-with-attribution only")
    print("  IMD remains useful as a historical (completed-year only) validation reference,")
    print("  which is what this script just demonstrated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
