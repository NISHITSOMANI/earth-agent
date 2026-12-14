"""Deterministic analysis. Every number in every answer is produced here.

These functions take a validated query object and the derived store, and return
computed results with units, coverage and provenance attached. They contain no
language model calls, no network access and no randomness — given the same inputs
they return the same output, which is what makes the "re-run this" notebook
meaningful.

The verifier in this package is the last line of defence before an answer reaches
a user: it checks units, physical bounds, fill values and data coverage, and
flags the known bias of comparing a provisional recent period against a
final-data climatology.

Built across P2-01 to P2-10.
"""
