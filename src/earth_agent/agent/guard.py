r"""The number guard: the mechanical check behind ADR 0010's one rule (task P3-06).

> No number reaching a user may pass through a language model, a chain, a
> graph node, or a retrieval.

P3-05's composer already builds towards this: every number it states passes
through :func:`~earth_agent.agent.compose._record`, which both writes the
value into :data:`~earth_agent.agent.compose.Answer.facts` and returns the
exact text that goes into ``prose``. That makes the promise checkable, not
just stated - :func:`check_number_provenance` re-derives every number-shaped
substring of ``prose`` and confirms each one is literally present among the
facts, or among a small set of other text this module judges equally safe to
trust. If even one is not, the answer is withheld, not shown with an asterisk.

**This is wired into :func:`~earth_agent.agent.compose.compose` itself.**
A check nobody is forced to call is not an enforced invariant; ``compose()``
calls this module on every ``ok=True`` result before returning it, so there is
no route to a user-facing :class:`~earth_agent.agent.compose.Answer` that
skips it.

**Three kinds of text in ``prose``, three rules:**

1. **A measured number** (a total, a percentile, a day count, ...) must equal,
   character for character, :func:`~earth_agent.agent.compose.canonical_fact_text`
   applied to some value in ``answer.facts``. Comparing rendered *text*, not
   parsed numeric value, is deliberate: ``canonical_fact_text`` is the one
   place a fact becomes prose, on both sides of the composer/guard boundary,
   so a value that could only reach prose through some other formatting
   (a thousands separator, an extra trailing zero, scientific notation, a
   different base) necessarily fails to match - not because those forms are
   especially dangerous, but because "exactly what ``_record`` would have
   written" is the whole invariant, and anything else is definitionally
   unaccounted for.
2. **A date** (the query period's bounds, the day of a max/min, a baseline
   window's own days) is provenance of *when*, not *what*, and does not need
   a numbered fact the way a measurement does - but it is still not accepted
   unconditionally. A date-shaped token in ``prose`` must match a real day the
   answer actually rests on: a day in :data:`Answer.chart_data` or in one of
   :data:`Answer.baseline_chart_data`'s windows (which between them cover the
   query period and, for an anomaly, every baseline year), or a baseline
   year-range matching the span of ``baseline_chart_data``'s own keys. A
   fabricated date that happens to look like a date is still fabricated, and
   is still caught.
3. **Text already vouched for elsewhere on the same** :class:`~earth_agent.agent.compose.Answer`
   - a :class:`~earth_agent.engine.verify.VerifyIssue` message folded into the
   confidence note, which may itself state a real, independently-computed
   coverage percentage or day count - is exempted by exact substring match
   against :data:`Answer.caveats`/``limitation_texts``, not trusted blindly.
   Those messages are not freely composed text: they are the direct output of
   :func:`~earth_agent.engine.verify.verify`, a tested function reading
   :class:`~earth_agent.engine.analysis.AnalysisResult` - which is to say,
   they are exactly the kind of source ADR 0010 and the implementation plan
   both name ("traceable to the computed AnalysisResult/AnomalyResult/
   VerifyReport fields"), just not routed through this module's own
   ``facts`` dict, which is only ever populated by ``compose.py``'s *own*
   authored sentences. The same reasoning is why this exemption is scoped to
   an exact, verbatim match of a string this module can already see on
   ``answer`` - never a prefix, a paraphrase, or "looks similar".

Anything in ``prose`` that is not accounted for by one of the three rules
above fails the whole answer. There is no partial credit: a mostly-honest
sentence with one invented number is exactly the failure this module exists
to prevent, not a near miss.

**A fourth rule, added after adversarial review found it was needed: no
invisible or non-ASCII-numeric character, anywhere.** A zero-width space
hidden between two digits that each belong to a separate real fact breaks
what the token regex sees as "one number" without changing what a person
reads - two honest facts "1" and "2" become a fabricated "12". A bidi-control
character can do the same by visually reordering digits. And a superscript,
circled or Roman-numeral digit is not matched by ``\d`` at all, so it passed
every check above with no provenance behind it whatsoever.
:func:`_suspicious_characters` checks for both categories *before* the rules
above run, over the whole (blob-stripped) ``prose``, and fails the entire
answer if either appears anywhere - not by trying to correctly interpret such
a character, but by treating its mere presence as proof the text did not
pass through :func:`~earth_agent.agent.compose.canonical_fact_text`, the one
function that is allowed to put a number in prose and which never produces
either kind of character.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from earth_agent.agent.compose import canonical_fact_text

if TYPE_CHECKING:  # pragma: no cover
    from earth_agent.agent.compose import Answer

__all__ = ["GuardResult", "check_number_provenance"]

#: A calendar date, ``YYYY-MM-DD`` - the shape :meth:`datetime.date.isoformat`
#: and :attr:`~earth_agent.engine.spec.Period.label` both produce.
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")

#: A baseline year range, ``YYYY-YYYY`` - :attr:`~earth_agent.engine.spec.BaselineSpec.label`'s
#: own shape. Four digits on each side distinguishes it from an ISO date
#: (whose middle group is always two digits), so the two patterns never
#: compete for the same text.
_YEAR_RANGE_RE = re.compile(r"\b\d{4}-\d{4}\b")

#: Any number-shaped span of text, after dates and trusted blobs are removed:
#: an optional sign, a hex literal or a decimal run (with optional thousands
#: commas, a fractional part, scientific notation), and an optional trailing
#: percent sign. ``\d`` is Unicode-aware by default (no ``re.ASCII``), so a
#: digit written in another script's numerals is still recognised as a number
#: needing provenance, not silently skipped.
_NUMBER_TOKEN_RE = re.compile(r"[+-]?(?:0[xX][0-9a-fA-F]+|\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?)%?")

#: Zero-width and bidi-control characters. Found by adversarial review: a
#: zero-width space (U+200B) inserted between two digits that each belong to
#: a separate, genuinely traceable fact breaks the regex's notion of "one
#: token" without changing how a human reads it - two real facts "1" and "2"
#: become a fabricated "1​2", read as "12", while each half still passes
#: on its own. A bidi override does the same thing by visually reordering
#: digits instead of hiding a join. Legitimate composed prose never contains
#: any of these - it is built from ASCII punctuation, English words and
#: :func:`~earth_agent.agent.compose.canonical_fact_text`'s own output - so
#: their mere presence, anywhere, fails the whole check; there is no
#: "correct" way to interpret text that contains one.
_INVISIBLE_CONTROL_CHARS: frozenset[str] = (
    frozenset("​‌‍­﻿⁠")
    | {chr(c) for c in range(0x202A, 0x202F)}
    | {chr(c) for c in range(0x2066, 0x206A)}
)


@dataclass(frozen=True, slots=True)
class GuardResult:
    """Whether every number-shaped span of ``prose`` was accounted for."""

    ok: bool
    #: The exact substrings that could not be traced to a fact, a real date,
    #: or an already-vouched-for blob of text. Empty when ``ok``.
    untraceable: tuple[str, ...] = field(default=())


def _digits_to_ascii(token: str) -> str | None:
    """``token`` with every Unicode decimal digit mapped to its ASCII digit.

    ``None`` if any character is not plain punctuation/sign/exponent marker or
    a Unicode decimal digit - an un-parseable token is treated as suspicious,
    not ignored.
    """
    out = []
    for ch in token:
        if ch in "+-.,eExX%" or ch in "abcdefABCDEF":
            out.append(ch)
            continue
        try:
            out.append(str(unicodedata.digit(ch)))
        except (TypeError, ValueError):
            return None
    return "".join(out)


def _suspicious_characters(text: str) -> list[str]:
    """Every character in ``text`` this module refuses to reason about at all,
    in order of first appearance, duplicates included.

    Two kinds, both found by adversarial review: an invisible/bidi-control
    character (see :data:`_INVISIBLE_CONTROL_CHARS`), and a non-ASCII
    character that carries a numeric value - a superscript digit, a circled
    number, a vulgar fraction, a Roman numeral - none of which ``\\d`` matches,
    all of which a person reads as a number. ``canonical_fact_text`` never
    produces one, so any that appears in prose is not "a number in an unusual
    format" to be parsed, but a sign the text did not pass through the one
    allowed choke point - exactly as suspicious as an invisible character, and
    treated the same way: the whole answer fails, rather than this module
    trying to correctly interpret text it cannot vouch for the origin of.
    """
    found = []
    for ch in text:
        if ch in _INVISIBLE_CONTROL_CHARS or (
            not ch.isascii() and unicodedata.numeric(ch, None) is not None
        ):
            found.append(ch)
    return found


def _legitimate_dates(answer: Answer) -> set[str]:
    """Every day this answer actually rests on, as ISO text."""
    days = {point.date.isoformat() for point in answer.chart_data}
    # A comparison's other period (ADR 0039) is a day the answer rests on too.
    days.update(point.date.isoformat() for point in answer.compare_chart_data)
    for window in answer.baseline_chart_data.values():
        days.update(point.date.isoformat() for point in window)
    return days


def _legitimate_year_ranges(answer: Answer) -> set[str]:
    """The one baseline year range this answer could honestly state, if any."""
    if not answer.baseline_chart_data:
        return set()
    years = sorted(answer.baseline_chart_data)
    return {f"{years[0]}-{years[-1]}"}


def _strip_trusted_blobs(prose: str, answer: Answer) -> str:
    """Blank out every verbatim occurrence of text already vouched for
    elsewhere on ``answer`` - see the module docstring's rule 3.

    That includes the place's own name, as the region resolver gave it
    (``map_data["label"]``). Two districts carry a number in their name -
    North and South 24 Parganas - and without this every answer about them
    was withheld as an untraceable "24". Found by the explorer (ADR 0043),
    which asks every district at once. The name comes from the district
    index, never from a computation, and only its exact text is exempted:
    a "24" anywhere else in the sentence is still checked.
    """
    scrubbed = prose
    label = answer.map_data.get("label") if answer.map_data else None
    for blob in (*answer.caveats, *answer.limitation_texts, *([label] if label else [])):
        if blob:
            scrubbed = scrubbed.replace(blob, " " * len(blob))
    return scrubbed


def check_number_provenance(answer: Answer) -> GuardResult:
    """Confirm every number-shaped span of ``answer.prose`` is traceable.

    A no-op (always ``ok``) for ``answer.ok is False``: a refusal/no-number
    outcome carries no ``prose`` to check - :mod:`earth_agent.agent.refuse`
    and this module's own callers already withhold the number in that case.
    """
    if not answer.ok:
        return GuardResult(ok=True)

    scrubbed = _strip_trusted_blobs(answer.prose, answer)

    suspicious = _suspicious_characters(scrubbed)
    if suspicious:
        return GuardResult(
            ok=False,
            untraceable=tuple(
                f"<suspicious character U+{ord(ch):04X} {unicodedata.name(ch, '?')!r}>"
                for ch in dict.fromkeys(suspicious)
            ),
        )

    legitimate_dates = _legitimate_dates(answer)
    legitimate_ranges = _legitimate_year_ranges(answer)
    untraceable: list[str] = []

    def _check_date(match: re.Match[str]) -> str:
        token = match.group(0)
        if token not in legitimate_dates:
            untraceable.append(token)
        return " " * len(token)

    def _check_range(match: re.Match[str]) -> str:
        token = match.group(0)
        if token not in legitimate_ranges:
            untraceable.append(token)
        return " " * len(token)

    scrubbed = _ISO_DATE_RE.sub(_check_date, scrubbed)
    scrubbed = _YEAR_RANGE_RE.sub(_check_range, scrubbed)

    canonical_facts = {canonical_fact_text(v) for v in answer.facts.values()}
    for match in _NUMBER_TOKEN_RE.finditer(scrubbed):
        token = match.group(0)
        core = token[:-1] if token.endswith("%") else token
        ascii_core = _digits_to_ascii(core)
        if ascii_core is None or ascii_core not in canonical_facts:
            untraceable.append(token)

    return GuardResult(ok=not untraceable, untraceable=tuple(untraceable))
