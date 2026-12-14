"""The dataset registry: what we know about each NASA product, and what it cannot do.

Every product the agent may use is declared here as data, not code: short name,
version, DOI, variables and units, spatial and temporal resolution, production
latency, quality tier (provisional or final), and — critically — its documented
**limitations**.

The limitations drive the refusal engine. A reanalysis product on a coarse grid
cannot resolve a single farm, and the registry is where that fact is written down
once so that every answer path honours it.

The planner may not invent a product. It may only choose from this registry.

Populated in P1-01, after the CMR metadata is verified in P0-09.
"""
