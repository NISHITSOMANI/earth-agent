"""Climatology: what a normal day of the year looks like in a district.

An anomaly is a number minus a normal, so the normal has to be defined before
the anomaly means anything. This module defines it, and the definition is more
opinionated than it looks.

**Two kinds of baseline, because the product needs both.**

A *reference* baseline is fixed. Every answer that says "above normal" without
being told which normal uses the same twenty years, so two answers are
comparable with each other. That is what makes "15% above normal for Surat" and
"15% above normal for Thrissur" the same claim.

A *requested* baseline comes from the question - "the 10-year average", "the
previous 20 years" - and is whatever the user asked for. These cannot be
precomputed, because any pair of years is a valid request, so they are computed
from the daily store on demand. The gold questions use these, which is why they
are not an afterthought.

**The reference baseline is 2001-2020.** It is the longest decade-aligned window
that sits entirely inside both records: IMERG Late runs from 1998 and MERRA-2
from 1980. Using one period for both means a rainfall anomaly and a temperature
anomaly in the same answer refer to the same twenty years. WMO's current standard
normal is 1991-2020, which IMERG simply cannot cover - and silently substituting
a shorter window under that label would be the kind of quiet approximation this
product exists to avoid. See ADR 0013.

**A day-of-year mean is computed over a window, not a single date.** Twenty
samples of "15 June" is a noisy estimate of normal June rainfall; the same
twenty years across 15 June plus or minus five days is 220 samples of the same
season. The window is recorded with the climatology, because a normal computed
one way is not interchangeable with one computed another.

**February 29 is handled, not solved.** Keying on (month, day) rather than
day-of-year means 29 February has about five direct samples in twenty years -
too few to publish - but the window brings its neighbours in, and the sample
count is stored so an answer can decline to use a thin one.

One residual effect is worth stating rather than hiding: within about five days
of 29 February, leap years contribute one more sample than other years, so those
slots are very slightly weighted towards them. Over twenty years that is one
sample in roughly 220, on eleven days of the year. It is recorded here because
it is the kind of thing that looks like a bug when somebody finds it later.
"""

from __future__ import annotations

import datetime as dt
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

__all__ = [
    "CANONICAL_YEAR",
    "DEFAULT_BASELINE",
    "DEFAULT_WINDOW_DAYS",
    "MIN_SAMPLES",
    "MIN_YEAR_COMPLETENESS",
    "Baseline",
    "ClimatologyError",
    "canonical_slots",
    "check_coverage",
    "climatology_path",
    "daily_climatology",
    "monthly_climatology",
    "slot_of",
]

#: A leap year, used only as the canonical 366-slot calendar that every year's
#: (month, day) maps into. Nothing about 2020 matters except that it has a 29
#: February, so the slot exists.
CANONICAL_YEAR = 2020

#: Days either side of the target date that contribute to its normal.
#: Eleven days x twenty years is 220 samples instead of 20.
DEFAULT_WINDOW_DAYS = 5

#: Below this many contributing samples, a normal is reported but marked thin.
#: An anomaly against five samples is arithmetic, not climatology.
MIN_SAMPLES = 60


class ClimatologyError(RuntimeError):
    """Raised when a climatology cannot be computed, or would be meaningless."""


@dataclass(frozen=True, slots=True)
class Baseline:
    """A climatology window, inclusive at both ends."""

    first_year: int
    last_year: int

    def __post_init__(self) -> None:
        if self.last_year < self.first_year:
            raise ClimatologyError(f"baseline {self.label} runs backwards")

    @property
    def label(self) -> str:
        return f"{self.first_year}-{self.last_year}"

    @property
    def n_years(self) -> int:
        return self.last_year - self.first_year + 1

    @property
    def years(self) -> tuple[int, ...]:
        return tuple(range(self.first_year, self.last_year + 1))

    @classmethod
    def parse(cls, label: str) -> Baseline:
        """``"2001-2020"`` -> ``Baseline(2001, 2020)``. The planner's wire format."""
        try:
            first, last = label.split("-")
            return cls(int(first), int(last))
        except (ValueError, AttributeError) as exc:
            raise ClimatologyError(f"baseline {label!r} is not 'YYYY-YYYY'") from exc

    def within(self, record_start: dt.date, record_end: dt.date | None) -> bool:
        """Does this window sit entirely inside a product's record?"""
        if self.first_year < record_start.year:
            return False
        return record_end is None or self.last_year <= record_end.year


#: The product's reference normal. Fixed, so that two answers are comparable.
DEFAULT_BASELINE = Baseline(2001, 2020)


def canonical_slots() -> list[tuple[int, int]]:
    """The 366 ``(month, day)`` pairs, in calendar order."""
    start = dt.date(CANONICAL_YEAR, 1, 1)
    return [((day := start + dt.timedelta(days=offset)).month, day.day) for offset in range(366)]


_SLOT_OF = {pair: index for index, pair in enumerate(canonical_slots())}


def slot_of(day: dt.date) -> int:
    """Which of the 366 canonical slots this date belongs to.

    Keyed on (month, day), NOT on day-of-year. Day-of-year shifts every date
    after February in a leap year, which would smear a normal by a day for three
    years in four.
    """
    return _SLOT_OF[(day.month, day.day)]


def climatology_path(product: str, variable: str, baseline: Baseline, cadence: str) -> Path:
    from earth_agent.data.store import store_root

    return store_root() / product / variable / f"climatology_{cadence}_{baseline.label}.parquet"


#: A baseline year must be at least this complete to count. A year short of
#: a fortnight is a year whose normal is missing a fortnight of weather.
MIN_YEAR_COMPLETENESS = 0.98


def check_coverage(connection, baseline: Baseline, min_completeness: float = MIN_YEAR_COMPLETENESS):
    """Raise unless the store actually covers every year of ``baseline``.

    Without this, a store holding three of twenty baseline years would quietly
    produce a normal from those three and label it "2001-2020". That is the exact
    shape of silent approximation this product refuses: the number would look
    right, carry a correct-looking label, and be a climatology of whatever
    happened to be ingested.
    """
    rows = connection.execute(
        "SELECT year(date), count(DISTINCT date) FROM observations "
        "WHERE year(date) BETWEEN ? AND ? GROUP BY 1",
        [baseline.first_year, baseline.last_year],
    ).fetchall()
    present = dict(rows)

    short: list[str] = []
    for year in baseline.years:
        expected = 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365
        have = present.get(year, 0)
        if have < expected * min_completeness:
            short.append(f"{year}: {have}/{expected}")
    if short:
        raise ClimatologyError(
            f"the store does not cover baseline {baseline.label}. "
            f"{len(short)} year(s) incomplete: {', '.join(short[:8])}"
            + (f" and {len(short) - 8} more" if len(short) > 8 else "")
            + ". Ingest those years before building a climatology labelled with them."
        )
    return present


def _load_matrix(connection, variable: str, baseline: Baseline) -> tuple[list[str], np.ndarray]:
    """``(district_ids, values[district, year, slot])`` for the baseline years.

    NaN where a day is absent, which a mean over the window then skips. An absent
    day and a dry day are different, and collapsing them would bias every normal
    downwards by exactly the fraction of days we failed to ingest.
    """
    rows = connection.execute(
        "SELECT district_id, date, value FROM observations "
        "WHERE year(date) BETWEEN ? AND ? ORDER BY district_id, date",
        [baseline.first_year, baseline.last_year],
    ).fetchall()
    if not rows:
        raise ClimatologyError(
            f"the store holds no {variable} for {baseline.label}; "
            "ingest and build the store for those years first"
        )

    district_ids = sorted({row[0] for row in rows})
    position = {district_id: index for index, district_id in enumerate(district_ids)}
    year_position = {year: index for index, year in enumerate(baseline.years)}

    matrix = np.full((len(district_ids), baseline.n_years, 366), np.nan, dtype="float32")
    for district_id, day, value in rows:
        if value is None:
            continue
        matrix[position[district_id], year_position[day.year], slot_of(day)] = value
    return district_ids, matrix


def _window_indices(window_days: int) -> np.ndarray:
    """Offsets into the canonical calendar, wrapping at the year boundary.

    31 December plus five days is 5 January. Not wrapping would make the normal
    for the last week of the year rest on half the samples of every other week.
    """
    return np.arange(-window_days, window_days + 1)


def daily_climatology(
    connection,
    variable: str,
    baseline: Baseline = DEFAULT_BASELINE,
    window_days: int = DEFAULT_WINDOW_DAYS,
    min_completeness: float = MIN_YEAR_COMPLETENESS,
):
    """Normal, spread and percentiles for each district and each day of the year.

    Returns a pyarrow Table with one row per district per canonical day.

    ``min_completeness`` is the fraction of each baseline year the store must
    hold. Lowering it is a deliberate act with a visible consequence: the result
    is still labelled with the full baseline while resting on less of it.
    """
    import pyarrow as pa

    if window_days < 0:
        raise ClimatologyError("window_days cannot be negative")

    check_coverage(connection, baseline, min_completeness)
    district_ids, matrix = _load_matrix(connection, variable, baseline)
    n_districts = len(district_ids)
    offsets = _window_indices(window_days)
    slots = canonical_slots()

    means = np.full((n_districts, 366), np.nan, dtype="float64")
    spread = np.full((n_districts, 366), np.nan, dtype="float64")
    counts = np.zeros((n_districts, 366), dtype="int32")
    p10 = np.full((n_districts, 366), np.nan, dtype="float64")
    p50 = np.full((n_districts, 366), np.nan, dtype="float64")
    p90 = np.full((n_districts, 366), np.nan, dtype="float64")

    for slot in range(366):
        window = (slot + offsets) % 366
        # (district, year * window) - every sample contributing to this day.
        sample = matrix[:, :, window].reshape(n_districts, -1)
        valid = ~np.isnan(sample)
        counts[:, slot] = valid.sum(axis=1)
        # A district-day with no samples at all is a normal result, not a
        # problem: it is what "we never ingested June" looks like, and the
        # count column records it. numpy warns on every such slice, which would
        # bury a warning that did matter under thousands that do not.
        with (
            np.errstate(invalid="ignore", divide="ignore"),
            warnings.catch_warnings(),
        ):
            warnings.simplefilter("ignore", RuntimeWarning)
            means[:, slot] = np.nanmean(sample, axis=1)
            spread[:, slot] = np.nanstd(sample, axis=1)
            quantiles = np.nanpercentile(sample, [10, 50, 90], axis=1)
        p10[:, slot], p50[:, slot], p90[:, slot] = quantiles

    repeat = np.repeat(np.arange(n_districts), 366)
    return pa.table(
        {
            "district_id": pa.array([district_ids[i] for i in repeat]).dictionary_encode(),
            "month": pa.array([slots[s][0] for s in range(366)] * n_districts, type=pa.int8()),
            "day": pa.array([slots[s][1] for s in range(366)] * n_districts, type=pa.int8()),
            "normal": pa.array(means.ravel(), type=pa.float32()),
            "std": pa.array(spread.ravel(), type=pa.float32()),
            "p10": pa.array(p10.ravel(), type=pa.float32()),
            "p50": pa.array(p50.ravel(), type=pa.float32()),
            "p90": pa.array(p90.ravel(), type=pa.float32()),
            "n_samples": pa.array(counts.ravel(), type=pa.int32()),
            # Carried on every row: a normal computed over +/-5 days is not the
            # same quantity as one computed over a single date, and an answer
            # that does not say which is not reproducible.
            "window_days": pa.array([window_days] * (n_districts * 366), type=pa.int8()),
            "thin": pa.array((counts < MIN_SAMPLES).ravel(), type=pa.bool_()),
        }
    )


def monthly_climatology(
    connection,
    variable: str,
    aggregation: str,
    baseline: Baseline = DEFAULT_BASELINE,
    min_completeness: float = MIN_YEAR_COMPLETENESS,
):
    """Normal for each district and calendar month.

    ``aggregation`` comes from the registry and decides what a month *is*:
    rainfall sums to a monthly total and then those totals are averaged across
    years; temperature averages its daily values. Treating rainfall as a mean
    would report a number about thirty times too small, and nothing would raise.
    """
    import pyarrow as pa

    if aggregation not in ("sum", "mean", "max", "min"):
        raise ClimatologyError(f"unknown aggregation {aggregation!r}")

    check_coverage(connection, baseline, min_completeness)

    per_year = {
        "sum": "sum(value)",
        "mean": "avg(value)",
        "max": "max(value)",
        "min": "min(value)",
    }[aggregation]
    rows = connection.execute(
        f"""
        WITH per_year AS (
            SELECT district_id, year(date) AS yr, month(date) AS mo,
                   {per_year} AS v, count(*) AS days
            FROM observations
            WHERE year(date) BETWEEN ? AND ? AND value IS NOT NULL
            GROUP BY 1, 2, 3
        )
        SELECT district_id, mo,
               avg(v), stddev_samp(v), count(*),
               quantile_cont(v, 0.1), quantile_cont(v, 0.5), quantile_cont(v, 0.9),
               min(days)
        FROM per_year
        GROUP BY 1, 2
        ORDER BY 1, 2
        """,
        [baseline.first_year, baseline.last_year],
    ).fetchall()
    if not rows:
        raise ClimatologyError(f"the store holds nothing for {baseline.label}")

    return pa.table(
        {
            "district_id": pa.array([r[0] for r in rows]).dictionary_encode(),
            "month": pa.array([r[1] for r in rows], type=pa.int8()),
            "normal": pa.array([r[2] for r in rows], type=pa.float32()),
            "std": pa.array([r[3] for r in rows], type=pa.float32()),
            "n_years": pa.array([r[4] for r in rows], type=pa.int16()),
            "p10": pa.array([r[5] for r in rows], type=pa.float32()),
            "p50": pa.array([r[6] for r in rows], type=pa.float32()),
            "p90": pa.array([r[7] for r in rows], type=pa.float32()),
            # The fewest days any baseline year contributed to this month. A
            # month short of days is a month whose total is short, and for a
            # SUM aggregation that silently understates the normal.
            "min_days_in_any_year": pa.array([r[8] for r in rows], type=pa.int16()),
        }
    )


def write_climatology(table, path: Path) -> int:
    """Write atomically and return bytes on disk."""
    import pyarrow.parquet as pq

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".parquet.tmp")
    pq.write_table(table, temporary, compression="zstd", compression_level=9)
    temporary.replace(path)
    return path.stat().st_size
