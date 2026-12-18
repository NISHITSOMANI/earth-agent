"""Where the engine reads daily district values from (task P2-03).

The engine never opens a file by itself. It asks a *source* for rows, and the
source decides where they live:

* :class:`ParquetSource` reads the derived store (P1-06) through DuckDB - the
  real thing, or a small committed copy of it for the golden tests (P2-10),
  by pointing ``root`` somewhere else.
* :class:`MemorySource` holds rows handed to it, so a test can state exactly
  what the store contains and check exactly what the engine makes of it.

**A source refuses to mix provenance.** The store is one Parquet file per year,
each carrying its own provenance block. A rebuild of one year under a new
boundary vintage, collection version or method would leave the store holding
two different things under one name, and a seasonal total crossing them would
be a sum of incomparable numbers. :meth:`ParquetSource.metadata` reads the
block of every year it is asked about and raises if any provenance field
differs, rather than reporting the first file's block as if it spoke for all.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

__all__ = [
    "PROVENANCE_FIELDS",
    "DailyRow",
    "MemorySource",
    "ParquetSource",
    "Source",
    "SourceError",
]

#: Fields that must agree across every year file an answer reads.
PROVENANCE_FIELDS: tuple[str, ...] = (
    "short_name",
    "collection_version",
    "doi",
    "run",
    "variable",
    "units",
    "aggregation_over_time",
    "method",
    "boundary_source",
    "boundary_vintage",
    "time_convention",
    "schema_version",
)


class SourceError(RuntimeError):
    """The store cannot serve this request honestly."""


@dataclass(frozen=True, slots=True)
class DailyRow:
    """One district on one day, exactly as stored (native units)."""

    district_id: str
    date: dt.date
    #: ``None`` when no cell in the district had data that day. Never NaN.
    value: float | None
    n_cells: int
    n_contributing: int
    weight_fraction: float
    version_token: str


class Source(Protocol):
    short_name: str
    variable: str

    def daily(self, district_ids: Sequence[str], start: dt.date, end: dt.date) -> list[DailyRow]:
        """Rows for these districts, ``start`` to ``end`` inclusive, in (date, district) order."""
        ...

    def metadata(self, years: Iterable[int]) -> dict:
        """The shared provenance block of the year files covering ``years``."""
        ...

    def district_weights(self) -> Mapping[str, float]:
        """Each district's total zonal weight, for state means."""
        ...

    def latest_day(self) -> dt.date | None:
        """The newest day the store holds for this product and variable."""
        ...

    def day_provenance(self, start: dt.date, end: dt.date) -> list[dict]:
        """Per-day granule id, version token and ingest time, for citations."""
        ...


def _clean(value) -> float | None:
    if value is None:
        return None
    number = float(value)
    return None if math.isnan(number) else number


class ParquetSource:
    """The derived store on disk, read through DuckDB."""

    def __init__(self, short_name: str, variable: str, root: Path | None = None) -> None:
        from earth_agent.data.store import store_root

        self.short_name = short_name
        self.variable = variable
        self.root = Path(root) if root is not None else store_root()
        self._directory = self.root / short_name / variable
        self._connection = None

    # --- plumbing ---------------------------------------------------------

    def _year_path(self, year: int) -> Path:
        return self._directory / f"{self.variable}_{year}.parquet"

    def _files(self, start: dt.date, end: dt.date) -> list[Path]:
        # ensure_local is path.is_file() unless a store mirror is configured, in
        # which case a published file is fetched (SHA-256 verified) first - see
        # earth_agent.data.mirror and ADR 0036. Same bytes either way.
        from earth_agent.data.mirror import ensure_local

        return [
            path
            for year in range(start.year, end.year + 1)
            if ensure_local(path := self._year_path(year))
        ]

    def _db(self):
        if self._connection is None:
            import duckdb

            self._connection = duckdb.connect(":memory:")
        return self._connection

    # --- the protocol -----------------------------------------------------------

    def daily(self, district_ids: Sequence[str], start: dt.date, end: dt.date) -> list[DailyRow]:
        files = self._files(start, end)
        if not files or not district_ids:
            return []
        rows = (
            self._db()
            .execute(
                "SELECT CAST(district_id AS VARCHAR), date, value, n_cells, n_contributing, "
                "weight_fraction, CAST(version_token AS VARCHAR) "
                "FROM read_parquet(?, union_by_name=true) "
                "WHERE CAST(district_id AS VARCHAR) IN (SELECT unnest(?)) "
                "AND date BETWEEN ? AND ? ORDER BY date, 1",
                [[str(p) for p in files], list(district_ids), start, end],
            )
            .fetchall()
        )
        return [
            DailyRow(
                district_id=r[0],
                date=r[1],
                value=_clean(r[2]),
                n_cells=int(r[3]),
                n_contributing=int(r[4]),
                weight_fraction=float(r[5]),
                version_token=r[6] or "",
            )
            for r in rows
        ]

    def metadata(self, years: Iterable[int]) -> dict:
        from earth_agent.data.mirror import ensure_local
        from earth_agent.data.store import read_metadata

        blocks: dict[int, dict] = {}
        for year in sorted(set(years)):
            path = self._year_path(year)
            if ensure_local(path):
                blocks[year] = read_metadata(path)
        if not blocks:
            raise SourceError(
                f"the store holds no {self.short_name}/{self.variable} files for those years"
            )
        first_year, reference = next(iter(blocks.items()))
        for year, block in blocks.items():
            differing = [f for f in PROVENANCE_FIELDS if block.get(f) != reference.get(f)]
            if differing:
                raise SourceError(
                    f"the store's {year} file disagrees with its {first_year} file on "
                    f"{differing}; an answer spanning both would mix incomparable numbers. "
                    "Rebuild the store so every year shares one provenance."
                )
        return dict(reference)

    def district_weights(self) -> Mapping[str, float]:
        from earth_agent.data.store import read_district_weights

        return read_district_weights(self.short_name, root=self.root)

    def latest_day(self) -> dt.date | None:
        from earth_agent.data.mirror import ensure_local, listed

        files = listed(self._directory, f"{self.variable}_*.parquet")
        if not files or not ensure_local(files[-1]):
            return None
        return (
            self._db()
            .execute("SELECT max(date) FROM read_parquet(?)", [str(files[-1])])
            .fetchone()[0]
        )

    def day_provenance(self, start: dt.date, end: dt.date) -> list[dict]:
        from earth_agent.data.mirror import ensure_local

        path = self.root / self.short_name / "days.parquet"
        if not ensure_local(path):
            return []
        rows = (
            self._db()
            .execute(
                "SELECT date, granule_id, CAST(version_token AS VARCHAR), "
                "CAST(ingested_at AS VARCHAR) FROM read_parquet(?) "
                "WHERE date BETWEEN ? AND ? ORDER BY date",
                [str(path), start, end],
            )
            .fetchall()
        )
        return [
            {"date": r[0], "granule_id": r[1], "version_token": r[2], "ingested_at": r[3]}
            for r in rows
        ]


@dataclass
class MemorySource:
    """A store held in memory, for tests. Same contract as :class:`ParquetSource`."""

    short_name: str
    variable: str
    rows: list[DailyRow] = field(default_factory=list)
    provenance: dict = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)
    days: list[dict] = field(default_factory=list)

    def daily(self, district_ids: Sequence[str], start: dt.date, end: dt.date) -> list[DailyRow]:
        wanted = set(district_ids)
        picked = [r for r in self.rows if r.district_id in wanted and start <= r.date <= end]
        return sorted(picked, key=lambda r: (r.date, r.district_id))

    def metadata(self, years: Iterable[int]) -> dict:
        return dict(self.provenance)

    def district_weights(self) -> Mapping[str, float]:
        return dict(self.weights)

    def latest_day(self) -> dt.date | None:
        return max((r.date for r in self.rows), default=None)

    def day_provenance(self, start: dt.date, end: dt.date) -> list[dict]:
        return [d for d in self.days if start <= d["date"] <= end]
