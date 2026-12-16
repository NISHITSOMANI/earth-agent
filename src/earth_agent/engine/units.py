"""Units: what a computed number is measured in, and how it is shown (task P2-03).

The store holds every value in the product's **native** units, exactly as the
granule declared them - ``mm/day`` for IMERG, ``K`` for MERRA-2. Conversion to
what a user reads happens here and nowhere else, for two reasons.

**A level and a difference convert differently.** 300 K is 26.85 degC, but a
temperature *anomaly* of 1.2 K is 1.2 degC, not -271.95. Applying the level
offset to a difference is the classic silent unit bug: the number is plausible
in neither form, but nothing raises. So every conversion here says which kind
of quantity it is converting.

**A rainfall "rate" is also a depth.** IMERG's daily value is ``mm/day`` - the
day's rainfall expressed as a rate over one day - so one day's value *is* that
day's depth in millimetres, and a season's total is the sum of its daily values
in ``mm``. A mean over days stays a rate, ``mm/day``. Which one a result is
depends on the operation, and :func:`result_units` is the one place that says so.

The table is keyed on the registry's own ``(units, display_units)`` pairs, and a
test asserts every registered variable has an entry: a new product with a new
unit fails loudly at test time, not quietly at answer time.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from earth_agent.engine.spec import Operation
    from earth_agent.registry import ProductVariable

__all__ = [
    "CONVERSIONS",
    "DISPLAY_DECIMALS",
    "Conversion",
    "UnitsError",
    "conversion_for",
    "display_round",
    "result_units",
    "to_display_difference",
    "to_display_level",
]


class UnitsError(ValueError):
    """A unit pair with no declared conversion, or a value in unknown units."""


@dataclass(frozen=True, slots=True)
class Conversion:
    """``display = native * scale + offset`` for a level; ``native * scale`` for a difference."""

    native: str
    display: str
    scale: float
    offset: float
    #: Units of a time-mean of this variable. For a per-day rate that is the
    #: rate itself; for a level it is the display unit.
    mean_units: str


#: Every (native, display) pair the registry uses. Adding a product with a new
#: unit means adding a line here, and the registry test says so.
CONVERSIONS: dict[tuple[str, str], Conversion] = {
    ("mm/day", "mm"): Conversion("mm/day", "mm", 1.0, 0.0, mean_units="mm/day"),
    ("K", "degC"): Conversion("K", "degC", 1.0, -273.15, mean_units="degC"),
}

#: Decimal places a reported number carries. The number guard (P3-06) compares
#: prose against these rounded values, so they are part of the answer contract.
DISPLAY_DECIMALS: dict[str, int] = {
    "mm": 2,
    "mm/day": 2,
    "degC": 2,
    "percent": 1,
    "percentile": 1,
}


def conversion_for(variable: ProductVariable) -> Conversion:
    try:
        return CONVERSIONS[(variable.units, variable.display_units)]
    except KeyError:
        raise UnitsError(
            f"no conversion declared from {variable.units!r} to {variable.display_units!r} "
            f"for {variable.name}; add one to earth_agent.engine.units.CONVERSIONS"
        ) from None


def to_display_level(value: float | None, conversion: Conversion) -> float | None:
    """A value of the quantity itself: 300 K -> 26.85 degC."""
    if value is None:
        return None
    return value * conversion.scale + conversion.offset


def to_display_difference(value: float | None, conversion: Conversion) -> float | None:
    """A difference between two values: 1.2 K -> 1.2 degC. No offset, ever."""
    if value is None:
        return None
    return value * conversion.scale


def result_units(operation: Operation, variable: ProductVariable) -> str:
    """The units a result of ``operation`` on ``variable`` is reported in.

    For a summed variable (rainfall) a total, a single day's extreme and a
    daily series are depths (``mm``); a mean over days is a rate (``mm/day``).
    For any other variable everything is in its display units.
    """
    from earth_agent.engine.spec import Operation

    conversion = conversion_for(variable)
    if operation is Operation.MEAN:
        return conversion.mean_units
    return conversion.display


def display_round(value: float | None, units: str) -> float | None:
    """Round for reporting, half away from zero, at :data:`DISPLAY_DECIMALS`.

    Decimal rather than ``round()``: Python rounds half to even, so 0.125
    becomes 0.12. Either is defensible; what matters is that the engine, the
    exported notebook and the number guard all use this one function.
    """
    if value is None:
        return None
    try:
        places = DISPLAY_DECIMALS[units]
    except KeyError:
        raise UnitsError(f"no display precision declared for {units!r}") from None
    quantum = Decimal(1).scaleb(-places)
    return float(Decimal(repr(value)).quantize(quantum, rounding=ROUND_HALF_UP))
