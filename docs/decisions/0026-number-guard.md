# 26. The number guard: mechanical enforcement of ADR 0010's one rule

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** P3-06
- **Builds on:** [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0025](0025-answer-composer.md)

## Context

ADR 0010 states the product's one non-negotiable invariant: "no number reaching a user may
pass through a language model, a chain, a graph node, or a retrieval." P3-05's composer
(ADR 0025) was built to make that checkable - every number it states passes through
`compose._record`, which both writes the value into `Answer.facts` and returns the exact
text that enters `prose`. P3-06 is the mechanical check that this promise actually holds:
re-derive every number-shaped substring of `prose` and confirm each is traceable, or fail
the whole answer. The plan's own words: "Tests must inject invented numbers and confirm
every one is rejected" - this is the one module in Phase 3 built to be paranoid rather than
efficient.

## Decisions

**Wired into `compose()` itself, not an optional gate.** The plan says a number that fails
this check "fails the answer outright." An easily-skippable check is not an enforced
invariant, so `compose()` calls `check_number_provenance` on every `ok=True` result before
returning it and downgrades to `Answer(ok=False, reason_code="number_not_traceable", ...)`
on failure. There is no route to a user-facing `Answer` that skips the guard.

**Matching is on rendered text, not parsed numeric value.** `canonical_fact_text` - the
function `_record` already used internally, now shared - is the one place a fact becomes
prose, on both sides of the composer/guard boundary. A prose number must equal, character
for character, `canonical_fact_text` applied to some fact. This is deliberately stricter
than "does the magnitude match": a float stored as `10.0` renders as `"10"`
(`f"{10.0:g}"`), so a prose string reading `"10.0"` does **not** match, even though the
magnitude is identical - because `"10.0"` is not what `_record` would have written, and
"exactly what `_record` would have written" is the whole invariant, not "a number that
happens to be numerically close to something real." Thousands separators, scientific
notation and hex literals all fail for the same reason: `_record` never produces them, so
a prose token in one of those forms can never equal a canonical fact string, by
construction - no separate rule against each form was needed.

**Dates are a different kind of claim, and are checked differently, not exempted.** A date
in prose (the query period's bounds, the day of a max/min, a baseline year range) is
provenance of *when*, not *what* - it doesn't need a numbered fact the way a measurement
does. But it is still not accepted unconditionally: a date-shaped token must match a real
day the answer rests on (one of `Answer.chart_data`'s own days, or a `baseline_chart_data`
window's day), and a `YYYY-YYYY` baseline range must match the actual span of
`baseline_chart_data`'s keys. A fabricated date that merely looks like a date is still
fabricated, and is still caught - confirmed by a dedicated test that swaps a real ISO date
for an invented one and checks the guard rejects it.

**`VerifyIssue` text is exempted by exact match against `Answer.caveats`/`limitation_texts`,
never trusted blindly.** `compose._confidence_note` folds `VerifyIssue.message` strings
(from `verify()`, a tested function reading `AnalysisResult` directly) into `prose`, and
those messages can state real numbers (a day count, a coverage percentage) that never pass
through `compose.py`'s own `_record` - they were never `compose.py`'s to record, they are
`verify.py`'s own direct output. The plan's wording explicitly includes `VerifyReport`
among the traceable sources, so these are legitimate - but the exemption is scoped to an
*exact, verbatim* match against text already present in `answer.caveats`/`limitation_texts`
(where the same `VerifyIssue` messages are independently surfaced), never a prefix,
paraphrase or "looks similar". A constructed test confirms the same numbers *without*
being present in `caveats` are still rejected - the exemption is for vouched-for text, not
a blanket amnesty for anything shaped like a coverage statistic.

## Found while building this, before the adversarial review even started

Exercising the guard against the real composer (not hand-built prose) surfaced a genuine
pre-existing defect in P3-05: `compose._confidence_note` interpolated
`result.coverage.n_cells` directly into its "this figure rests on a single grid cell (1)"
reason, without routing it through `_record`. That is exactly the defect this guard exists
to catch - a template-authored number with no traceable fact behind it. Fixed as part of
this task (`_confidence_note` now takes `facts` and records the number before stating it),
not worked around in the guard: the invariant is "every composer-authored number is
traceable," and the right fix for an untraceable one is to make it traceable, not to teach
the guard to ignore it. No gold item currently exercises this path (all 11 answerable,
non-stale gold items resolve at `confidence: high`), so this did not show up as a test
failure before the fix - it was only caught by deliberately building a single-grid-cell
fixture while testing this module, which is now a permanent regression test
(`TestConfidenceNoteNumbersAreTraceable`).

## Found by adversarial review

A 3-lens review (bypass / false-positive / call-path-coverage, each finding independently
re-verified by a second agent that reproduced the claim itself rather than trusting the
first agent's description) found two lenses clean - zero false positives on the real gold
set, and `compose()` confirmed to be the single `Answer(ok=True, ...)` construction site
with the guard an unconditional, unskippable tail of it, with no early-return path around
it - and three CONFIRMED real bypasses on the adversarial lens, all exploiting the same
underlying gap: the original number-token regex matched only plain-ASCII-shaped digit runs
(even though `\d` is Unicode-aware, "a character with a numeric value" is broader than
"a character `\d` matches"), so text outside that shape reached prose unchecked.

1. **Superscript/circled/other non-decimal numeric Unicode characters** (e.g. U+00B2 `²`)
   carry a numeric value (`unicodedata.numeric()` resolves them) but are Unicode category
   `No`, not `Nd`, so `\d` never matches them - a fabricated number written this way passed
   with zero provenance checking.
2. **A zero-width space (U+200B) inserted between two digits that each belong to a separate,
   genuinely traceable fact** breaks what the regex sees as "one token" without changing
   what a person reads: real facts `1` and `2`, joined by a zero-width space, render as
   "12" to anyone looking at the answer, while each half still matched its own fact and
   passed independently.
3. **Bidi override/control characters** (U+202A-U+202E, U+2066-U+2069) can perform the same
   join-and-hide trick by visually reordering digits instead of hiding a zero-width
   character between them.

**Fix:** a new, unconditional check (`_suspicious_characters`) runs before any of the three
rules above, over the whole blob-stripped `prose`: any invisible/bidi-control character, or
any non-ASCII character carrying a numeric value, fails the entire answer outright, by mere
presence - not interpreted, not parsed, just treated as proof the text did not pass through
`canonical_fact_text`, which never produces either kind of character. This is the "strip
dropped vs. hard-fail-on-presence" choice named as open in the original task: hard-fail is
what shipped, because `compose.py`'s templates are entirely under this codebase's control
and have no legitimate reason to ever emit such a character, so there is no case where
silently stripping and continuing would be more correct than refusing outright. A
regression test pins each of the three bypasses (reproducing the exact case the review
found) and a fourth test confirms the fix is not a blanket rejection of non-ASCII text -
genuine diacritics and symbols (`Śrīnagar`, a degree sign) still pass.

## Consequences

- The guard's scope is prose text only, not `Answer.caveats`/`limitation_texts`/`provenance`
  as separate fields - those are structured data a renderer is trusted to show as given, not
  freely composed sentences a template authored. If a future change starts concatenating
  caveats into prose in some new way, re-check that the new text is either `_record`-backed
  or an exact match against an already-vouched-for string.
- Unicode decimal digits (any script, not just ASCII) are recognised by the number-token
  regex without special-casing, because Python's `re` module treats `\d` as matching any
  Unicode category-Nd character by default. A fabricated number written in another script's
  numerals is still caught - tested directly with fullwidth digits.
- A fabricated number that happens to share a magnitude with a real fact, but reaches prose
  in a form `_record` would never produce (comma-grouped, extra trailing zero, scientific
  notation), is still rejected. This is intentionally stricter than "is the number honest" -
  it enforces "is this number provably the one the composer actually computed," which is
  the stronger and correct property for a system whose entire claim rests on traceability.
