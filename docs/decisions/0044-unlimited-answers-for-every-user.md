# 44. Unlimited answers for every user

- **Status:** Accepted. Chosen by the owner on 2026-12-19
- **Date:** 2026-12-19
- **Phase:** P4 follow-up (no plan task)
- **Amends:** [ADR 0034](0034-quotas-rate-limits-and-the-free-tier-ceiling.md) (the monthly quota only) and U5 in the implementation plan

## Context

U5 gave a free account 20 answers a month, and ADR 0034 enforced it. Earlier on 2026-12-19 the
owner asked for unlimited answers. That change was made only in the developer's own `.env`
(`EARTH_AGENT_API_FREE_ANSWERS_PER_MONTH=100000`). The deployed app kept the default of 20 and showed
"12 of 20 answers left". The owner's request was for every user, everywhere.

## Decision

- **A monthly allowance of `0` means unlimited, and `0` is now the default** in both
  `ApiSettings.free_answers_per_month` and `Settings.free_tier_answers_per_month`. No environment
  variable is needed, so no deployment can fall back to a cap.
- **With no cap, `/api/auth/me` reports no limit.** It returns
  `{"unlimited": true, "limit": null, "remaining": null}` plus the count used. The web app then shows
  no "answers left" counter anywhere, and the account menu says "Free plan · unlimited answers".
- **The cap is still a setting.** Setting a number brings it back, with the same behaviour and tests
  as ADR 0034. The test suite pins 20 so those tests keep testing it; separate tests cover the
  unlimited default.

## What still limits a user, and why it stays

"Unlimited" means no monthly allowance. Two limits from ADR 0034 remain, because they protect the
service rather than ration it:

- **Rate limits: 6 questions a minute and 100 a day per user.** They stop a script or a stuck client
  from flooding the service. A person asking questions will not meet them.
- **The free-tier ceiling: 400 jobs a day and 6,000 a month across everyone.** Vercel Hobby pauses an
  account that exceeds its allowance and does not resume it on its own, which would take the site
  down for everyone. If the ceiling is reached, the app says so plainly ("at capacity").

## Consequences

- No user sees a monthly count, and no user is told they have run out.
- **The free-tier ceiling is now the only thing between heavy use and a paused Vercel account.** Watch
  it once the site is public, and raise it only with a paid plan.
- **The Gemini and Groq free tiers have their own daily limits.** When both are used up, the AI report
  is skipped and the plain answer is shown (ADR 0042), so unlimited questions never become wrong
  answers.
