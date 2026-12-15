"""Area-weighted zonal statistics: a grid of cells in, one number per district out.

This is where the product's central number is actually computed, so the method
is stated rather than implied::

    district_value = sum(cell_value * w) / sum(w)   over cells with data
    w              = intersection_area_deg2 * cos(cell_centre_latitude)

The ``cos(latitude)`` term converts degrees-squared into something proportional
to ground area: a degree of longitude shrinks towards the poles while a degree of
latitude does not. Omitting it over-weights a district's northern cells. Over
India, between about 7N and 37N, the factor runs from 0.99 to 0.80, so for a
north-south district like Leh it is a real correction rather than a refinement.

**The weights are computed once and cached, keyed by geometry.** The weights
depend only on the polygons and the grid, never on the data, so a 29-year
backfill does the geometry work once instead of 10,574 times. The cache key
includes every contributing district's geometry hash, so a boundary revision
invalidates it automatically - which is the whole reason P1-04 commits those
hashes.

**Only cells with data contribute, and the weight is renormalised.** A district
half-covered by fill values returns the mean of the half that had data, not a
value dragged towards zero by the half that did not - and it reports the weight
fraction that actually contributed, so an answer resting on partial coverage can
say so instead of looking identical to one that is complete.

This is the same method, deliberately spelled the same way, as
``tools/ground_truth.py``. That file is the hand-checkable reference
implementation; this one is the fast path. A test computes both and requires
them to agree, because a fast path that quietly disagrees with the reference is
worse than no fast path at all.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:  # pragma: no cover
    from shapely.geometry.base import BaseGeometry

    from earth_agent.data.boundaries import District

__all__ = [
    "WeightMatrix",
    "ZonalError",
    "ZonalResult",
    "build_weights",
    "cache_path",
    "load_weights",
    "zonal_mean",
]


class ZonalError(RuntimeError):
    """Raised when zonal statistics cannot be computed, or would be meaningless."""


@dataclass(frozen=True, slots=True)
class ZonalResult:
    """One day's district values, with the coverage behind each of them."""

    #: District ids, in the weight matrix's order.
    district_ids: tuple[str, ...]
    #: Area-weighted mean per district. NaN where no cell carried data.
    values: np.ndarray
    #: Cells that actually contributed to each district.
    n_contributing: np.ndarray
    #: Cells intersecting each district at all. The honesty number for a
    #: coarse grid: a district resting on one cell must be able to say so.
    n_cells: np.ndarray
    #: Fraction of each district's total weight that carried data. 1.0 is full
    #: coverage; anything less means the mean is of a partial district.
    weight_fraction: np.ndarray

    def __len__(self) -> int:
        return len(self.district_ids)

    def as_dict(self) -> dict[str, float]:
        return dict(zip(self.district_ids, (float(v) for v in self.values), strict=True))


@dataclass(frozen=True, slots=True)
class WeightMatrix:
    """Which cells make up each district, and how much each one counts.

    Stored in compressed-sparse-row form: ``indptr[i]:indptr[i+1]`` slices
    ``cells`` and ``weights`` for district ``i``. Dense would be 785 x 92,082
    floats - 289 MB to hold about 130,000 non-zero values.
    """

    district_ids: tuple[str, ...]
    indptr: np.ndarray
    cells: np.ndarray  # flat index into the (lat, lon) grid
    weights: np.ndarray
    lats: np.ndarray
    lons: np.ndarray
    #: Geometry hash per district at build time. The cache key, and the record
    #: of exactly which polygons produced every number downstream.
    geometry_hashes: tuple[str, ...]

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.lats), len(self.lons)

    @property
    def n_districts(self) -> int:
        return len(self.district_ids)

    def cells_for(self, district_id: str) -> int:
        index = self.district_ids.index(district_id)
        return int(self.indptr[index + 1] - self.indptr[index])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            path,
            district_ids=np.array(self.district_ids),
            indptr=self.indptr,
            cells=self.cells,
            weights=self.weights,
            lats=self.lats,
            lons=self.lons,
            geometry_hashes=np.array(self.geometry_hashes),
        )

    @classmethod
    def load(cls, path: Path) -> WeightMatrix:
        with np.load(path, allow_pickle=False) as data:
            return cls(
                district_ids=tuple(str(x) for x in data["district_ids"]),
                indptr=data["indptr"],
                cells=data["cells"],
                weights=data["weights"],
                lats=data["lats"],
                lons=data["lons"],
                geometry_hashes=tuple(str(x) for x in data["geometry_hashes"]),
            )


def _grid_key(lats: np.ndarray, lons: np.ndarray) -> str:
    """A short fingerprint of the grid the weights were built against."""
    digest = hashlib.blake2s(digest_size=8)
    digest.update(np.ascontiguousarray(lats, dtype="float64").tobytes())
    digest.update(np.ascontiguousarray(lons, dtype="float64").tobytes())
    return digest.hexdigest()


def _boundary_key(geometry_hashes: tuple[str, ...]) -> str:
    digest = hashlib.blake2s(digest_size=8)
    for value in geometry_hashes:
        digest.update(value.encode())
        digest.update(b"\x00")
    return digest.hexdigest()


def cache_path(
    short_name: str, lats: np.ndarray, lons: np.ndarray, geometry_hashes: tuple[str, ...]
) -> Path:
    """Where the weights for this grid and these polygons live.

    Both halves of the key matter. The grid changes if the ingestion window
    moves; the geometry hashes change if a district is redrawn. Either one would
    make cached weights wrong in a way no exception would catch.
    """
    from earth_agent.config import get_settings

    name = f"{short_name}_{_grid_key(lats, lons)}_{_boundary_key(geometry_hashes)}.npz"
    return get_settings().derived_dir / "weights" / name


def build_weights(
    lats: np.ndarray,
    lons: np.ndarray,
    districts: list[District],
    geometries: dict[str, BaseGeometry],
    *,
    res_lat: float | None = None,
    res_lon: float | None = None,
) -> WeightMatrix:
    """Intersect every district with the grid and record the weights.

    Done with shapely's vectorised operations over each district's candidate
    cells rather than a Python loop over all 92,082 of them: the candidates come
    from the district's bounding box, which for a typical district is a few
    hundred cells rather than the whole country.
    """
    import shapely

    lats = np.asarray(lats, dtype="float64")
    lons = np.asarray(lons, dtype="float64")
    if lats.size < 2 or lons.size < 2:
        raise ZonalError("the grid needs at least two cells in each direction")

    res_lat = float(res_lat if res_lat is not None else abs(lats[1] - lats[0]))
    res_lon = float(res_lon if res_lon is not None else abs(lons[1] - lons[0]))
    n_lon = lons.size

    # cos(latitude) per row, computed once: the whole point of the correction is
    # that it varies down the grid, and over India it runs 0.99 to 0.80.
    cos_lat = np.cos(np.deg2rad(lats))

    indptr = np.zeros(len(districts) + 1, dtype="int64")
    all_cells: list[np.ndarray] = []
    all_weights: list[np.ndarray] = []

    for position, district in enumerate(districts):
        geometry = geometries.get(district.district_id)
        if geometry is None:
            indptr[position + 1] = indptr[position]
            continue
        if not geometry.is_valid:
            # An invalid polygon makes shapely's intersection area meaningless
            # rather than raising, so it is repaired explicitly and visibly.
            geometry = shapely.make_valid(geometry)

        minx, miny, maxx, maxy = geometry.bounds
        lat_lo = max(0, int(np.searchsorted(lats, miny - res_lat)) - 1)
        lat_hi = min(lats.size, int(np.searchsorted(lats, maxy + res_lat)) + 1)
        lon_lo = max(0, int(np.searchsorted(lons, minx - res_lon)) - 1)
        lon_hi = min(lons.size, int(np.searchsorted(lons, maxx + res_lon)) + 1)
        if lat_lo >= lat_hi or lon_lo >= lon_hi:
            indptr[position + 1] = indptr[position]
            continue

        rows = np.arange(lat_lo, lat_hi)
        cols = np.arange(lon_lo, lon_hi)
        grid_rows, grid_cols = np.meshgrid(rows, cols, indexing="ij")
        grid_rows = grid_rows.ravel()
        grid_cols = grid_cols.ravel()

        boxes = shapely.box(
            lons[grid_cols] - res_lon / 2,
            lats[grid_rows] - res_lat / 2,
            lons[grid_cols] + res_lon / 2,
            lats[grid_rows] + res_lat / 2,
        )
        overlap = shapely.area(shapely.intersection(boxes, geometry))
        keep = overlap > 0
        if not keep.any():
            indptr[position + 1] = indptr[position]
            continue

        weights = overlap[keep] * cos_lat[grid_rows[keep]]
        all_cells.append(grid_rows[keep] * n_lon + grid_cols[keep])
        all_weights.append(weights)
        indptr[position + 1] = indptr[position] + int(keep.sum())

    return WeightMatrix(
        district_ids=tuple(d.district_id for d in districts),
        indptr=indptr,
        cells=(
            np.concatenate(all_cells).astype("int64") if all_cells else np.empty(0, dtype="int64")
        ),
        weights=(
            np.concatenate(all_weights).astype("float64")
            if all_weights
            else np.empty(0, dtype="float64")
        ),
        lats=lats,
        lons=lons,
        geometry_hashes=tuple(d.geometry_hash for d in districts),
    )


def load_weights(
    short_name: str,
    lats: np.ndarray,
    lons: np.ndarray,
    districts: list[District],
    geometries_loader=None,
) -> WeightMatrix:
    """The cached weights for this grid and these polygons, building them if absent."""
    hashes = tuple(d.geometry_hash for d in districts)
    path = cache_path(short_name, lats, lons, hashes)
    if path.is_file():
        cached = WeightMatrix.load(path)
        if cached.geometry_hashes == hashes and cached.shape == (len(lats), len(lons)):
            return cached
        # Reachable only on a hash collision in the filename; rebuilding is the
        # cheap, correct response, and silently using the stale file is not.
        path.unlink()

    if geometries_loader is None:
        from earth_agent.data.boundaries import load_geometries

        geometries_loader = load_geometries
    geometries = geometries_loader(district_ids={d.district_id for d in districts})
    weights = build_weights(lats, lons, districts, geometries)
    weights.save(path)
    return weights


def zonal_mean(weights: WeightMatrix, values: np.ndarray) -> ZonalResult:
    """Area-weighted district means for one day's grid.

    ``values`` is a ``(lat, lon)`` array with fills already as ``NaN`` - which
    is what reading through xarray guarantees, and why no fill-value constant
    appears anywhere in this function.
    """
    if values.shape != weights.shape:
        raise ZonalError(
            f"values are {values.shape} but the weights were built for {weights.shape}; "
            "the ingestion window and the weight cache disagree"
        )

    flat = np.asarray(values, dtype="float64").ravel()
    picked = flat[weights.cells]
    valid = ~np.isnan(picked)

    contributions = np.where(valid, picked * weights.weights, 0.0)
    valid_weights = np.where(valid, weights.weights, 0.0)

    # np.add.reduceat is the CSR row-sum: one pass, no Python loop over districts.
    # It needs non-empty segments, so empty districts are handled separately.
    counts = np.diff(weights.indptr)
    n_districts = weights.n_districts
    totals = np.zeros(n_districts)
    weight_sums = np.zeros(n_districts)
    total_weights = np.zeros(n_districts)
    n_contributing = np.zeros(n_districts, dtype="int64")

    non_empty = counts > 0
    if non_empty.any():
        # Dropping the empty districts leaves exactly the right segmentation: an
        # empty district shares its neighbour's indptr value, so the remaining
        # starts still mark every real boundary, and the final segment runs to
        # the end of the array, which is what reduceat does anyway.
        starts = weights.indptr[:-1][non_empty]
        totals[non_empty] = np.add.reduceat(contributions, starts)
        weight_sums[non_empty] = np.add.reduceat(valid_weights, starts)
        total_weights[non_empty] = np.add.reduceat(weights.weights, starts)
        n_contributing[non_empty] = np.add.reduceat(valid.astype("int64"), starts)

    with np.errstate(invalid="ignore", divide="ignore"):
        means = np.where(weight_sums > 0, totals / weight_sums, np.nan)
        fraction = np.where(total_weights > 0, weight_sums / total_weights, 0.0)

    return ZonalResult(
        district_ids=weights.district_ids,
        values=means,
        n_contributing=n_contributing,
        n_cells=counts.astype("int64"),
        weight_fraction=fraction,
    )
