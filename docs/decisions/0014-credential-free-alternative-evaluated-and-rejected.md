# 14. CHIRPS and IMD gridded rainfall evaluated; the Earthdata dependency stays

- **Status:** Accepted
- **Date:** 2026-12-15
- **Phase:** P1-12
- **Resolves:** the credential-free evaluation flagged open by ADR 0004 and `docs/research/phase0-findings.md` §7
- **Evidence:** CHC's own CHIRPS v3 README (fetched and quoted verbatim, 2026-12-15); IMD's public download endpoints (confirmed live, 2026-12-15); `tools/credential_free_crosscheck.py`

## Context

Phase 0's research flagged that the whole architecture — server-side Earthdata
Login credentials, a two-token limit, a one-time per-DAAC browser authorisation
that cannot be automated, a machine-account password as a long-lived production
secret — is driven entirely by the choice to use NASA data, and that no
credential-free alternative had been costed. Two were evaluated: **CHIRPS** and
**IMD gridded rainfall**. Both are genuinely free of Earthdata Login. Neither
replaces IMERG Late, for reasons specific to each and verified against primary
sources rather than inferred.

## What was found

### CHIRPS daily is not an independent measurement of anything

This is the finding that settles the question before any agreement statistic
would matter. CHC's own README for the v3 daily product, fetched in full and
quoted verbatim:

> "Daily CHIRPS values are derived from the pentadal product. There is no
> separate daily station-blending step... Agreement between [CHIRPS] sat and
> IMERG is expected by construction and is not independent validation."

The internal metadata of the v3 daily "sat" GeoTIFF names its own lineage
directly: `/home/CHIRPS/v3.0/daily/prelim/IMERGlate-v07/...`. The operational
daily product **is IMERG Late, reweighted into pentad totals and redistributed
across days.** Computing a correlation between our IMERG-derived district
rainfall and CHIRPS daily rainfall would be reporting agreement between IMERG
and a repackaging of IMERG, presented as independent corroboration. That is
exactly the false provenance claim this project exists never to make, so no
such comparison is computed, and none should be added later without re-reading
this finding first.

CHIRPS also fails on its own merits as a backbone: v2.0 retires after this
month (December 2026); temperature coverage (CHIRTS-daily) stops at December
2016, which would remove every temperature answer if Earthdata were dropped;
and India rests on only 62–104 WMO synoptic/GTS stations with zero gauge
support above 34.1°N — no station anywhere in Ladakh.

### IMD gridded rainfall is genuinely independent, and genuinely cannot be the backbone

Confirmed live on 2026-12-15: both the 0.25° daily rainfall NetCDF and the 1°
daily temperature binaries download anonymously over plain HTTPS, no
registration, no form —
`https://imdpune.gov.in/cmpg/Griddata/RF25/ind<YYYY>_rfp25.nc` returned HTTP 200
and the expected byte count for 2023 on first request.

Three findings rule it out as a backbone, independent of whether it agrees with
IMERG:

1. **No current year.** The gauge-only archive is rebuilt roughly once a year;
   `ind2026_rfp25.nc` returns an empty body today, and the site has previously
   lagged by as much as 2.6 years. A product promising recent district rainfall
   cannot be built on an archive that does not yet contain the current year.
2. **It reproduces the Leh problem rather than solving it.** IMD's 0.25° mask
   follows India's claimed extent, emitting a full 366-day rainfall series over
   Gilgit, Skardu, Muzaffarabad and Aksai Chin — the same unadministered
   territory IMERG and MERRA-2 already carry a caveat for (ADR 0006). Switching
   to IMD would not remove that caveat; it would just move it.
3. **The licence is non-commercial-with-attribution, not open.** IMD asserts
   MoES copyright and forbids commercial reproduction without written
   permission from the competent authority. No commercial claim may rest on it,
   the same posture ADR 0012 already settled for the boundary layer.

The IMD-NCMRWF merged real-time product (the only low-latency IMD option) is
**not independent of IMERG either**: it assimilates GPM satellite rainfall
alongside gauges, so it is partly the same circularity problem as CHIRPS, in a
milder form.

### The comparison that IS honest, and what it is worth

IMD's gauge-based 0.25° archive, for a **completed historical year**, against
IMERG Late, over the same district polygons, using the same area-weighted
zonal method this project uses everywhere — is a genuine, independent
comparison, and `tools/credential_free_crosscheck.py` runs it for ten districts
chosen across coast, interior, desert, hill and northeast monsoon regimes, for
the 2023 monsoon season.

This is scoped as a **validation reference for completed years**, not a
real-time alternative and not ground truth. Goteti & Famiglietti (2024, HESS)
argue all-India precipitation may run up to 19–37% higher than IMD depending on
the comparison product, particularly in hilly terrain — "validation reference"
is the correct framing; "truth" is not.

## Decision

1. **Keep the Earthdata Login dependency.** Neither CHIRPS nor IMD can replace
   IMERG Late as the backbone. ADR 0004's open evaluation task is closed as
   evaluated-and-rejected-for-replacement, not evaluated-and-deferred.
2. **Never compute or display a CHIRPS-vs-IMERG agreement statistic.** The two
   are not independent at daily resolution; doing so would misstate what has
   been measured. If CHIRPS is ever used, it is the pentad or monthly product,
   labelled as a second opinion, never presented as validation of a daily
   number.
3. **IMD gridded rainfall may be offered as a historical validation reference**,
   for completed years only, with its own licence caveat (non-commercial,
   attribution required) and never as a replacement series for the Late
   backbone.
4. **The Leh caveat and the refuse-on-changed-districts rule stand regardless
   of data source.** Switching to a different rainfall product does not touch
   the boundary layer, and IMD's own mask shows the unadministered-territory
   problem is not specific to IMERG.

## Consequences

- No credential-free migration is planned. The machine-account provisioning
  cost recorded in ADR 0004 (one-time browser authorisation per DAAC, a
  long-lived password as a secret, the two-token limit) stands as the accepted
  cost of the product's main data source.
- A genuine independent spot-check against IMD is now runnable
  (`tools/credential_free_crosscheck.py`) and can be re-run for any completed
  year, which is useful for P1-11's broader validation effort even though it
  answers a different question than the Giovanni cross-check.
- If IMD's gauge-only archive is ever rebuilt faster, or a verified open
  licence is obtained, this decision should be revisited — but the Leh and
  temperature-coverage problems would still need separate answers.
