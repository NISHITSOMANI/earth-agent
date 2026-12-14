"""The query schema: the only thing the language model is allowed to produce.

Two layers, because they do different jobs:

* :data:`QUERY_JSON_SCHEMA` is handed to Ollama's ``format`` parameter, which is
  GBNF underneath. It guarantees the model emits **well-shaped** JSON.
* :class:`Query` validates **meaning** — that the dates are ordered, that the
  baseline window ends before the query period, that an anomaly actually has a
  baseline. Schema enforcement cannot do any of this.

The distinction is load-bearing. Phase 0 research found a model that reliably
produced schema-valid output and still got the baseline window wrong, which is
precisely the failure the anomaly feature depends on catching.

See `ADR 0007 <../../../docs/decisions/0007-planner-model-and-decoding.md>`_.
"""

from __future__ import annotations

import datetime as dt
import re
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Variable(StrEnum):
    """What can be asked about. Anything outside this list must be refused."""

    PRECIPITATION = "precipitation"
    TEMPERATURE_MEAN = "temperature_mean"
    TEMPERATURE_MAX = "temperature_max"
    TEMPERATURE_MIN = "temperature_min"


class RegionType(StrEnum):
    """Spatial unit. ``POINT`` exists so the refusal engine can reject it loudly:
    the median Indian district is about one MERRA-2 grid cell, so a point request
    is never honestly answerable from these products."""

    DISTRICT = "district"
    STATE = "state"
    POINT = "point"


class Operation(StrEnum):
    """What to compute. ``ANOMALY`` requires a baseline; the rest forbid one."""

    TOTAL = "total"
    MEAN = "mean"
    MAX = "max"
    MIN = "min"
    TIMESERIES = "timeseries"
    ANOMALY = "anomaly"


BASELINE_NONE = "none"
BASELINE_RE = re.compile(r"^(\d{4})-(\d{4})$")

#: When each variable's record actually begins. These differ by eighteen years,
#: which matters: a 30-year temperature climatology is legitimate, while a 30-year
#: rainfall climatology does not exist and must be refused.
RECORD_START: dict[Variable, dt.date] = {
    # IMERG Late (GPM_3IMERGDL), continuous from launch.
    Variable.PRECIPITATION: dt.date(1998, 1, 1),
    # MERRA-2 (M2SDNXSLV) reanalysis.
    Variable.TEMPERATURE_MEAN: dt.date(1980, 1, 1),
    Variable.TEMPERATURE_MAX: dt.date(1980, 1, 1),
    Variable.TEMPERATURE_MIN: dt.date(1980, 1, 1),
}


def record_start(variable: Variable) -> dt.date:
    """First day for which ``variable`` has data."""
    return RECORD_START[variable]


class Query(BaseModel):
    """A validated, executable request. The engine accepts nothing else."""

    model_config = ConfigDict(use_enum_values=False, extra="forbid")

    variable: Variable
    region: str = Field(min_length=1, description="District or state name as the user wrote it")
    region_type: RegionType
    start_date: dt.date
    end_date: dt.date
    operation: Operation
    baseline: str = Field(
        default=BASELINE_NONE,
        description="Climatology window as 'YYYY-YYYY', or 'none' when not an anomaly",
    )

    @model_validator(mode="after")
    def _check_semantics(self) -> Self:
        problems: list[str] = []

        if self.end_date < self.start_date:
            problems.append(f"end_date {self.end_date} precedes start_date {self.start_date}")

        starts = record_start(self.variable)
        if self.start_date < starts:
            problems.append(
                f"start_date {self.start_date} precedes the {self.variable.value} "
                f"record start {starts}"
            )

        if self.operation is Operation.ANOMALY:
            problems.extend(self._check_baseline())
        elif self.baseline != BASELINE_NONE:
            problems.append(f"operation {self.operation.value} must not carry a baseline")

        if problems:
            raise ValueError("; ".join(problems))
        return self

    def _check_baseline(self) -> list[str]:
        """An anomaly needs a baseline that is real, ordered, and strictly earlier.

        The last rule is the one models get wrong: a baseline overlapping the
        query period compares a period against itself and understates the anomaly.
        """
        if self.baseline == BASELINE_NONE:
            return ["operation 'anomaly' requires a baseline"]

        match = BASELINE_RE.match(self.baseline)
        if not match:
            return [f"baseline {self.baseline!r} is not 'YYYY-YYYY'"]

        first, last = int(match.group(1)), int(match.group(2))
        starts = record_start(self.variable)
        problems = []
        if last < first:
            problems.append(f"baseline {self.baseline} runs backwards")
        if first < starts.year:
            problems.append(
                f"baseline starts in {first}, before the {self.variable.value} "
                f"record ({starts.year})"
            )
        if last >= self.start_date.year:
            problems.append(
                f"baseline ends in {last} but the query starts in {self.start_date.year}; "
                "a climatology must end before the period it is compared against"
            )
        return problems

    @property
    def baseline_years(self) -> tuple[int, int] | None:
        """The baseline window as integers, or ``None`` when there is none."""
        if match := BASELINE_RE.match(self.baseline):
            return int(match.group(1)), int(match.group(2))
        return None


def _enum_values(enum: type[StrEnum]) -> list[str]:
    return [member.value for member in enum]


#: Passed verbatim to Ollama's ``format`` parameter. Keep it flat: research found
#: constrained decoding costs nothing on a schema this shape, and nesting buys
#: only failure modes.
QUERY_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "variable": {"type": "string", "enum": _enum_values(Variable)},
        "region": {"type": "string"},
        "region_type": {"type": "string", "enum": _enum_values(RegionType)},
        "start_date": {"type": "string", "description": "YYYY-MM-DD"},
        "end_date": {"type": "string", "description": "YYYY-MM-DD"},
        "operation": {"type": "string", "enum": _enum_values(Operation)},
        "baseline": {"type": "string", "description": "YYYY-YYYY, or 'none'"},
    },
    "required": [
        "variable",
        "region",
        "region_type",
        "start_date",
        "end_date",
        "operation",
        "baseline",
    ],
}

#: Every field the benchmark grades. Phase 0 research found an earlier harness
#: silently omitted ``baseline`` and reported "12/12 on all 7 fields" for what was
#: really 12 x 6 - so this list is defined once, here, and imported everywhere.
GRADED_FIELDS: tuple[str, ...] = (
    "variable",
    "region",
    "region_type",
    "start_date",
    "end_date",
    "operation",
    "baseline",
)
