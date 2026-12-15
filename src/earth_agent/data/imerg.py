"""Reading an IMERG daily granule's India window (task P1-02).

Everything specific to IMERG lives here. Three details matter enough to be the
reason this file exists at all.

**The dimension order is (time, lon, lat).** MERRA-2 is the other way round.
Indexing one as if it were the other transposes India onto the Pacific and
raises nothing, so the array is transposed to ``(lat, lon)`` on the way out and
the registry's declared ``dim_order`` is checked against the file.

**Fill values are masked by xarray, not by us.** The raw ``_FillValue`` is
``-9999.9`` stored as float32, which is ``-9999.900390625`` in float64, so a
test like ``arr == -9999.9`` silently masks nothing. Opening through xarray with
the default ``mask_and_scale=True`` has already turned fills into ``NaN`` before
any of our code sees them, so the only correct test downstream is ``isnan``.

**The bytes are streamed, not downloaded.** A granule is about 32 MB global and
the India window is 0.384 MB. ``earthaccess.open()`` gives a file-like object
that xarray reads over HTTP range requests, so only the chunks covering India
cross the network: about 11 seconds per granule against about 180 to fetch the
whole file. Over 10,574 granules that is the difference between six hours and
three weeks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from earth_agent.data.ingest import IngestError
from earth_agent.registry import Product, get_registry

if TYPE_CHECKING:  # pragma: no cover
    import xarray as xr

__all__ = ["IMERG_FINAL", "IMERG_LATE", "ImergReader"]

IMERG_LATE = "GPM_3IMERGDL"
IMERG_FINAL = "GPM_3IMERGDF"


class ImergReader:
    """Reads one IMERG daily granule's India window.

    Works for both the Late and the Final run: they differ in filename and in
    calibration, not in shape, and the registry holds both differences.
    """

    primary_variable = "precipitation"
    count_variable = "precipitation_cnt"

    def __init__(self, short_name: str = IMERG_LATE) -> None:
        self.product: Product = get_registry().get(short_name)
        if self.product.grid.dim_order != ("time", "lon", "lat"):
            raise IngestError(
                f"{short_name} declares dim_order {self.product.grid.dim_order}; this reader "
                "transposes from (time, lon, lat) and would silently mis-index another order"
            )
        self._variables = (self.primary_variable, self.count_variable)

    def window(self, bbox: tuple[float, float, float, float]) -> tuple[slice, slice]:
        """Slices covering ``bbox``, in coordinate values, not indices.

        IMERG's latitude and longitude both run ascending, so a plain ``slice``
        over coordinate values selects the right cells. Returning coordinate
        slices rather than index slices means this does not have to know the
        grid's origin, and a grid change would show up as a wrong cell count
        rather than as a silently shifted window.
        """
        west, south, east, north = bbox
        return slice(south, north), slice(west, east)

    def read(self, handle: object, lat_slice: slice, lon_slice: slice) -> xr.Dataset:
        """One granule's India window, with dims ``(lat, lon)`` and fills as NaN."""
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
            # .load() is what actually pulls the bytes. Doing it here, inside the
            # try, means the granule handle is still open when the read happens
            # and closed immediately afterwards rather than at garbage-collection
            # time - which is what keeps resident memory bounded.
            window = window.load()
        finally:
            dataset.close()

        window[self.primary_variable].attrs.update(
            units=self.product.variable(self.primary_variable).units,
            long_name=self.product.variable(self.primary_variable).long_name,
        )
        window[self.count_variable].attrs.update(
            units="count",
            long_name="valid half-hourly retrievals contributing to this day, out of 48",
        )
        return window
