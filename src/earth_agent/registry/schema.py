"""The shape of a product registry entry.

Everything the agent is allowed to know about a NASA product is declared as
data in ``products/*.yaml`` and validated against the models here. Nothing about
a product may be hard-coded anywhere else: if a fact about IMERG or MERRA-2
appears in a function body, it belongs in a YAML file instead.

Three design choices are worth explaining, because each was forced by something
Phase 0 found.

**Limitations are data with stable codes.** The refusal engine (P3-04) and the
answer card both need to name a limitation. A free-text sentence cannot be
tested; a code can. So every limitation carries a ``code`` that is part of the
registry's contract, a ``severity`` that says whether it refuses the question,
annotates the answer, or is merely recorded, and the evidence that established
it.

**The mechanical rules are separate structured fields, not encoded in the
limitation text.** Record bounds, grid resolution and latency are what the
refusal engine actually evaluates. Limitations explain; fields decide. Mixing
them would mean parsing prose to answer "is 2026-12-14 available yet".

**Version tokens are first-class.** The CMR collection version for IMERG Late is
``07`` across the whole record, but the granule filename says ``V07B`` before
2026-03-03 and ``V07C`` after. Citing ``07`` alone does not identify the bytes
that produced a number, so the registry records the token history and the
provenance columns record the token per day.

See `ADR 0005 <../../../docs/decisions/0005-imerg-late-run-as-backbone.md>`_ and
`ADR 0006 <../../../docs/decisions/0006-boundary-source-and-district-key.md>`_.
"""

from __future__ import annotations

import datetime as dt
import itertools
import re
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "Access",
    "Aggregation",
    "Citation",
    "CollectionStatus",
    "Grid",
    "Latency",
    "Limitation",
    "Product",
    "ProductVariable",
    "QualityTier",
    "RecordSpan",
    "RunType",
    "Severity",
    "TimeConvention",
    "VersionToken",
]


class Severity(StrEnum):
    """What a limitation obliges the product to do.

    ``REFUSE`` is the strongest and the most important: it marks a limitation
    that makes a whole class of question unanswerable. The honest response is a
    refusal with a reason, never an approximation.
    """

    REFUSE = "refuse"
    CAVEAT = "caveat"  # must appear on the answer card
    NOTE = "note"  # recorded for implementers; not user-facing


class RunType(StrEnum):
    """Which production run a precipitation product comes from.

    A chart series never mixes these (ADR 0005). ``REANALYSIS`` is the MERRA-2
    case: not a run of an observational retrieval at all, which is itself a
    caveat worth stating.
    """

    EARLY = "early"
    LATE = "late"
    FINAL = "final"
    REANALYSIS = "reanalysis"


class QualityTier(StrEnum):
    """How much the number should be trusted, in the product's own terms."""

    PROVISIONAL = "provisional"  # near-real-time, not gauge-calibrated
    RESEARCH = "research"  # gauge-calibrated, research grade
    REANALYSIS = "reanalysis"  # model output constrained by observations


class CollectionStatus(StrEnum):
    """CMR's ``CollectionProgress``. ``COMPLETE`` means it has stopped."""

    ACTIVE = "active"
    COMPLETE = "complete"


class TimeConvention(StrEnum):
    """Which day a daily value belongs to.

    Only ``UTC_DAY`` exists today, and that is the point: India is UTC+05:30, so
    a "12 December" value covers 05:30 IST on the 12th to 05:30 IST on the 13th.
    Making the convention an explicit enum means no code can quietly assume
    local time.
    """

    UTC_DAY = "utc_day"


class Aggregation(StrEnum):
    """How a variable combines over time when a period is requested.

    Rainfall sums; temperature does not. Getting this wrong produces a number
    that is wrong by a factor of the number of days, so it is declared per
    variable rather than inferred.
    """

    SUM = "sum"
    MEAN = "mean"
    MAX = "max"
    MIN = "min"


class Limitation(BaseModel):
    """One documented reason this product cannot answer something, or cannot
    answer it without saying so."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(
        pattern=r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$",
        description="Stable identifier. Tests and the refusal engine match on this, not on prose.",
    )
    severity: Severity
    applies_to: tuple[str, ...] = Field(
        default=("*",),
        description="Product variable names this applies to, or ('*',) for all of them.",
    )
    summary: str = Field(min_length=10, description="One line, suitable for an answer card.")
    detail: str = Field(min_length=20, description="The full explanation, for the /about page.")
    evidence: str | None = Field(
        default=None, description="Where this was established: an ADR, a research note, a URL."
    )

    def covers(self, variable_name: str) -> bool:
        """Does this limitation apply to ``variable_name``?"""
        return "*" in self.applies_to or variable_name in self.applies_to


class ProductVariable(BaseModel):
    """One variable inside a product, as it is named in the granule."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(description="The variable's name inside the granule, exactly.")
    long_name: str
    units: str = Field(description="Native units, as the file declares them.")
    display_units: str = Field(description="Units the product shows a user.")
    query_variable: str | None = Field(
        default=None,
        description=(
            "The earth_agent.agent.schema.Variable value this serves, or null for a "
            "variable we read but never answer with (counts, error estimates)."
        ),
    )
    aggregation: Aggregation
    fill_value: float | None = Field(
        default=None,
        description=(
            "The raw _FillValue in the file. Recorded so a raw h5py reader can mask "
            "correctly; code reading through xarray masks on NaN instead, because "
            "mask_and_scale=True has already consumed the attribute."
        ),
    )
    valid_min: float = Field(description="Physical lower bound in native units, for the verifier.")
    valid_max: float = Field(description="Physical upper bound in native units, for the verifier.")
    notes: str | None = None

    @model_validator(mode="after")
    def _bounds_are_ordered(self) -> Self:
        if self.valid_max <= self.valid_min:
            raise ValueError(
                f"{self.name}: valid_max {self.valid_max} must exceed valid_min {self.valid_min}"
            )
        return self


class Grid(BaseModel):
    """The product's spatial grid.

    ``dim_order`` is not decoration. IMERG stores ``(time, lon, lat)`` and
    MERRA-2 stores ``(time, lat, lon)``; indexing one as if it were the other
    transposes India onto the Pacific without raising anything.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    resolution_lat_deg: float = Field(gt=0)
    resolution_lon_deg: float = Field(gt=0)
    n_lat: int = Field(gt=0)
    n_lon: int = Field(gt=0)
    dim_order: tuple[str, ...]
    crs: str = "EPSG:4326"
    lat_name: str = "lat"
    lon_name: str = "lon"
    cell_centres: bool = Field(
        default=True, description="True when coordinates give cell centres, not edges."
    )

    @property
    def cell_area_deg2(self) -> float:
        """Nominal cell area in square degrees, before any cos(latitude) correction."""
        return self.resolution_lat_deg * self.resolution_lon_deg

    def approx_cells_over(self, lat_span_deg: float, lon_span_deg: float) -> float:
        """Roughly how many cells cover a box of this size.

        Used by the refusal engine: a region that resolves to about one cell is
        a region this product cannot honestly describe.
        """
        return (lat_span_deg / self.resolution_lat_deg) * (lon_span_deg / self.resolution_lon_deg)


class Latency(BaseModel):
    """How far behind real time the product runs, documented and measured.

    Both are kept. The documented figure is what NASA promises; the measured one
    is what CMR actually held on the day we looked. The freshness monitor
    (P1-09) alerts on ``alert_after_hours``, which is deliberately looser than
    either, so that a normal weekend does not page anybody.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    nominal_hours: float | None = Field(
        default=None, description="The documented production latency, in hours. Null if none is."
    )
    measured_lag_days: float | None = Field(
        default=None, description="Observed gap between today and the newest granule."
    )
    measured_on: dt.date | None = None
    alert_after_hours: float = Field(
        gt=0, description="Freshness monitor alerts when the newest day is older than this."
    )
    source: str | None = None

    @model_validator(mode="after")
    def _alert_is_looser_than_nominal(self) -> Self:
        if self.nominal_hours is not None and self.alert_after_hours <= self.nominal_hours:
            raise ValueError(
                f"alert_after_hours {self.alert_after_hours} must exceed nominal_hours "
                f"{self.nominal_hours}, or the monitor alerts on normal operation"
            )
        return self


class RecordSpan(BaseModel):
    """The period the product covers, and how many granules that was."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: dt.date
    end: dt.date | None = Field(
        default=None, description="Last data day, or null when the collection is still running."
    )
    ends_at_present: bool
    granule_count: int | None = None
    counted_on: dt.date | None = None

    @model_validator(mode="after")
    def _span_is_consistent(self) -> Self:
        if self.end is not None and self.end < self.start:
            raise ValueError(f"record end {self.end} precedes start {self.start}")
        if self.end is not None and self.ends_at_present:
            raise ValueError("a record with a fixed end date does not end at present")
        if self.granule_count is not None and self.end is not None:
            expected = (self.end - self.start).days + 1
            if self.granule_count != expected:
                raise ValueError(
                    f"granule_count {self.granule_count} does not match the {expected} days "
                    f"from {self.start} to {self.end}; a daily record with gaps must say so"
                )
        return self

    def covers(self, day: dt.date) -> bool:
        """Is ``day`` inside the declared record?"""
        if day < self.start:
            return False
        return self.end is None or day <= self.end


class VersionToken(BaseModel):
    """One granule-level version token and the dates it applies to."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    token: str = Field(pattern=r"^V\d{2}[A-Z]$|^MERRA2_\d{3}$")
    first_date: dt.date
    last_date: dt.date | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _dates_are_ordered(self) -> Self:
        if self.last_date is not None and self.last_date < self.first_date:
            raise ValueError(f"token {self.token}: last_date precedes first_date")
        return self

    def covers(self, day: dt.date) -> bool:
        if day < self.first_date:
            return False
        return self.last_date is None or day <= self.last_date


class Citation(BaseModel):
    """Everything needed to build a citation, taken from CMR's own fields.

    ``creators`` comes from ``CollectionCitations[0].Creator``, which CMR returns
    semicolon-delimited and abbreviated (``Tan, J.``) where NASA's published
    example is comma-delimited and spelled out (``Jackson Tan``). The registry
    stores what CMR says and records the discrepancy, rather than inventing a
    reconciliation that would be wrong in a different way.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    creators: tuple[str, ...] = Field(min_length=1)
    title: str = Field(description="CollectionCitations.Title, NOT EntryTitle.")
    publisher: str
    release_date: dt.date
    release_place: str
    series_name: str
    version: str
    editor: str | None = None
    note: str | None = None


class Access(BaseModel):
    """How the bytes are obtained, and what that costs operationally."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    daac: str
    requires_earthdata_login: bool
    method: str = Field(description="How we fetch: 'earthaccess-stream', 'earthaccess-download'.")
    granule_id_pattern: str = Field(
        description="Regex over the producer granule id with named groups 'date' and 'token'."
    )
    granule_id_example: str
    date_format: str = Field(default="%Y%m%d", description="strptime format for the 'date' group.")
    measured_granule_mb: float | None = Field(
        default=None, description="Measured size of one global granule. CMR's estimate is not used."
    )
    subset_strategy: str = Field(description="'stream-window', 'global', or 'harmony'.")
    notes: str | None = None

    @model_validator(mode="after")
    def _pattern_matches_its_own_example(self) -> Self:
        """A pattern that does not parse its own example is a pattern that will
        silently skip every granule at ingest time."""
        match = re.search(self.granule_id_pattern, self.granule_id_example)
        if match is None:
            raise ValueError(
                f"granule_id_pattern does not match granule_id_example {self.granule_id_example!r}"
            )
        if "date" not in match.groupdict():
            raise ValueError("granule_id_pattern must capture a group named 'date'")
        try:
            dt.datetime.strptime(match.group("date"), self.date_format)
        except ValueError as exc:
            raise ValueError(
                f"the 'date' group {match.group('date')!r} does not parse as {self.date_format!r}"
            ) from exc
        return self


class Product(BaseModel):
    """One NASA product, complete. The planner may only choose from these."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    short_name: str = Field(pattern=r"^[A-Z0-9_]+$")
    title: str
    provider: str
    version: str = Field(
        description=(
            "CMR collection version. Never hard-code it elsewhere: when V08 lands the DOI "
            "changes and the whole record is reprocessed."
        )
    )
    doi: str = Field(pattern=r"^10\.\d{4,9}/.+$")
    concept_id: str | None = None
    run: RunType
    quality_tier: QualityTier
    status: CollectionStatus
    opt_in: bool = Field(
        default=False,
        description="True when a user must explicitly ask for this product. Never a default.",
    )
    serves: tuple[str, ...] = Field(
        default=(),
        description=(
            "Query variables this product is the DEFAULT source for. Empty for an opt-in "
            "product: an opt-in product serves nothing by default, by definition."
        ),
    )
    cadence: str = "daily"
    time_convention: TimeConvention
    record: RecordSpan
    latency: Latency
    grid: Grid
    variables: tuple[ProductVariable, ...] = Field(min_length=1)
    version_tokens: tuple[VersionToken, ...] = Field(min_length=1)
    citation: Citation
    access: Access
    limitations: tuple[Limitation, ...] = Field(min_length=1)
    references: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _registry_invariants(self) -> Self:
        problems: list[str] = []

        names = [v.name for v in self.variables]
        if len(names) != len(set(names)):
            problems.append("duplicate variable names")

        codes = [limitation.code for limitation in self.limitations]
        if len(codes) != len(set(codes)):
            problems.append("duplicate limitation codes")

        for limitation in self.limitations:
            unknown = [
                target
                for target in limitation.applies_to
                if target != "*" and target not in set(names)
            ]
            if unknown:
                problems.append(f"limitation {limitation.code} targets unknown variables {unknown}")

        if self.opt_in and self.serves:
            problems.append(
                f"{self.short_name} is opt-in but claims to serve {list(self.serves)}; "
                "an opt-in product is never a default source (ADR 0005)"
            )

        served = {v.query_variable for v in self.variables if v.query_variable}
        missing = [name for name in self.serves if name not in served]
        if missing:
            problems.append(f"serves {missing} but no variable maps to them")

        if self.status is CollectionStatus.COMPLETE and self.record.ends_at_present:
            problems.append("a COMPLETE collection cannot end at present")
        if self.status is CollectionStatus.ACTIVE and self.record.end is not None:
            problems.append("an ACTIVE collection should not declare a fixed end date")

        spans = sorted(self.version_tokens, key=lambda t: t.first_date)
        if spans[0].first_date != self.record.start:
            problems.append(
                f"the earliest version token starts {spans[0].first_date}, but the record "
                f"starts {self.record.start}; some days would have no token"
            )
        for earlier, later in itertools.pairwise(spans):
            if earlier.last_date is None:
                problems.append(f"token {earlier.token} is open-ended but is not the last one")
            elif earlier.last_date >= later.first_date:
                problems.append(f"tokens {earlier.token} and {later.token} overlap")
            elif (later.first_date - earlier.last_date).days != 1:
                problems.append(
                    f"a gap in token coverage between {earlier.token} and {later.token}"
                )
        if spans[-1].last_date != self.record.end:
            problems.append("the last version token does not end where the record ends")

        if problems:
            raise ValueError(f"{self.short_name}: " + "; ".join(problems))
        return self

    # --- lookups the resolver and refusal engine use ----------------------

    def variable(self, name: str) -> ProductVariable:
        """The variable named ``name`` as it appears in the granule."""
        for candidate in self.variables:
            if candidate.name == name:
                return candidate
        raise KeyError(f"{self.short_name} has no variable {name!r}")

    def variable_for(self, query_variable: str) -> ProductVariable:
        """The variable serving a query variable such as ``temperature_max``."""
        for candidate in self.variables:
            if candidate.query_variable == query_variable:
                return candidate
        raise KeyError(f"{self.short_name} does not serve {query_variable!r}")

    def token_for(self, day: dt.date) -> str | None:
        """The granule-level version token in force on ``day``."""
        for token in self.version_tokens:
            if token.covers(day):
                return token.token
        return None

    def limitations_for(
        self, variable_name: str | None = None, severity: Severity | None = None
    ) -> tuple[Limitation, ...]:
        """Limitations filtered by variable and severity, in declaration order."""
        return tuple(
            limitation
            for limitation in self.limitations
            if (variable_name is None or limitation.covers(variable_name))
            and (severity is None or limitation.severity is severity)
        )
