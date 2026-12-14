# 1. Use architecture decision records

- **Status:** Accepted
- **Date:** 2026-12-14
- **Phase:** P0-11

## Context

This project makes a number of choices that are expensive to revisit: which NASA
collections to pin, whether the language model may execute code, where the derived
data lives, and which free-tier host to build against. The feasibility report also
flags several claims as unverified. Six months from now, "why is it like this?" will
be a frequent and important question, and the answer should not have to be
reconstructed from commit history.

## Decision

Every choice that would be costly to reverse gets a short record in `docs/decisions/`,
numbered sequentially and never deleted. A decision that is later reversed is marked
**Superseded by NNNN** rather than edited away, so the reasoning trail survives.

A record states: context, the decision, the alternatives considered, and the
consequences — including the bad ones.

## Consequences

- Reviewers and future-you can see what was known at the time a call was made.
- Decisions recorded before the evidence arrives must be revisited once Phase 0
  research lands. Those records carry a **Status: Provisional** marker until then.
- Slight overhead per decision. Worth it for anything above the level of naming a
  variable; not worth it below that line.
