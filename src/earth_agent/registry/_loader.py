"""Load, validate and resolve the product registry.

The registry is a directory of YAML files, one per product. This module reads
them, validates each against :mod:`earth_agent.registry.schema`, checks the
invariants that span *all* products, and exposes the lookups the rest of the
system needs.

The cross-product checks are the part worth having. A single product file can be
internally perfect and the registry still be broken: two products both claiming
to be the default source for rainfall, or a query variable the planner can emit
that no product serves. Those are the failures that surface as a confusing
refusal in production, so they fail at import time here instead.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from pydantic import ValidationError

from earth_agent.config import get_settings
from earth_agent.registry.schema import Latency, Limitation, Product, Severity

if TYPE_CHECKING:  # pragma: no cover
    # The registry sits below the engine, so it imports the engine's vocabulary
    # only where it is used, never at module level. It used to import this from
    # earth_agent.agent, which made the data layer depend on the agent layer.
    from earth_agent.engine.spec import Variable

__all__ = ["Registry", "RegistryError", "get_registry", "load_registry"]


class RegistryError(ValueError):
    """Raised when the registry cannot be loaded or violates an invariant."""


class Registry:
    """Every product the agent may use, and the lookups over them."""

    def __init__(self, products: dict[str, Product], source: Path) -> None:
        self._products = products
        self.source = source

    # --- container behaviour ----------------------------------------------

    def __len__(self) -> int:
        return len(self._products)

    def __iter__(self) -> Iterator[Product]:
        return iter(self._products.values())

    def __contains__(self, short_name: object) -> bool:
        return short_name in self._products

    @property
    def short_names(self) -> tuple[str, ...]:
        return tuple(self._products)

    # --- lookups -----------------------------------------------------------

    def get(self, short_name: str) -> Product:
        """The product with this CMR short name."""
        try:
            return self._products[short_name]
        except KeyError:
            raise KeyError(
                f"no product {short_name!r} in the registry; known: {list(self._products)}"
            ) from None

    def default_for(self, query_variable: str | Variable) -> Product:
        """The product that answers ``query_variable`` unless a user opts out of it.

        Exactly one product serves each query variable by default; the loader
        rejects a registry where that is not true, so this never has to choose.
        """
        name = str(getattr(query_variable, "value", query_variable))
        for product in self._products.values():
            if name in product.serves:
                return product
        raise KeyError(f"no default product serves {name!r}")

    def alternatives_for(self, query_variable: str | Variable) -> tuple[Product, ...]:
        """Opt-in products that can also answer ``query_variable``.

        IMERG Final is the only one today: research-grade, gauge-calibrated, and
        unusable for anything after 2025-09-30 (ADR 0005).
        """
        name = str(getattr(query_variable, "value", query_variable))
        return tuple(
            product
            for product in self._products.values()
            if product.opt_in
            and any(variable.query_variable == name for variable in product.variables)
        )

    def latency(self, short_name: str) -> Latency:
        """How far behind real time this product runs."""
        return self.get(short_name).latency

    def limitations(
        self,
        short_name: str,
        variable_name: str | None = None,
        severity: Severity | None = None,
    ) -> tuple[Limitation, ...]:
        """This product's limitations, optionally filtered."""
        return self.get(short_name).limitations_for(variable_name, severity)

    def expected_latest_day(self, short_name: str, now: dt.datetime) -> dt.date:
        """The newest data day that should exist by ``now``, given the latency.

        The freshness monitor compares this against what the store actually
        holds, and the refusal engine uses it to explain that a date is not
        late, merely not published yet.
        """
        product = self.get(short_name)
        if product.record.end is not None:
            return product.record.end
        nominal = product.latency.nominal_hours or product.latency.alert_after_hours
        return (now - dt.timedelta(hours=nominal)).date()

    def find_limitation(self, code: str) -> tuple[str, Limitation]:
        """Look a limitation up by its code, across every product."""
        for short_name, product in self._products.items():
            for limitation in product.limitations:
                if limitation.code == code:
                    return short_name, limitation
        raise KeyError(f"no limitation with code {code!r} in the registry")


def _read_one(path: Path) -> Product:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RegistryError(f"{path.name}: not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise RegistryError(f"{path.name}: expected a mapping at the top level")
    try:
        return Product.model_validate(raw)
    except ValidationError as exc:
        raise RegistryError(f"{path.name}: {exc}") from exc


def _check_across_products(products: dict[str, Product]) -> None:
    """Invariants no single file can enforce on its own."""
    problems: list[str] = []

    claimed: dict[str, list[str]] = {}
    for short_name, product in products.items():
        for served in product.serves:
            claimed.setdefault(served, []).append(short_name)

    for served, owners in sorted(claimed.items()):
        if len(owners) > 1:
            problems.append(
                f"{served!r} is claimed as a default by {owners}; exactly one product may be "
                "the default source, or the engine would pick one silently"
            )

    # Imported here, not at module level: the registry sits below the engine,
    # and the engine's spec reads the registry lazily for the same reason.
    from earth_agent.engine.spec import Variable

    for variable in Variable:
        if variable.value not in claimed:
            problems.append(
                f"the planner can emit variable {variable.value!r} but no product serves it; "
                "either add a product or remove it from the query schema"
            )

    dois = [(product.doi, short_name) for short_name, product in products.items()]
    seen: dict[str, str] = {}
    for doi, short_name in dois:
        if doi in seen:
            problems.append(f"{short_name} and {seen[doi]} share DOI {doi}")
        seen[doi] = short_name

    codes: dict[str, str] = {}
    for short_name, product in products.items():
        for limitation in product.limitations:
            if limitation.code in codes:
                problems.append(
                    f"limitation code {limitation.code!r} is used by both "
                    f"{codes[limitation.code]} and {short_name}; codes are the refusal engine's "
                    "contract and must be globally unique"
                )
            codes[limitation.code] = short_name

    if problems:
        raise RegistryError("registry invariants violated:\n  - " + "\n  - ".join(problems))


def load_registry(directory: Path | None = None) -> Registry:
    """Read and validate every product file in ``directory``.

    Uncached, so tests can point it at a fixture directory.
    """
    directory = directory or get_settings().registry_dir
    if not directory.is_dir():
        raise RegistryError(f"registry directory not found: {directory}")

    paths = sorted(directory.glob("*.yaml"))
    if not paths:
        raise RegistryError(f"no product files in {directory}")

    products: dict[str, Product] = {}
    for path in paths:
        product = _read_one(path)
        if product.short_name in products:
            raise RegistryError(f"{path.name}: duplicate short name {product.short_name}")
        expected = f"{product.short_name.lower()}.yaml"
        if path.name != expected:
            raise RegistryError(
                f"{path.name}: a product file is named after its short name; expected {expected}"
            )
        products[product.short_name] = product

    _check_across_products(products)
    return Registry(products, directory)


@lru_cache(maxsize=1)
def get_registry() -> Registry:
    """The process-wide registry, loaded once."""
    return load_registry()
