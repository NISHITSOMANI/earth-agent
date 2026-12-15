"""The dataset registry: what we know about each NASA product, and what it cannot do.

Every product the agent may use is declared here as data, not code: short name,
version, DOI, variables and units, spatial and temporal resolution, production
latency, quality tier (provisional or final), and - critically - its documented
**limitations**.

The limitations drive the refusal engine. A reanalysis product on a coarse grid
cannot resolve a single farm, and the registry is where that fact is written down
once so that every answer path honours it.

The planner may not invent a product. It may only choose from this registry.

Usage::

    from earth_agent.registry import get_registry

    registry = get_registry()
    imerg = registry.default_for("precipitation")
    imerg.token_for(date(2026, 3, 3))                  # 'V07C'
    registry.latency("GPM_3IMERGDL").alert_after_hours # 72.0
    registry.limitations("M2SDNXSLV", severity=Severity.REFUSE)

Populated in P1-01 from identifiers verified against the CMR REST API in P0-09,
plus measurements taken from downloaded granules.
"""

from __future__ import annotations

from earth_agent.registry._loader import Registry, RegistryError, get_registry, load_registry
from earth_agent.registry.schema import (
    Access,
    Aggregation,
    Citation,
    CollectionStatus,
    Grid,
    Latency,
    Limitation,
    Product,
    ProductVariable,
    QualityTier,
    RecordSpan,
    RunType,
    Severity,
    TimeConvention,
    VersionToken,
)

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
    "Registry",
    "RegistryError",
    "RunType",
    "Severity",
    "TimeConvention",
    "VersionToken",
    "get_registry",
    "load_registry",
]
