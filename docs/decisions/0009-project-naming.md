# 9. The project must be renamed before it goes public

- **Status:** **Proposed — needs a decision from the project owner. Blocks public release.**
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

## Decision required

Choose a neutral name for the product, the public repository and any future domain. The Python package is
already named `earth_agent`, which is neutral and needs no change.

**This blocks the first public push.** It is far cheaper to decide now than after a repository, a domain,
a package name and a set of inbound links exist.

## Consequences

- **Unverified:** no USPTO trademark search has been run on any candidate name. Run one before settling —
  short English weather or insurance words are likely already in use in this space.
- The README already carries the disclaimer and uses the neutral package name, so the code change on
  renaming is small. The cost is almost entirely in external references, which is exactly why it should
  happen before there are any.
