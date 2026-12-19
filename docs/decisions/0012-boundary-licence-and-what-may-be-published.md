# 12. The boundary licence chain, and the three things "publishing" can mean

- **Status:** Accepted, with two actions that need the owner (see Consequences). **Amended by [ADR 0043](0043-explore-india-district-map-and-pages.md):** on 2026-12-19 the owner chose to draw the district map from this layer anyway. MAP is now permitted in code; GEOMETRY is still refused
- **Date:** 2026-12-15
- **Phase:** P1-13
- **Amends:** [ADR 0006](0006-boundary-source-and-district-key.md) — two of its legal citations were overstated
- **Evidence:** Survey of India's online portal and Copyright Policy, the DST Guidelines (Feb 2021), the National Geospatial Policy 2022 gazette text (S.O. 6095(E)), the Criminal Law Amendment Act 1961 and the J&K Reorganisation Act 2019 Fifth Schedule

## Context

ADR 0006 left the licence chain open and said so: our boundary layer is CC0-declared
geometry scraped from BharatMaps and attributed to the Local Government Directory,
and India's DST Guidelines clause 8(xiii) make **Survey of India** published maps the
standard. The task was to find out whether SoI's own data is obtainable and usable.

It is obtainable. Whether it is usable commercially is still not established — and,
more usefully, the question turns out to be the wrong shape.

## What was found

### Survey of India does publish free district boundaries

SoI's online portal offers four "Administrative Boundary Database" products at **₹0**
in shapefile at **1:1,000,000**, including `OVSF/1M/7`, *"Entire country Upto Distt.
level with HQ"*. SoI's own FAQ states these need no registration or login. The live
download page is gated by a captcha and a privacy-policy checkbox — **a human has to
click it once.** We will not automate or attempt to defeat that captcha.

### But three things make switching unattractive right now

1. **It is coarser, not better.** 1:1M generalisation against IMERG's 0.1° cells
   (~11 km) will move zonal means at district edges. Against MERRA-2's 0.625° × 0.5°
   cells it would hardly matter, but rainfall is the product's main number. A
   provenance product cannot silently change its answers: switching means
   re-measuring the Phase 0 ground truth and republishing it, not swapping a file.
2. **It does not fix currency, which is the bigger problem.** The SoI file's vintage
   is unverified, and the currency work in [ADR 0011](0011-district-currency-and-the-four-refusals.md)
   would have to be redone against it from scratch. LGD reports ~790 districts today;
   nothing suggests the SoI file is closer to that than ours.
3. **Commercial use is not confirmed by any government-hosted document.** SoI's
   Copyright Policy says material on its site is *"prohibited for reproduction in
   whole or part without written permission"*. The portal's cart terms contain two
   conflicting blocks, one requiring only attribution, the other stating *"I confirm
   that I will not sell the downloaded product to any individual or agency"*. The only
   affirmative evidence the other way is a community-archived SoI reply sheet with no
   letter number, no date and no `gov.in` host.

### The legal question was the wrong shape

The research for ADR 0006 treated "publishing" as one thing. The statutes do not.

| What we do | What actually governs it |
|---|---|
| **Publish a map image or web map of India** | DST Guidelines clause 8(xiii) and Criminal Law Amendment Act 1961 s.2(2). Both bite, squarely. |
| **Publish tabular statistics keyed to district names** | Neither. A table of numbers is not a map of India under either text. |
| **Hold geometry privately and compute with it** | Clause 8(ii)(1) expressly frees storage and processing. No approval required. |

That split matters more than the licence question, because **the product's main
output is the middle row.** Numbers keyed to district names can ship. The map is the
regulated artefact, and the geometry is the part the cart terms and the Copyright
Policy actually speak against redistributing.

### Two corrections to ADR 0006

- **The National Geospatial Policy 2022 does not belong in the compliance argument.**
  The full gazette text (S.O. 6095(E), 28 December 2022) was read end to end: it
  contains no boundary-depiction clause, no licensing term, no attribution rule and
  no obligation on any private publisher. ADR 0006 cites it as a constraint. Citing
  it overstates the legal position and weakens the parts of that ADR that are right.
- **The Criminal Law Amendment Act 1961 / Jammu & Kashmir question is answerable from
  the statutes, and Phase 0 marked it unverified only because `indiacode.nic.in` was
  unreachable.** The Act's s.1(2) still reads *"It extends to the whole of India
  except the State of Jammu and Kashmir"*, and the Act is **not** in Table-1 of the
  Fifth Schedule to the J&K Reorganisation Act 2019 — where the IPC, CrPC, Evidence
  Act and General Clauses Act all appear with that exact carve-out directed to be
  omitted. On the face of the statutes, s.2(2) does not reach the UT. Whether a
  carve-out naming a State that ceased to exist on 2019-10-31 is spent is a question
  of construction that only a lawyer can close.

  **This changes nothing about what we build.** Clause 8(xiii) applies nationally to
  the publisher regardless, and the practical answer either way is the same: draw SoI
  boundaries on any map. No J&K-specific code path.

### Sources rejected, so nobody re-litigates them

| Source | Why not |
|---|---|
| Bhuvan / NRSC | EULA grants only a "limited, non-exclusive, non-transferable licence"; copyright reserved to NRSC/ISRO. Its "Key Conditions" permit non-commercial use only. |
| AIKOSH 2011 census district polygons | CC BY-**NC**-SA 4.0 — non-commercial — and itself a third-party compilation. |
| NWIC "District Boundary" | Licence recorded as "Other (Open)" with a null licence URL. An undefined licence is not an open licence. It also carries only 733 districts. |
| Census of India | No official shapefile located; the Administrative Atlas is PDF. |
| ramSeraph `SOI_Districts` | Useful as a geometry cross-check, but its CC0 declaration is again only the uploader relinquishing "whatever rights I might have" — the same gap ADR 0006 identified for `LGD_Districts`. Cite the official file, not this one. |

## Decision

1. **Stay on `LGD_Districts` for now.** Switching would change published numbers, for
   a layer that is coarser and no more current, to buy a licence position that is
   still not confirmed. The right order is: get the licence answer, then decide.
2. **Encode the three publication modes in code, not just in a document.** Serving
   derived statistics is unrestricted; rendering a map is regulated and must use a
   compliant source; redistributing the geometry as a downloadable artefact is
   **refused** pending a written answer from SoI. See `PublicationMode` in
   `earth_agent.data.boundaries`.
3. **Attribute, under every reading of the terms.** Any boundary-derived figure or map
   carries the boundary source and its vintage.
4. **Record the 1 m / 3 m threshold reasoning.** DST clause 8(iv) restricts data finer
   than 1 m horizontal / 3 m vertical to Indian entities, with mandatory in-India
   storage (8(vii), 8(ix)) and export restriction (8(x)). 1:1M boundary data is four
   orders of magnitude coarser, so **none of those clauses bite on this layer** and
   the project may host it and its derived statistics on non-Indian infrastructure.
   This is the first compliance question anyone will ask, so the answer is written
   down.
5. **State the gap publicly rather than paper over it.** Verified: the layer is free
   and openly declared. Open: whether its licence chain supports commercial
   redistribution. A product promising citation-grade provenance should disclose a
   licence gap in its own supply chain.

## Consequences

- The product can ship district statistics today without a boundary-licence question
  blocking it, because statistics are not maps.
- **The map feature (P4) cannot ship on this layer** until the licence question is
  closed, or until it is rendered from a source that is unambiguously clear.
- No API or export may offer the polygons themselves.
- ADR 0006's "licence chain unproven" note stands. It is not worse than it was; it is
  better understood.

### Two actions that need the owner

Both are outward-facing or need a human at a keyboard, so neither is done here.

1. **Download `OVSF/1M/7` from the SoI portal by hand.** It is free and needs no
   account, but the captcha must be clicked by a person. Archive the zip, the page as
   rendered, and the date. That gives us a geometry cross-check and a provenance
   record even if we do not switch.
2. **Ask Survey of India one narrow question, in writing** — to `mtr.soi@gov.in`, or
   by RTI: *may the free Administrative Boundary Database (OVSF/1M/7) be redistributed
   and used in commercial derived products, and under what attribution?* Keep the
   reply with its reference number. That single document converts the project's
   weakest supply-chain link into a citable fact, and it is the only thing that
   unblocks both the map feature and any commercial posture.

If the project is ever operated by an Indian Entity, the DST self-certification at
`geospatial.dst.gov.in` includes undertaking 10: *"the Survey of India digital
boundary data shall be used as standard for publishing political Maps of India."*
Using the SoI layer makes that undertaking true by construction; using
`LGD_Districts` does not. That is a further reason the answer above matters, and a
reason not to pretend the current layer settles it.
