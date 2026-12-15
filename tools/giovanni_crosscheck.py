#!/usr/bin/env python3
"""Independent cross-check of the Surat ground truth against NASA Giovanni (task P1-11).

    python tools/giovanni_crosscheck.py

The Phase 0 ground truth (1333.26 mm, Surat district, 2023 monsoon) is our own
reference implementation checking our own derived store, which cannot settle
whether the NUMBER is right - only whether the two paths agree. This is the
independent check: NASA's own Giovanni/Harmony averaging service, a different
code path over a different access pattern, computing a different but related
quantity.

**Giovanni cannot average over a district polygon.** Its shape menu has
countries, US states and watersheds, no Indian districts and no shapefile
upload. So it cannot be asked for "Surat district" directly. The bridge is to
compute FOUR numbers over the same 88-cell bounding box, not two:

    A = our polygon mean, cos-weighted           (the existing gold value, 1333.26 mm)
    B = our bbox mean, cos-weighted               (same code, same data, different region)
    C = our bbox mean, unweighted                 (isolates the cos(latitude) term)
    D = Giovanni/Harmony's bbox mean               (independent code, independent data path)

D vs B is the only true verification: same region, same weighting, independent
code and an independent data path. B vs C isolates the cos(latitude) term,
which Giovanni's own documentation says it applies too, and which across
Surat's 0.7 degrees of latitude bounds any weighting disagreement at ~0.24%  -
nowhere near large enough to explain a real mismatch. A vs B is NOT an error:
it is the honest cost of a polygon covering 45% of its own bounding box, and it
is reported as a number, not folded into a tolerance.

**The bbox matters more than it looks.** Giovanni includes a cell only when its
CENTRE falls strictly inside the requested box - the upper edge is exclusive in
practice, not just in theory. Passing Surat's exact polygon bounds
(72.5975, 20.8156, 73.6991, 21.5693) sits no edge on a cell centre and yields
the intended 88 cells; a bbox deliberately snapped to cell edges
(72.65, 20.85, 73.65, 21.55) silently drops a whole column and yields 80. This
was found by driving Giovanni directly and checking the cell count, not assumed.

Needs Earthdata Login (~/_netrc). Harmony jobs are asynchronous; this polls.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import numpy as np

from earth_agent.config import get_settings

SHORT_NAME = "GPM_3IMERGDL"
CONCEPT_ID = "C2723754859-GES_DISC"  # GPM_3IMERGDL v07, read from CMR (P1-01)
DOI = "10.5067/GPM/IMERGDL/DAY/07"

DISTRICT = "Surat"
PERIOD_START = dt.date(2023, 6, 1)
PERIOD_END = dt.date(2023, 9, 30)

# Surat's exact polygon bounds (not snapped to a cell edge, which Giovanni's
# "centre strictly inside" rule would then exclude). Read from the boundary
# file; hard-coded here only as the value this script was verified against.
BBOX_EXACT = (72.5975, 20.8156, 73.6991, 21.5693)

HARMONY_BASE = "https://harmony.earthdata.nasa.gov"
USER_AGENT = "earth-agent giovanni-crosscheck (P1-11, contact via the project repository)"


def ground_truth() -> dict:
    from earth_agent.paths import REPO_ROOT

    path = REPO_ROOT / "docs" / "research" / "ground-truth-surat-2023.json"
    if not path.is_file():
        sys.exit(f"missing {path}; this is the Phase 0 reference value (A)")
    return json.loads(path.read_text(encoding="utf-8"))


def district_geometry():
    import pyarrow.parquet as pq
    from shapely import from_wkb

    boundaries = get_settings().boundaries_dir / "LGD_Districts.parquet"
    if not boundaries.is_file():
        sys.exit(f"missing {boundaries}; needed to re-read Surat's polygon")
    table = pq.read_table(boundaries)
    row = next(r for r in table.to_pylist() if r["dtname"] == DISTRICT and r["stname"] == "GUJARAT")
    return from_wkb(row["geometry"])


def compute_abc(geometry, bbox: tuple[float, float, float, float]) -> dict:
    """A, B, C: our own code, over the polygon and over the bbox, weighted and not.

    Streams the same granules tools/ground_truth.py uses, so this shares data
    access with the existing gold value but shares NO averaging code with
    Giovanni - that independence is what makes D vs B meaningful.
    """
    import earthaccess
    import xarray as xr
    from shapely import box

    from earth_agent.data.ingest import login_with_retry

    login_with_retry(strategy="netrc", persist=False)

    west, south, east, north = bbox
    margin = 0.25
    lat_slice = slice(south - margin, north + margin)
    lon_slice = slice(west - margin, east + margin)

    n_days = (PERIOD_END - PERIOD_START).days + 1
    granules = earthaccess.search_data(
        short_name=SHORT_NAME,
        version="07",
        temporal=(PERIOD_START.isoformat(), PERIOD_END.isoformat()),
        count=n_days + 10,
    )
    print(f"  granules found: {len(granules)}")

    poly_weights: list[tuple[int, int, float]] | None = None
    bbox_cells: list[tuple[int, int]] | None = None
    # Daily values only. A season total is the SUM of daily means, each with
    # its own weight denominator - accumulating a grand numerator and a grand
    # denominator across days would silently divide by the wrong thing, since
    # the weight sum is a property of the geometry, not of time.
    daily_poly: dict[str, float] = {}
    daily_bbox_weighted: dict[str, float] = {}
    daily_bbox_unweighted: dict[str, float] = {}
    started = time.time()
    processed = 0

    # Opened and read in small batches, not all at once: a batch of 20 held
    # 1.1 GB resident in Phase 0, and the unbatched version of this script grew
    # past 1 GB and was still climbing when it was killed. Each handle is
    # closed as soon as its granule is read, so memory stays bounded by the
    # batch size rather than by the length of the whole period.
    BATCH = 12
    for batch_start in range(0, len(granules), BATCH):
        batch = granules[batch_start : batch_start + BATCH]
        handles = earthaccess.open(batch)
        try:
            for granule, handle in zip(batch, handles, strict=False):
                name = granule.data_links()[0].rsplit("/", 1)[-1] if granule.data_links() else ""
                import re

                match = re.search(r"\.(\d{8})-S", name)
                if not match:
                    continue
                day = dt.datetime.strptime(match.group(1), "%Y%m%d").date()
                if not (PERIOD_START <= day <= PERIOD_END):
                    continue

                dataset = xr.open_dataset(handle, engine="h5netcdf", decode_timedelta=False)
                try:
                    grid = (
                        dataset["precipitation"]
                        .isel(time=0)
                        .sel(lat=lat_slice, lon=lon_slice)
                        .transpose("lat", "lon")
                    )
                    lats, lons, values = grid["lat"].values, grid["lon"].values, grid.values
                    values = values.copy()  # detach from the dataset before closing it
                finally:
                    dataset.close()

                if poly_weights is None:
                    res_lat, res_lon = abs(lats[1] - lats[0]), abs(lons[1] - lons[0])
                    poly_weights = []
                    bbox_cells = []
                    for i, lat in enumerate(lats):
                        for j, lon in enumerate(lons):
                            cell = box(
                                lons[j] - res_lon / 2,
                                lats[i] - res_lat / 2,
                                lons[j] + res_lon / 2,
                                lats[i] + res_lat / 2,
                            )
                            overlap = cell.intersection(geometry).area
                            if overlap > 0:
                                poly_weights.append(
                                    (i, j, overlap * float(np.cos(np.deg2rad(lat))))
                                )
                            # The centre-inside rule Giovanni documents and that
                            # was verified live: a cell counts only if ITS
                            # CENTRE sits strictly inside the bbox.
                            if west < lon < east and south < lat < north:
                                bbox_cells.append((i, j))
                    print(f"  polygon-intersecting cells: {len(poly_weights)}")
                    print(f"  bbox cells (centre-inside rule): {len(bbox_cells)}")

                day_poly_total = day_poly_weight = 0.0
                for i, j, w in poly_weights:
                    v = values[i, j]
                    if np.isnan(v):
                        continue
                    day_poly_total += float(v) * w
                    day_poly_weight += w
                if day_poly_weight:
                    daily_poly[day.isoformat()] = day_poly_total / day_poly_weight

                day_bbox_weighted_total = day_bbox_weighted_weight = 0.0
                day_bbox_unweighted_total = 0.0
                day_bbox_unweighted_n = 0
                for i, j in bbox_cells:
                    v = values[i, j]
                    if np.isnan(v):
                        continue
                    w = float(np.cos(np.deg2rad(lats[i])))
                    day_bbox_weighted_total += float(v) * w
                    day_bbox_weighted_weight += w
                    day_bbox_unweighted_total += float(v)
                    day_bbox_unweighted_n += 1
                if day_bbox_weighted_weight:
                    daily_bbox_weighted[day.isoformat()] = (
                        day_bbox_weighted_total / day_bbox_weighted_weight
                    )
                if day_bbox_unweighted_n:
                    daily_bbox_unweighted[day.isoformat()] = (
                        day_bbox_unweighted_total / day_bbox_unweighted_n
                    )

                processed += 1
                if processed % 30 == 0:
                    print(
                        f"    {processed}/{len(granules)} granules, "
                        f"{time.time() - started:.0f}s elapsed"
                    )
        finally:
            for handle in handles:
                with contextlib.suppress(Exception):
                    handle.close()

    return {
        "A_season_total_mm": sum(daily_poly.values()),
        "A_n_days": len(daily_poly),
        "A_n_cells": len(poly_weights or []),
        "B_bbox_cos_weighted_season_total_mm": sum(daily_bbox_weighted.values()),
        "B_n_days": len(daily_bbox_weighted),
        "C_bbox_unweighted_season_total_mm": sum(daily_bbox_unweighted.values()),
        "bbox_n_cells": len(bbox_cells or []),
        "daily_poly": daily_poly,
        "daily_bbox_weighted": daily_bbox_weighted,
    }


def _curl_json(args: list[str], timeout: float = 120.0) -> dict:
    import subprocess

    completed = subprocess.run(
        ["curl", "--silent", "--show-error", "--max-time", str(int(timeout)), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        raise OSError(f"curl exited {completed.returncode}: {completed.stderr.strip()}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {"_raw": completed.stdout}


def compute_d_harmony(bbox: tuple[float, float, float, float]) -> dict | None:
    """D: Harmony's CloudGiovanniAveragingService, an independent code path.

    Returns None (not an exception) when the service cannot be reached or
    authorised, because this is an optional corroborating check: the primary
    verification the acceptance criterion needs is already in A/B/C, and a
    network-dependent third-party service is the right thing to degrade
    gracefully on, not the right thing to block a report over.
    """
    west, south, east, north = bbox
    query = urllib.parse.urlencode(
        {
            "subset": [f"lat({south}:{north})", f"lon({west}:{east})"],
            "average": "area",
            "format": "text/csv",
        },
        doseq=True,
    )
    url = (
        f"{HARMONY_BASE}/{CONCEPT_ID}/ogc-api-coverages/1.0.0/"
        f"collections/precipitation/coverage/rangeset"
        f'?{query}&subset=time("{PERIOD_START}T00:00:00Z":"{PERIOD_END}T23:59:59Z")'
    )
    print(f"  Harmony request: {url[:140]}...")
    try:
        result = _curl_json(["-L", "-n", "-b", "harmony.cookies", "-c", "harmony.cookies", url])
    except OSError as exc:
        print(f"  Harmony unreachable: {exc}")
        return None

    job_url = result.get("self") or result.get("links", [{}])[0].get("href")
    if not job_url:
        print(f"  Harmony did not return a job URL: {str(result)[:300]}")
        return None

    print(f"  polling job: {job_url}")
    for _attempt in range(60):
        status = _curl_json(["-L", "-n", "-b", "harmony.cookies", job_url])
        state = status.get("status")
        if state == "successful":
            links = [
                link["href"]
                for link in status.get("links", [])
                if link.get("rel") == "data" and link.get("href", "").endswith(".csv")
            ]
            if not links:
                print("  job succeeded but no CSV link found")
                return None
            import subprocess

            csv_text = subprocess.run(
                ["curl", "--silent", "-L", "-n", "-b", "harmony.cookies", links[0]],
                capture_output=True,
                text=True,
                encoding="utf-8",
            ).stdout
            return {"csv": csv_text, "job_url": job_url}
        if state in ("failed", "canceled"):
            print(f"  Harmony job {state}: {status.get('message', '')}")
            return None
        time.sleep(5)
    print("  Harmony job did not finish within the polling budget")
    return None


def parse_harmony_csv(csv_text: str) -> dict[str, float]:
    import csv as csv_module
    import io

    daily = {}
    reader = csv_module.DictReader(io.StringIO(csv_text))
    for row in reader:
        date_field = next((v for k, v in row.items() if "time" in k.lower()), None)
        value_field = next(
            (v for k, v in row.items() if "precipitation" in k.lower() or "mean" in k.lower()), None
        )
        if date_field and value_field:
            try:
                day = dt.datetime.fromisoformat(date_field.replace("Z", "+00:00")).date()
                daily[day.isoformat()] = float(value_field)
            except ValueError:
                continue
    return daily


def main() -> int:
    truth = ground_truth()
    print(f"=== Giovanni/Harmony cross-check: {DISTRICT}, {PERIOD_START} to {PERIOD_END} ===")
    print(
        f"  gold (A, Phase 0 reference): {truth['season_total_mm']:.2f} mm, {truth['n_cells']} cells"
    )
    print(f"  bbox: {BBOX_EXACT} (polygon's exact bounds; no edge on a cell centre)\n")

    print("--- computing A, B, C (our code, over the polygon and the bbox) ---")
    geometry = district_geometry()
    abc = compute_abc(geometry, BBOX_EXACT)

    print(
        f"\n  A (polygon, cos-weighted)   {abc['A_season_total_mm']:.2f} mm  "
        f"({abc['A_n_days']} days, {abc['A_n_cells']} cells)"
    )
    print(
        f"  B (bbox, cos-weighted)      {abc['B_bbox_cos_weighted_season_total_mm']:.2f} mm  "
        f"({abc['B_n_days']} days, {abc['bbox_n_cells']} cells)"
    )
    print(f"  C (bbox, unweighted)        {abc['C_bbox_unweighted_season_total_mm']:.2f} mm")

    a, b, c = (
        abc["A_season_total_mm"],
        abc["B_bbox_cos_weighted_season_total_mm"],
        abc["C_bbox_unweighted_season_total_mm"],
    )
    print(
        f"\n  A vs B (polygon vs bbox, SAME weighting): {(b - a) / a:+.2%}  — a real quantity, not an error"
    )
    print(
        f"  B vs C (cos-weighting effect only):        {(c - b) / b:+.2%}  — expected under 0.25%"
    )

    print("\n--- A against the committed Phase 0 gold value ---")
    agree = abs(a - truth["season_total_mm"]) / truth["season_total_mm"]
    print(f"  computed here:  {a:.4f} mm")
    print(f"  committed gold: {truth['season_total_mm']:.4f} mm")
    print(f"  relative diff:  {agree:.4%}  (float precision; same method, same data)")

    print("\n--- D: Harmony's CloudGiovanniAveragingService (independent code and data path) ---")
    harmony = compute_d_harmony(BBOX_EXACT)
    if harmony is None:
        print("\n  D could not be obtained this run (see messages above).")
        print("  A/B/C stand on their own: B is the number D should be checked against")
        print("  when Harmony access is available. Re-run this script to retry D.")
        print("\n  gold_v0.yaml G01 status: still PROVISIONAL (D not obtained)")
        return 0

    daily_d = parse_harmony_csv(harmony["csv"])
    d_total = sum(daily_d.values())
    print(f"  D (Harmony, bbox, cos-weighted): {d_total:.2f} mm over {len(daily_d)} day(s)")
    d_vs_b = abs(d_total - b) / b if b else float("nan")
    print(f"  D vs B: {d_vs_b:.4%}  (gate: must be under 0.5% to verify)")

    max_daily_diff = 0.0
    for day, b_value in abc["daily_bbox_weighted"].items():
        if day in daily_d:
            max_daily_diff = max(max_daily_diff, abs(daily_d[day] - b_value))
    print(f"  max single-day |D - B| difference: {max_daily_diff:.3f} mm  (gate: under 0.5 mm)")

    verified = d_vs_b < 0.005 and max_daily_diff < 0.5
    print(
        f"\n  gold_v0.yaml G01 status: {'VERIFIED' if verified else 'still PROVISIONAL — gate not met'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
