# 4. Earthdata credentials: one machine account, users never touch it

- **Status:** Accepted
- **Date:** 2026-12-14
- **Phase:** P0-04
- **Evidence:** [Phase 0 research findings §2.3](../research/phase0-findings.md)

## Context

Every NASA data endpoint tested — GES DISC HTTPS, OPeNDAP, and the `s3credentials` endpoint — redirects
to `urs.earthdata.nasa.gov`. **There is no anonymous access path.** A purely client-side application
cannot fetch this data at all.

There is also no public third-party OAuth registration path: application onboarding is restricted to
ESDIS-approved, EOSDIS-deployed applications. So we cannot have end users authenticate with their own
Earthdata accounts.

NASA User Services confirmed in May 2025 that "there is no distinction between user accounts and service
accounts", so a dedicated machine account is explicitly permitted.

Two limits were found that break the obvious design: an Earthdata account may hold **at most two valid
tokens**, and `find_or_create_token` requires HTTP Basic auth with the account password. "Mint tokens
programmatically" therefore means *storing the account password as a long-lived production secret*.

## Decision

1. **One dedicated Earthdata Login machine account**, with its own email address, used solely by the
   ingestion job. Never a personal account.
2. **End users never touch an Earthdata-protected endpoint.** The service stores and serves only derived
   district statistics. This keeps the credential entirely server-side and avoids distorting NASA's
   access metrics.
3. **Credentials live in the ingestion environment only** — a GitHub Actions secret for the scheduled
   job, and a local `.netrc` for development. They are never present in the web application's
   environment, because the web application never needs them.
4. **Token rotation is a designed failure mode, not an afterthought.** The ingestion job must handle
   expiry explicitly, and the two-token ceiling means there is exactly one spare.

## Confirmed in practice (2026-12-14)

Authentication through `~/_netrc` worked on the first attempt, and CMR search returned granules
anonymously. Downloads then failed with `EulaNotAccepted`:

```
earthaccess.exceptions.EulaNotAccepted: Eula Acceptance Failure for
https://data.gesdisc.earthdata.nasa.gov/data/GPM_L3/GPM_3IMERGDL.07/...
```

**Each DAAC requires a one-time application authorisation in the Earthdata profile** — for these
products, *NASA GESDISC DATA ARCHIVE*, approved at `urs.earthdata.nasa.gov/profile` under Applications →
Authorized Apps. It is a click in a browser and **cannot be done programmatically**. Approving it
unblocked both IMERG and MERRA-2 immediately.

Two consequences for the design:

1. **The machine account needs the same approval**, performed by a human once, before the scheduled
   ingestion job will ever succeed. Provisioning that account is therefore not purely a secrets task.
   A fresh account with valid credentials still cannot download anything.
2. **Adding a product from a new DAAC is a manual step**, not a config change. LP DAAC (for HLS and
   MODIS, in v1.5) will need its own authorisation.

`tools/verify_earthdata.py` detects this failure and names the application to approve, rather than
surfacing a stack trace.

## Consequences

- The web tier holds no NASA credentials at all, which removes a whole class of leak.
- Any future feature that proxies raw granules, or re-runs a notebook server-side, breaks this model and
  needs written confirmation from Earthdata Support first. NASA has published nothing either way on one
  machine account serving many anonymous end users; serving only derived statistics makes the question
  moot, and we should keep it that way.
- Storing the account password as a production secret is a real risk. It is accepted because the
  alternative — no automated ingestion — is worse, and because the account is purpose-built and holds
  nothing else of value.
- If the EDL dependency ever becomes untenable, [ADR 0005](0005-imerg-late-run-as-backbone.md)'s
  single-product design makes substituting a credential-free source (CHIRPS, IMD gridded) a contained
  change. That alternative is now a P1 evaluation task.
