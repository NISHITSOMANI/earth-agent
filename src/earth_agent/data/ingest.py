"""Ingestion: NASA granules in, a small India-window raster plus a ledger out.

This is the machinery both products share. The product-specific parts - how a
granule is read, which variables come out - live in :mod:`earth_agent.data.imerg`
and :mod:`earth_agent.data.merra2`; everything about *running* an ingestion is
here, because the hard parts are the same either way.

Four things this has to get right, each learned rather than assumed.

**Resumable.** A full IMERG backfill is 10,574 granules. Any run will be
interrupted - by a dropped connection, a laptop lid, a mistake. So work is done
a month at a time, each month written to a temporary file and renamed into place
only when complete, and a run begins by asking what is already there. Re-running
costs nothing for the months already done.

**Self-throttled.** No DAAC publishes a rate limit, and NASA's own guidance warns
specifically against parallelising across temporal ranges within one dataset -
which is exactly what a backfill does. Six concurrent reads is the ceiling, and
it is a ceiling, not a target.

**Memory-bounded.** ``earthaccess.open()`` held 1.1 GB resident for 20 granules
open at once, on a machine that often has under 3 GB free. Handles are opened in
small batches and closed before the next batch, and the batch size is a
parameter because the right value depends on the machine, not on the data.

**Provenance per day, not per run.** Every ingested day records the granule it
came from, that granule's version token, how many cells carried data and how
complete the day's observations were. The ledger is append-only JSONL, so a
crash mid-write loses one line rather than the file, and a question about any
published number can be traced to the bytes behind it.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from earth_agent.registry import Product

if TYPE_CHECKING:  # pragma: no cover
    import xarray as xr

__all__ = [
    "DEFAULT_CONCURRENCY",
    "READ_TIMEOUT_SECONDS",
    "DayRecord",
    "GranuleReader",
    "IngestError",
    "Ledger",
    "WindowGrid",
    "india_bbox",
    "ingest_months",
    "login_with_retry",
    "month_path",
    "months_between",
    "product_root",
]

#: Concurrent granule reads. A ceiling, not a target: no DAAC publishes a limit,
#: and NASA's guidance warns against parallelising within one dataset's time range.
DEFAULT_CONCURRENCY = 6

#: Granule handles held open at once. Twenty held 1.1 GB resident in Phase 0.
DEFAULT_BATCH = 12

#: Seconds a whole batch of granule reads may take before the stragglers are
#: abandoned. A batch of 12 at six-way concurrency normally finishes in well
#: under two minutes. A single hung HTTP read once froze an ingestion for over
#: twenty minutes with nothing written; without a bound, the unattended nightly
#: job would hang the same way, forever, and look like a quiet night.
READ_TIMEOUT_SECONDS = 600

#: Degrees of slack around the district extent, so that a cell straddling the
#: coastline is still read whole. Three IMERG cells; under half a MERRA-2 cell.
BBOX_MARGIN = 0.3


@dataclass(frozen=True, slots=True)
class _Planned:
    """One granule matched to the day it holds, before anything is read."""

    day: dt.date
    token: str
    granule_id: str
    granule: object


class IngestError(RuntimeError):
    """Raised when an ingestion cannot proceed or produced something wrong."""


@dataclass(frozen=True, slots=True)
class DayRecord:
    """Provenance for one ingested day. One line of the ledger."""

    product: str
    date: str
    granule_id: str
    version_token: str
    #: Cells inside the India window for this product's grid.
    n_cells: int
    #: Cells that carried a value rather than a fill.
    n_valid: int
    #: Mean of the product's own observation-count variable, where it has one.
    #: For IMERG this is half-hours out of 48, and a low value means the day's
    #: figure was extrapolated from partial observations.
    mean_observations: float | None
    ingested_at: str

    @property
    def day(self) -> dt.date:
        return dt.date.fromisoformat(self.date)

    @property
    def valid_fraction(self) -> float:
        return self.n_valid / self.n_cells if self.n_cells else 0.0


class Ledger:
    """Append-only provenance log, one JSON object per ingested day.

    JSONL rather than Parquet because an ingestion appends to it thousands of
    times over hours: a crash mid-write costs the last line, not the file, and
    the result can be read with ``grep`` when something has gone wrong at 2 a.m.
    P1-06 turns it into Parquet columns once it is complete.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> dict[str, DayRecord]:
        """Every recorded day, keyed by date. A later line supersedes an earlier.

        A malformed trailing line is dropped rather than raising: it is what a
        crash mid-append looks like, and refusing to start because of it would
        make the crash permanent.
        """
        if not self.path.is_file():
            return {}
        out: dict[str, DayRecord] = {}
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = DayRecord(**json.loads(line))
                except (json.JSONDecodeError, TypeError):
                    continue
                out[record.date] = record
        return out

    def append(self, records: list[DayRecord]) -> None:
        if not records:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(asdict(record), sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


@dataclass(frozen=True, slots=True)
class WindowGrid:
    """The India window on one product's grid, as actually read."""

    lats: tuple[float, ...]
    lons: tuple[float, ...]

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.lats), len(self.lons)

    @property
    def n_cells(self) -> int:
        return len(self.lats) * len(self.lons)


class GranuleReader(Protocol):
    """What ingestion needs from a product-specific reader."""

    product: Product
    #: The variable whose coverage is reported: the one an answer is built from.
    primary_variable: str
    #: The product's own observation-count variable, where it has one. IMERG's
    #: ``precipitation_cnt`` is half-hours out of 48; MERRA-2 has no equivalent.
    count_variable: str | None

    def window(self, bbox: tuple[float, float, float, float]) -> tuple[slice, slice]:
        """Latitude and longitude slices covering ``bbox`` on this product's grid."""

    def read(self, handle: object, lat_slice: slice, lon_slice: slice) -> xr.Dataset:
        """One granule's India window, as a Dataset with dims ``(lat, lon)``."""


def india_bbox(margin: float = BBOX_MARGIN) -> tuple[float, float, float, float]:
    """``(west, south, east, north)`` covering every district, plus a margin.

    Derived from the committed district index rather than written down, so that
    a boundary change moves the window instead of silently falling outside it.
    """
    from earth_agent.data.boundaries import get_district_index

    index = get_district_index()
    boxes = [d.bbox for d in index if d.bbox != (0.0, 0.0, 0.0, 0.0)]
    if not boxes:
        raise IngestError("the district index carries no bounding boxes")
    return (
        min(b[0] for b in boxes) - margin,
        min(b[1] for b in boxes) - margin,
        max(b[2] for b in boxes) + margin,
        max(b[3] for b in boxes) + margin,
    )


def product_root(short_name: str) -> Path:
    """Where this product's India-window files and ledger live."""
    from earth_agent.config import get_settings

    return get_settings().raw_dir / "india" / short_name


def month_path(short_name: str, year: int, month: int) -> Path:
    """One month of India-window data.

    A month is the unit of work: small enough that an interrupted run loses
    minutes rather than hours, large enough that 29 years is 348 files and not
    10,574.
    """
    return product_root(short_name) / str(year) / f"{short_name}_india_{year}{month:02d}.nc4"


def months_between(start: dt.date, end: dt.date) -> Iterator[tuple[int, int]]:
    """Every (year, month) touched by the range, inclusive."""
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def _month_bounds(year: int, month: int) -> tuple[dt.date, dt.date]:
    first = dt.date(year, month, 1)
    last = dt.date(year + 1, 1, 1) if month == 12 else dt.date(year, month + 1, 1)
    return first, last - dt.timedelta(days=1)


def granule_date_and_token(product: Product, granule_id: str) -> tuple[dt.date, str] | None:
    """Pull the data day and the version token out of a producer granule id.

    Returns ``None`` when the id does not match, which is a real case: a
    collection can carry granules whose names follow a different convention, and
    guessing a date for one would file a day's rainfall under the wrong date.
    """
    match = re.search(product.access.granule_id_pattern, granule_id)
    if match is None:
        return None
    try:
        day = dt.datetime.strptime(match.group("date"), product.access.date_format).date()
    except ValueError:
        return None
    return day, match.groupdict().get("token") or ""


def _expected_days(product: Product, year: int, month: int, today: dt.date) -> list[dt.date]:
    """The days this month should hold, bounded by the product's record."""
    first, last = _month_bounds(year, month)
    record_end = product.record.end or today
    first = max(first, product.record.start)
    last = min(last, record_end)
    if last < first:
        return []
    return [first + dt.timedelta(days=offset) for offset in range((last - first).days + 1)]


def _write_month(
    dataset: xr.Dataset, path: Path, product: Product, records: list[DayRecord]
) -> None:
    """Write a month's window atomically, compressed.

    Written to a temporary file in the same directory and renamed, so an
    interrupted run never leaves a half-written month that a later run would
    mistake for a complete one.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # xr.concat carries the FIRST granule's global attributes onto the whole
    # month, so a 31-day file arrives claiming EndDate 2024-07-01, one
    # InputPointer naming that day's half-hourly inputs, and one ProductionTime.
    # Every one of those is a true statement about one day presented as a fact
    # about thirty-one. They are dropped rather than corrected: per-day
    # provenance belongs in per-day variables, which is where it now is.
    dataset.attrs.clear()
    dataset.attrs.update(
        {
            "short_name": product.short_name,
            "collection_version": product.version,
            "doi": product.doi,
            "run": product.run.value,
            "quality_tier": product.quality_tier.value,
            "time_convention": product.time_convention.value,
            "time_convention_note": (
                "Each value covers a UTC day, 00:00:00 to 23:59:59 UTC. India is "
                "UTC+05:30, so a value dated D covers 05:30 IST on D to 05:30 IST on D+1."
            ),
            "version_tokens": ",".join(
                sorted({r.version_token for r in records if r.version_token})
            ),
            "ingested_at": records[-1].ingested_at if records else "",
            "produced_by": "earth_agent.data.ingest (P1-02)",
            "first_day": records[0].date if records else "",
            "last_day": records[-1].date if records else "",
            "n_days": len(records),
        }
    )
    encoding = {
        name: {"zlib": True, "complevel": 4}
        for name, variable in dataset.data_vars.items()
        if variable.dtype.kind in "fiu"
    }
    handle, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".nc4.tmp")
    os.close(handle)
    tmp = Path(tmp_name)
    try:
        dataset.to_netcdf(tmp, engine="h5netcdf", encoding=encoding)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _month_is_complete(path: Path, expected: list[dt.date], ledger: dict[str, DayRecord]) -> bool:
    """Both the file and the ledger must agree, or the month is redone.

    Checking only the file would trust a month written before a schema change;
    checking only the ledger would trust a record whose file was deleted.
    """
    if not path.is_file() or not expected:
        return False
    return all(day.isoformat() in ledger for day in expected)


def _with_retry(func, *args, attempts: int = 4, **kwargs):
    """Retry a CMR/Earthdata call through transient upstream failures.

    One of these crashed a 29-year backfill partway through on a genuine but
    transient NASA-side 502 ("Cannot get group info ... in URS"): CMR's own
    infrastructure had a brief outage, unrelated to anything this project
    controls. The backfill's month-at-a-time resume meant no progress was
    lost, but a run should not need a human to notice a crash and restart it
    by hand for a problem that clears itself in seconds. Exponential backoff,
    four attempts, capped at a few tens of seconds total - enough to ride out
    a blip, not enough to make this ingestion look alive to a monitor while it
    is actually stuck retrying a real outage forever.
    """
    import tenacity

    retrying = tenacity.Retrying(
        stop=tenacity.stop_after_attempt(attempts),
        wait=tenacity.wait_exponential(multiplier=2, min=2, max=30),
        retry=tenacity.retry_if_exception_type((RuntimeError, OSError, TimeoutError)),
        reraise=True,
    )
    return retrying(func, *args, **kwargs)


def login_with_retry(**kwargs):
    """``earthaccess.login`` through the same retry as every other CMR call.

    Login crashed a backfill on a URS connect timeout - a different failure
    mode from the search/open calls _with_retry already guarded, caught here
    for the same reason: a scheduled job should ride out a few minutes of URS
    being slow, not need a human to notice and restart it.
    """
    import earthaccess

    return _with_retry(earthaccess.login, **kwargs)


def ingest_months(
    reader: GranuleReader,
    start: dt.date,
    end: dt.date,
    *,
    concurrency: int = DEFAULT_CONCURRENCY,
    batch: int = DEFAULT_BATCH,
    bbox: tuple[float, float, float, float] | None = None,
    force: bool = False,
    newest_first: bool = False,
    today: dt.date | None = None,
    on_progress=None,
    read_timeout: float = READ_TIMEOUT_SECONDS,
) -> list[DayRecord]:
    """Ingest the India window for every month touched by ``start``..``end``.

    Returns the records written this run - empty when everything was already
    there, which is the normal result of re-running a finished backfill.
    """
    import earthaccess
    import numpy as np
    import xarray as xr

    product = reader.product
    today = today or dt.datetime.now(dt.UTC).date()
    bbox = bbox or india_bbox()
    lat_slice, lon_slice = reader.window(bbox)

    ledger = Ledger(product_root(product.short_name) / "ledger.jsonl")
    done = {} if force else ledger.read()

    written: list[DayRecord] = []
    # Newest first by default for a long backfill: an interrupted run then leaves
    # the years people actually ask about, rather than 1998 onwards.
    order = list(months_between(start, end))
    if newest_first:
        order.reverse()
    for year, month in order:
        path = month_path(product.short_name, year, month)
        expected = _expected_days(product, year, month, today)
        if not expected:
            continue
        if not force and _month_is_complete(path, expected, done):
            if on_progress:
                on_progress(year, month, len(expected), len(expected), "cached")
            continue

        # Fetch only the days not already held. The current month is the case
        # that makes this matter: it is never "complete" until it is over,
        # because the newest day or two have not been published yet. Re-reading
        # the whole month on every nightly run would be thirty wasted granule
        # reads a night, and would turn a crash twenty days into a backfill
        # month into twenty days of rework.
        held = (
            {day for day in expected if day.isoformat() in done}
            if not force and path.is_file()
            else set()
        )
        wanted = set(expected) - held
        if not wanted:
            if on_progress:
                on_progress(year, month, len(held), len(expected), "cached")
            continue

        granules = _with_retry(
            earthaccess.search_data,
            short_name=product.short_name,
            version=product.version,
            temporal=(min(wanted).isoformat(), max(wanted).isoformat()),
            count=len(wanted) + 10,
        )
        plan: list[_Planned] = []
        for granule in granules:
            granule_id = _granule_id(granule)
            parsed = granule_date_and_token(product, granule_id)
            if parsed is None:
                continue
            day, token = parsed
            if day in wanted:
                plan.append(_Planned(day=day, token=token, granule_id=granule_id, granule=granule))
        plan.sort(key=lambda item: item.day)

        if not plan:
            if on_progress:
                on_progress(year, month, 0, len(expected), "no granules")
            continue

        frames: dict[dt.date, xr.Dataset] = {}
        records: list[DayRecord] = []
        stamp = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        read_window = partial(_read_one, reader, lat_slice=lat_slice, lon_slice=lon_slice)

        for offset in range(0, len(plan), batch):
            chunk = plan[offset : offset + batch]
            handles = _with_retry(earthaccess.open, [item.granule for item in chunk])
            try:
                frames_read = _read_batch(read_window, handles, concurrency, read_timeout)
            finally:
                # Closing the handles also unblocks any read still stuck on a
                # dead socket, so an abandoned worker thread can finish.
                for handle in handles:
                    _close(handle)

            for planned, frame in zip(chunk, frames_read, strict=True):
                if frame is None:
                    continue
                frames[planned.day] = frame
                values = frame[reader.primary_variable].values
                counts = (
                    frame[reader.count_variable]
                    if reader.count_variable and reader.count_variable in frame
                    else None
                )
                records.append(
                    DayRecord(
                        product=product.short_name,
                        date=planned.day.isoformat(),
                        granule_id=planned.granule_id,
                        version_token=planned.token,
                        n_cells=int(values.size),
                        n_valid=int(np.count_nonzero(~np.isnan(values))),
                        mean_observations=(
                            float(np.nanmean(counts.values)) if counts is not None else None
                        ),
                        ingested_at=stamp,
                    )
                )

        if not frames:
            if on_progress:
                on_progress(year, month, 0, len(expected), "all reads failed")
            continue

        # Merge with whatever the month already holds, so a partial month grows
        # rather than being rebuilt. Days present in both are taken from the new
        # read: a day is only re-fetched deliberately, and when it is, the fresh
        # copy is the one that was asked for.
        if held and path.is_file():
            existing = xr.open_dataset(path, engine="h5netcdf", decode_timedelta=False).load()
            try:
                for stamp in existing.time.values:
                    day = stamp.astype("datetime64[D]").astype(dt.date)
                    if day in frames:
                        continue
                    frames[day] = existing.sel(time=stamp, drop=True).drop_vars(
                        ["version_token", "granule_id"], errors="ignore"
                    )
                    record = done.get(day.isoformat())
                    if record is not None:
                        records.append(record)
            finally:
                existing.close()

        ordered = sorted(frames)
        dataset = xr.concat([frames[day] for day in ordered], dim="time")
        dataset = dataset.assign_coords(
            time=[np.datetime64(day.isoformat(), "ns") for day in ordered]
        )
        tokens = {record.date: record.version_token for record in records}
        dataset["version_token"] = ("time", [tokens[day.isoformat()] for day in ordered])
        dataset["version_token"].attrs["long_name"] = (
            "granule-level processing version, which the CMR collection version does not capture"
        )
        granule_ids = {record.date: record.granule_id for record in records}
        dataset["granule_id"] = ("time", [granule_ids[day.isoformat()] for day in ordered])
        dataset["granule_id"].attrs["long_name"] = (
            "the producer granule this day was read from, so the file is traceable "
            "without the ledger"
        )

        _write_month(dataset, path, product, records)
        ledger.append(records)
        done.update({record.date: record for record in records})
        written.extend(records)
        if on_progress:
            on_progress(year, month, len(records), len(expected), "written")

    return written


def _read_batch(read_window, handles, concurrency: int, timeout: float) -> list:
    """Read a batch in parallel, giving up on any read still running at ``timeout``.

    A read that does not finish in time yields ``None``, exactly like a read that
    raised: the day stays out of the ledger and the next run fetches it again.
    The pool is shut down without waiting, so one stuck socket cannot hold the
    whole ingestion hostage.
    """
    pool = ThreadPoolExecutor(max_workers=concurrency)
    futures = [pool.submit(read_window, handle) for handle in handles]
    try:
        wait(futures, timeout=timeout)
        return [
            future.result() if future.done() and not future.exception() else None
            for future in futures
        ]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _granule_id(granule: object) -> str:
    """The producer granule id, however this granule object spells it.

    earthaccess returns a mapping-like object whose ``meta.native-id`` carries
    the id; falling back to the download URL's last segment covers the case
    where it does not.
    """
    if isinstance(granule, str):
        return granule
    try:
        native = granule["meta"]["native-id"]  # type: ignore[index]
    except Exception:
        native = None
    if native:
        # "GPM_3IMERGDL.07:3B-DAY-L.MS...nc4" -> the filename after the colon.
        return str(native).split(":", 1)[-1]
    try:
        links = granule.data_links()  # type: ignore[attr-defined]
    except Exception:
        links = []
    if links:
        return str(links[0]).rsplit("/", 1)[-1]
    return str(granule)


def _close(handle: object) -> None:
    with contextlib.suppress(Exception):
        handle.close()  # type: ignore[attr-defined]


#: HTTP statuses worth retrying: the server said it failed, not that the data
#: doesn't exist. A 404 or 403 means something else is wrong and retrying would
#: just waste three attempts before giving the same answer.
_RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})


def _is_transient_read_error(exc: BaseException) -> bool:
    """True for a read failure worth retrying: the server glitched, not that
    this granule is genuinely bad or missing.

    Found live, not hypothesised: a nightly update run hit a 502 from
    data.gesdisc.earthdata.nasa.gov on a granule that had read cleanly hours
    earlier during the full backfill, and on an older granule already safely in
    the store - a transient DAAC-side blip, not a corrupt or absent file. The
    byte-range read inside :func:`_read_one` had no retry of its own: only the
    CMR search/open/login calls did. That meant a few seconds of server trouble
    at exactly the moment a scheduled job ran could mark a real, available day
    as missing until the next night's run, and could falsely flag the whole
    product as STALE in between.
    """
    import aiohttp

    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status in _RETRYABLE_HTTP_STATUSES
    return isinstance(exc, (aiohttp.ClientConnectionError, OSError, TimeoutError))


def _read_one(
    reader: GranuleReader,
    handle: object,
    *,
    lat_slice: slice,
    lon_slice: slice,
) -> xr.Dataset | None:
    """Read one granule's window, returning None rather than raising.

    A single unreadable granule must not end a backfill. The day simply does not
    reach the ledger, so the next run tries it again, and the coverage report
    shows it missing rather than the store pretending it has it.

    A transient server-side failure (a 502, a dropped connection) is retried a
    few times first, bounded tightly enough that it still fits inside the
    batch's overall read timeout even if every attempt is used.
    """
    import tenacity

    try:
        retrying = tenacity.Retrying(
            stop=tenacity.stop_after_attempt(3),
            wait=tenacity.wait_exponential(multiplier=1, min=1, max=10),
            retry=tenacity.retry_if_exception(_is_transient_read_error),
            reraise=True,
        )
        return retrying(reader.read, handle, lat_slice, lon_slice)
    except Exception:
        return None
