"""Earth Agent — citation-grade plain-English answers from NASA Earth observation data.

Design rule that governs this whole package:

    The language model never states a quantitative number it did not compute.

The model's only job is to turn a question into a validated, structured query.
Deterministic, tested code in :mod:`earth_agent.engine` produces every number,
and :mod:`earth_agent.provenance` attaches the dataset short name, version, DOI
and run type that make the answer citable.
"""

__version__ = "0.1.0"
