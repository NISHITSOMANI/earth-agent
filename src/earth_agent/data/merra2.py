"""Reading a MERRA-2 daily-statistics granule's India window (task P1-08).

The temperature half of the store. Short, because the ingestion machinery is
shared - but short for reasons worth stating, since each one is a difference
from IMERG that would be a silent bug if assumed away.

**The dimension order is (time, lat, lon)** - the opposite of IMERG. The reader
checks the registry rather than trusting it, because transposing a global grid
puts India in the Pacific without raising anything.

**The fill value is 1e+15, not -9999.9.** Reading through xarray makes this moot
(fills arrive as ``NaN`` either way), which is exactly why it is easy to write a
raw reader later that masks on the wrong constant. The registry records both
products' fill values separately so no shared constant can exist.

**There is no observation-count variable.** IMERG ships ``precipitation_cnt``,
the number of valid half-hours out of 48, and the answer card uses it. MERRA-2
is a reanalysis: every cell has a value, always, because a model produced it.
That is not better coverage, it is a different kind of number, and the registry
says so as a caveat rather than letting a full-coverage figure imply confidence.

**The granule is 1.73 MB, not 32 MB.** It is still read through the same
streaming path as IMERG. At this size the range requests fetch nearly the whole
file anyway, and one code path that is slightly wasteful beats two that can
diverge.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from earth_agent.data.ingest import IngestError
from earth_agent.registry import Product, get_registry

if TYPE_CHECKING:  # pragma: no cover
    import xarray as xr

__all__ = ["MERRA2_DAILY", "Merra2Reader"]

MERRA2_DAILY = "M2SDNXSLV"


class Merra2Reader:
    """Reads one MERRA-2 daily-statistics granule's India window."""

    primary_variable = "T2MMEAN"
    count_variable = None

    def __init__(self, short_name: str = MERRA2_DAILY) -> None:
        self.product: Product = get_registry().get(short_name)
        if self.product.grid.dim_order != ("time", "lat", "lon"):
            raise IngestError(
                f"{short_name} declares dim_order {self.product.grid.dim_order}; this reader "
                "expects (time, lat, lon) and would silently mis-index another order"
            )
        # Driven by the registry, not written down here: whatever the registry
        # says this product serves is what gets ingested, so adding a variable
        # is a YAML change rather than a code change.
        self._variables = tuple(
            variable.name for variable in self.product.variables if variable.query_variable
        )
        if self.primary_variable not in self._variables:
            raise IngestError(
                f"{short_name} does not serve {self.primary_variable}; the registry has "
                f"{self._variables}"
            )

    def window(self, bbox: tuple[float, float, float, float]) -> tuple[slice, slice]:
        """Slices covering ``bbox``. Both coordinates run ascending, so plain
        coordinate slices select the right cells."""
        west, south, east, north = bbox
        return slice(south, north), slice(west, east)

    def read(self, handle: object, lat_slice: slice, lon_slice: slice) -> xr.Dataset:
        """One granule's India window, dims ``(lat, lon)``, fills as NaN, still kelvin.

        Kelvin is deliberate. Converting here would put a unit change inside the
        ingestion path, where it could be applied twice or not at all; the
        registry declares native units K and display units degC, and the
        conversion happens once, in the engine, where it is tested.
        """
        import xarray as xr

        dataset = xr.open_dataset(handle, engine="h5netcdf", decode_timedelta=False)
        try:
            missing = [name for name in self._variables if name not in dataset]
            if missing:
                raise IngestError(f"granule is missing {missing}; variables: {list(dataset)}")

            window = (
                dataset[list(self._variables)]
                .isel(time=0, drop=True)
                .sel(lat=lat_slice, lon=lon_slice)
                .transpose("lat", "lon")
            )
            if 0 in window[self.primary_variable].shape:
                raise IngestError(
                    f"the India window is empty for slices lat={lat_slice}, lon={lon_slice}; "
                    "the granule's grid is not what the registry declares"
                )
            window = window.load()
        finally:
            dataset.close()

        for name in self._variables:
            declared = self.product.variable(name)
            window[name].attrs.update(units=declared.units, long_name=declared.long_name)
        return window
