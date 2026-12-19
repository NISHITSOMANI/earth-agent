#!/usr/bin/env python3
"""Draw the district map the web app shows (ADR 0043).

    python tools/build_map_shapes.py            # write frontend/src/assets/india-districts.json
    python tools/build_map_shapes.py --check    # say whether the committed drawing is current

The boundary file is 34 MB of latitude and longitude and is never committed or
served (ADR 0012: the polygons are not ours to redistribute). What the browser
gets is a **drawing**: every district simplified to about a kilometre, projected
to screen coordinates and written as an SVG path, plus state and country
outlines. No coordinate in it is a latitude or a longitude.

Each district's drawing carries the hash of the polygon it was drawn from, so a
drawing made from a different boundary file than the store was computed against
is caught by ``--check`` and by the test suite, not by a reader noticing a shape
has moved.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import itertools

from earth_agent.data.boundaries import (
    BOUNDARY_ATTRIBUTION,
    BoundaryError,
    PublicationMode,
    get_district_index,
    load_geometries,
    require_publishable,
)

OUT = (
    Path(__file__).resolve().parent.parent / "frontend" / "src" / "assets" / "india-districts.json"
)

#: Bumped when the drawing's format changes.
FORMAT = 1

#: Simplification tolerance in degrees (~1.7 km): finer than a pixel at the
#: size the map is drawn, far coarser than the source.
TOLERANCE = 0.015

#: The drawing's width in SVG units; the height follows from India's extent.
WIDTH = 2000.0

#: Equirectangular projection, x scaled by cos(23.5 deg) so India is not stretched.
PARALLEL = 23.5


def _projector(bounds: tuple[float, float, float, float]):
    xmin, ymin, xmax, ymax = bounds
    kx = math.cos(math.radians(PARALLEL))
    scale = WIDTH / ((xmax - xmin) * kx)
    height = (ymax - ymin) * scale

    def project(lon: float, lat: float) -> tuple[float, float]:
        return ((lon - xmin) * kx * scale, (ymax - lat) * scale)

    return project, height


def _path(geometry, project) -> str:
    """An SVG path for a (multi)polygon: one subpath per ring.

    Whole SVG units (a twentieth of a percent of the map's width), each point
    written relative to the one before, which is what keeps 785 districts
    small enough to send to a phone.
    """
    polygons = getattr(geometry, "geoms", [geometry])
    parts: list[str] = []
    for polygon in polygons:
        if polygon.is_empty or polygon.geom_type != "Polygon":
            continue
        for ring in (polygon.exterior, *polygon.interiors):
            cells: list[tuple[int, int]] = []
            for lon, lat in ring.coords:
                x, y = project(lon, lat)
                cell = (round(x), round(y))
                if not cells or cell != cells[-1]:
                    cells.append(cell)
            if len(cells) < 4:
                continue
            x0, y0 = cells[0]
            steps = [f"{b[0] - a[0]} {b[1] - a[1]}" for a, b in itertools.pairwise(cells)]
            parts.append(f"M{x0} {y0}l" + " ".join(steps) + "z")
    return "".join(parts).replace(" -", "-")


def build() -> dict:
    require_publishable(PublicationMode.MAP)
    import shapely

    index = get_district_index()
    geometries = load_geometries()
    known = {d.district_id for d in index}
    unexpected = sorted(set(geometries) - known)
    if unexpected:
        raise BoundaryError(f"the boundary file has districts the index does not: {unexpected[:5]}")

    union = shapely.union_all(list(geometries.values()))
    project, height = _projector(union.bounds)

    districts = []
    by_state: dict[str, list] = {}
    for district in index:
        geometry = geometries.get(district.district_id)
        if geometry is None:
            continue  # MISSING: a district created after the file; drawn nowhere
        simple = shapely.simplify(geometry, TOLERANCE, preserve_topology=True)
        districts.append(
            {
                "id": district.district_id,
                "name": district.name,
                "state": district.state,
                "hash": district.geometry_hash,
                "d": _path(simple, project),
            }
        )
        by_state.setdefault(district.state, []).append(geometry)

    states = []
    for state, parts in sorted(by_state.items()):
        outline = shapely.simplify(shapely.union_all(parts), TOLERANCE * 2, preserve_topology=True)
        states.append({"state": state, "d": _path(outline, project)})
    country = shapely.simplify(union, TOLERANCE * 2, preserve_topology=True)

    return {
        "format": FORMAT,
        "width": WIDTH,
        "height": round(height),
        "projection": f"equirectangular, x scaled by cos({PARALLEL} deg)",
        "tolerance_deg": TOLERANCE,
        "boundary_vintage": index.vintage,
        "attribution": BOUNDARY_ATTRIBUTION,
        "districts": districts,
        "states": states,
        "country": _path(country, project),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare with the committed drawing")
    args = parser.parse_args()
    try:
        drawing = build()
    except BoundaryError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    text = json.dumps(drawing, separators=(",", ":"), ensure_ascii=False, default=str)
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if current.strip() != text:
            print("the committed map drawing is out of date: run tools/build_map_shapes.py")
            return 1
        print("the committed map drawing is current")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text + "\n", encoding="utf-8")
    print(
        f"wrote {OUT} - {len(drawing['districts'])} districts, {len(drawing['states'])} states, "
        f"{len(text) / 1024:.0f} KB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
