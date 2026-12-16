"""The planner's wire format: the only thing the language model is allowed to produce.

This is **not** the engine's input. The engine accepts a
:class:`~earth_agent.engine.spec.QuerySpec`, and nothing else; this module is
the flat, seven-field shape a small model can be constrained to emit, plus the
one function that turns it into a spec (:meth:`Query.to_spec`).

Two layers, because they do different jobs:

* :data:`QUERY_JSON_SCHEMA` is handed to Ollama's ``format`` parameter, which is
  GBNF underneath. It guarantees the model emits **well-shaped** JSON.
* :class:`Query` validates **meaning** by converting to a ``QuerySpec``, so every
  rule lives once, in the engine, and the planner cannot drift from it.

The vocabulary (``Variable``, ``RegionType``, ``Operation``) is defined in
:mod:`earth_agent.engine.spec` and re-exported here unchanged - the same
objects, not copies - so a field cannot mean one thing to the planner and
another to the engine.

**One rule is stricter here than in the engine, deliberately.** The wire format
writes a baseline as a bare ``"YYYY-YYYY"``, so it cannot say whether the model
meant the reference normal, a trailing window or a window the user named. The
engine allows a reference or explicit baseline to overlap the query period
(ADR 0016); this adapter does not, because an overlapping baseline from the
*model* is overwhelmingly the derivation error ADR 0007 measured - "the 10-year
average" for 2024 answered with 2015-2024. P3-02 replaces this field with a
phrase and derives the window in code, at which point the ambiguity is gone.

See `ADR 0007 <../../../docs/decisions/0007-planner-model-and-decoding.md>`_ and
`ADR 0016 <../../../docs/decisions/0016-production-query-spec.md>`_.
"""

from __future__ import annotations

import datetime as dt
import re
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from earth_agent.engine.spec import (
    DEFAULT_BASELINE_YEARS,
    BaselineKind,
    Operation,
    QuerySpec,
    RegionType,
    SpecError,
    Variable,
    parse_spec,
)

__all__ = [
    "BASELINE_NONE",
    "GRADED_FIELDS",
    "PLANNER_PASSTHROUGH",
    "QUERY_JSON_SCHEMA",
    "Operation",
    "Query",
    "RegionType",
    "Variable",
]

BASELINE_NONE = "none"
#: ASCII digits only, matched in full: "٢٠١٤-2023" and "2014-2023\n" are not
#: the canonical string, and a stored baseline must be exactly what was checked.
BASELINE_RE = re.compile(r"([0-9]{4})-([0-9]{4})", re.ASCII)

#: Spec problems that make a question unanswerable without making the planner's
#: output wrong. "What was the temperature at 19.07 N, 72.87 E?" is correctly
#: planned as a point; it is the refusal engine's job to decline it, with a
#: reason and an alternative, and it cannot do that if the parse is thrown away.
#: :meth:`Query.to_spec` still raises for these.
PLANNER_PASSTHROUGH: frozenset[str] = frozenset({"sub_grid_scale"})


class Query(BaseModel):
    """What the planner emits. Valid only if it converts to a :class:`QuerySpec`."""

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
        problems = self._wire_problems()
        if self.baseline == BASELINE_NONE or self.baseline_years is not None:
            # Always convert, even when a wire rule already failed, so a
            # refusal-relevant code such as before_record_start is never hidden
            # behind a planner-error code.
            try:
                self.to_spec()
            except SpecError as error:
                problems += [
                    str(problem)
                    for problem in error.problems
                    if problem.code not in PLANNER_PASSTHROUGH and str(problem) not in problems
                ]
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def _wire_problems(self) -> list[str]:
        """Rules about the wire encoding itself, which the engine does not apply."""
        if self.baseline == BASELINE_NONE:
            return []
        years = self.baseline_years
        if years is None:
            return [f"[schema] baseline {self.baseline!r} is not 'YYYY-YYYY'"]
        first, last = years
        if self.operation is not Operation.ANOMALY or last < self.start_date.year:
            return []
        if first > self.end_date.year:
            return [
                f"[baseline_after_query] baseline {self.baseline} lies after the query period "
                f"({self.start_date.year}); a planner-supplied baseline must come before it"
            ]
        return [
            f"[baseline_overlaps_query] baseline ends in {last} but the query starts in "
            f"{self.start_date.year}; a planner-supplied baseline must end before the "
            "period it is compared against"
        ]

    @property
    def baseline_years(self) -> tuple[int, int] | None:
        """The baseline window as integers, or ``None`` when there is none."""
        if match := BASELINE_RE.fullmatch(self.baseline):
            return int(match.group(1)), int(match.group(2))
        return None

    def _baseline_spec(self) -> dict | None:
        """The baseline as a plain dict, so ``parse_spec`` validates it and every
        problem - an out-of-range year included - comes back coded."""
        years = self.baseline_years
        if years is None:
            return None
        first, last = years
        # The wire format cannot say which kind it meant, so infer the most
        # specific kind the numbers are consistent with. Overlap is rejected by
        # the wire rule, so a valid "explicit" here is always a past window.
        if last == self.start_date.year - 1:
            kind = BaselineKind.TRAILING
        elif years == DEFAULT_BASELINE_YEARS:
            kind = BaselineKind.REFERENCE
        else:
            kind = BaselineKind.EXPLICIT
        return {"first_year": first, "last_year": last, "kind": kind}

    def to_spec(self) -> QuerySpec:
        """The executable spec this planner output describes. Raises :class:`SpecError`."""
        baseline = self._baseline_spec()
        return parse_spec(
            {
                "variable": self.variable,
                "region": {"name": self.region, "type": self.region_type},
                "period": {"start": self.start_date, "end": self.end_date},
                "operation": self.operation,
                "baseline": baseline,
            }
        )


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
