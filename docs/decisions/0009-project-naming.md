# 9. The project must be renamed before it goes public

- **Status:** Accepted (working name; final name deferred to P7-05 before public launch)
- **Date:** 2026-12-14
- **Phase:** P0-04
- **Evidence:** [Phase 0 research findings §2.2](../research/phase0-findings.md)

## Context

The project's working name is "NASA Earth Data Agent", and the intended public repository name is
`nasa-earth-data-agent`.

Research against primary sources found this is a genuine legal exposure, not a stylistic preference:

- **51 U.S.C. § 20141** restricts use of NASA's name and initials in a manner suggesting NASA endorsement,
  and provides for civil injunction by the Attorney General.
- **NASA's own Advertising Guidelines** name the pattern *"NASA X (Brand Name) on products, promotional
  materials, websites, pitch presentations etc."* as **prohibited**.

This covers the public repository name, any domain, and the product name itself. An internal codename is
lower risk, but it leaks into URLs, package names and README text, so it is not a durable answer.

Nothing about the **data** is restricted. NASA Earth science data is effectively CC0, and redistribution,
derived products and commercial use are all permitted. The constraint is purely about **name and implied
endorsement**.

## What is permitted

A neutral product name, described as *"built on NASA Earth observation data"*, citing dataset short name,
version and DOI, with:

- no NASA insignia anywhere — meatball or worm — **including the favicon**;
- an explicit "not affiliated with, endorsed by, or sponsored by NASA" line in the footer and on `/about`;
- NASA acknowledged as the data source.

## Candidates checked

Distinctive, India-rooted names were preferred, and each was checked against trademark records and
package registries rather than chosen on how it sounded.

| Candidate | Meaning | Verdict |
|---|---|---|
| **Pramaan / Pramana** | "proof, valid knowledge" (Sanskrit/Hindi) | **Reject.** `e-Pramaan` is a Government of India (MeitY) national e-authentication platform. A registered `PRAMAN` device mark also exists in **Class 42** covering *"Agriculture and forestry; Platform as a service"* — this product's exact space. |
| **Varsha** | "rain" | **Reject.** "Varsha Mitra" is already a pre-monsoon flood intelligence platform; multiple `VARSHA` filings exist; Varsha Technologies Ltd is an active Indian software company. |
| **Varuna** | Vedic deity of waters and of cosmic order and truth | **Reject.** Semantically ideal, but several `VARUNA` trademark applications exist including Class 42 (one opposed), and the PyPI name is taken. |
| **Anvaya** | "lineage, logical connection" | **Reject.** PyPI name taken. |
| **earth-agent** | descriptive | **Accepted.** GitHub and PyPI both free; already the Python package name. |

## Decision

**Use `earth-agent`** as the repository and working product name. It is neutral, carries no NASA
reference, is available on both GitHub and PyPI, and already matches the `earth_agent` package, so the
change costs nothing.

**Defer the final consumer-facing brand to P7-05, before public launch.** Two reasons. Every distinctive
name worth having turned out to be contested, and clearing one properly needs a trademark attorney
searching the IP India and USPTO registries — not web searches. And the product is roughly six months
from launch and pre-alpha; committing to a brand now, badly, risks renaming twice.

## Consequences

- The push is unblocked, and nothing published carries a NASA-derived name.
- `earth-agent` is generic and probably not ownable as a mark. That is accepted for a working name and is
  exactly why P7-05 exists.
- **Unverified:** all trademark checking here was web search against third-party aggregators, which
  disclaim accuracy. Nothing here is a clearance opinion. P7-05 must use the official registries.
- The README already carries the "not affiliated with, endorsed by, or sponsored by NASA" disclaimer and
  uses the neutral package name, so a later rename touches external references, not code.
