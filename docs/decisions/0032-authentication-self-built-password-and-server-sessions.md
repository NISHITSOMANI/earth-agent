# 32. Authentication: self-built email + password, server-side sessions (resolves D-AUTH)

- **Status:** Accepted — chosen by the project owner on 2026-12-18 from the options below
- **Date:** 2026-12-18
- **Phase:** P4-02, resolves D-AUTH
- **Builds on:** [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0031](0031-api-job-model-and-the-one-door-into-the-agent.md)

## Context

D-AUTH was the one open decision Phase 4 inherited. The constraints: Vercel Hobby's Python runtime
(serverless, non-commercial, 4 CPU-hours/month of Active CPU), a beta audience of 20–50 journalists
and NGO staff (P6-02), and quotas (P4-03) and an audit log (P4-04) that need a stable user id.
G4 needs staging to stay up and inside free-tier limits for a week.

## Options evaluated (free-tier terms checked 2026-12-18)

| Option | For | Against |
|---|---|---|
| **Self-built email + password** | No vendor; user data stays in our own Postgres; fully testable in CI with no keys; works the same on any host | We own password storage; no password reset or email verification until an email provider exists |
| Clerk (managed) | Hosted sign-up and login, verification, reset and Google login; free plan is 50,000 monthly *retained* users since 2026-02-05 | Users' emails and credentials processed by a third party; an account and keys to manage; vendor lock-in for user ids |
| Self-built magic link | No passwords stored at all | Needs an email-sending provider (another account and key) from day one |
| Supabase Auth | Free, full-featured | Free projects **pause after 7 days of low activity** — directly at odds with G4's week on staging |

**Chosen: self-built email + password**, recommended and confirmed by the owner. At 20–50 beta users,
a vendor buys features (social login, reset flows) the beta does not need yet, at the cost of sending
a third party the personal data of people we promised a careful product. The decision is cheap to
revisit: user ids are ours, so a managed provider can be added later by linking identities.

## Decision

- **Passwords:** argon2id (`argon2-cffi`, library defaults: 64 MiB, t=3, p=4). Measured ~0.1 s per hash
  on the dev machine. Against Vercel Hobby's 4 CPU-hours/month that is roughly 140,000 logins, far
  beyond the beta's needs. Hashes rehash automatically if the parameters are raised later.
  Minimum length 10 characters, maximum 256, and the password may not equal the email. No
  composition rules (NIST SP 800-63B advises against them).
- **Sessions:** server-side rows in Postgres, not JWTs. A session must be revocable (logout, a
  compromised account), and a stateless token cannot be revoked without a server-side list anyway.
  The cookie holds a 256-bit random token; the database stores only its **SHA-256**, so a leaked
  database row cannot be replayed as a session. 30-day absolute expiry.
- **Cookie:** `ea_session`, `HttpOnly`, `SameSite=Lax`, `Path=/api`, `Secure` outside local
  development. JavaScript never sees it.
- **CSRF, defence in depth on top of `SameSite=Lax`:** state-changing requests must not carry a
  non-JSON `Content-Type` (a cross-site HTML form cannot send `application/json`, and cannot omit the
  header), and a browser `Origin` header, when present, must be the API's own origin or a configured
  one.
- **No enumeration via login:** a wrong email and a wrong password get the same message, and an
  unknown email still pays for an argon2 verify, so response time doesn't reveal which was wrong.
  Sign-up does say an email is taken, which is a deliberate usability trade-off. Brute force is
  P4-03's rate limiting, not this module's.
- **Every job belongs to a user.** Submitting and reading jobs requires a session, and another user's
  job is reported as `job_not_found`, never "forbidden", so ids can't be probed.

## Consequences

- **No password reset in v1.** A user who forgets their password is helped by hand (the owner can
  delete the account so they can sign up again). Adding reset means choosing an email provider. That
  is a vendor decision for later, recorded here so nobody assumes reset exists.
- **No email verification.** Anyone can sign up with an address they don't own. Quotas are per
  account, so this matters for abuse, which P4-03's global ceiling bounds.
- We hold password hashes, so the database URL is a secret that matters. It lives in Vercel's
  environment settings, never in the repository.
