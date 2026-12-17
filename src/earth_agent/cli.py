"""End-to-end command-line entry point: one plain-English question in, the
full pipeline's outcome printed out (task P3-07).

    python -m earth_agent.cli "How much rain fell in Surat during the 2023 monsoon?"
    python -m earth_agent.cli "What was the rainfall in Pune during the 1975 monsoon?"
    python -m earth_agent.cli "Rainfall in Aurangabad in 2022" --today 2026-12-17

This module, not :mod:`tools`, is where the CLI lives. Everything under
``tools/`` (``benchmark_planner.py``, ``golden.py``, ``ingest.py``, ...) is a
development script: it reaches into the installed package via a
``sys.path.insert`` hack because ``tools/`` is never itself installed. A CLI
is the opposite kind of thing - it is product surface a real user runs - so it
belongs inside the installed package, importable and runnable the normal way
(``python -m earth_agent.cli``) with no path hack and no dependency on the
repository layout. If this project ever adds a ``console_scripts`` entry point
(``pyproject.toml`` has none today - deliberately minimal, per Phase 0's own
"keep dependencies minimal" note), this module is exactly what it would point
at.

This command runs the real pipeline and nothing else: :func:`earth_agent.agent.refuse.decide`
decides ALLOW/REFUSE/CLARIFY, and for ALLOW, :func:`earth_agent.agent.compose.compose`
turns the decision into a composed :class:`~earth_agent.agent.compose.Answer`
(which has already passed the number guard, P3-06, by the time it is
returned). There is no formatting choice here that bypasses either: a REFUSE
or CLARIFY decision is rendered straight from its own ``.message``/
``.suggested_alternative``/``.clarification`` fields, exactly as P3-04's
module docstring says a caller should, and an ALLOW decision is rendered
straight from the composed ``Answer``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys

from earth_agent.agent.compose import Answer, compose
from earth_agent.agent.refuse import Decision, Outcome, decide

__all__ = [
    "EXIT_ANSWERED",
    "EXIT_CANNOT_ANSWER",
    "EXIT_NEEDS_CLARIFICATION",
    "EXIT_REFUSED",
    "main",
    "render_decision",
    "render_decision_with_exit_code",
]


#: Exit codes. ``ALLOW`` with ``Answer.ok=True`` is the only "we actually
#: answered" case; every other outcome is a distinct non-zero code so a
#: calling script can tell them apart without parsing the printed text.
#: Found by adversarial review: a single "0 unless REFUSE" rule conflated a
#: real answer with an ALLOW decision whose compose() call still withheld the
#: number (0 either way), and conflated CLARIFY - which needs a human's
#: input, not a final answer at all - with a successful answer (also 0).
EXIT_ANSWERED = 0
EXIT_REFUSED = 1
EXIT_NEEDS_CLARIFICATION = 2
EXIT_CANNOT_ANSWER = 3


def _render_allow(decision: Decision) -> tuple[str, int]:
    answer: Answer = compose(decision)
    lines: list[str] = []
    if not answer.ok:
        lines.append(f"CANNOT ANSWER  [{answer.reason_code}]")
        lines.append(answer.message)
        return "\n".join(lines), EXIT_CANNOT_ANSWER

    lines.append(answer.prose)
    lines.append(f"\nConfidence: {answer.confidence}")
    if answer.caveats:
        lines.append("Caveats:")
        lines.extend(f"  - {c}" for c in answer.caveats)
    if answer.limitation_texts:
        lines.append("Limitations:")
        lines.extend(f"  - {text}" for text in answer.limitation_texts)
    lines.append(
        f"\nChart data: {len(answer.chart_data)} day(s)"
        + (
            f", {len(answer.baseline_chart_data)} baseline year(s)"
            if answer.baseline_chart_data
            else ""
        )
    )
    lines.append(f"Map data: {answer.map_data}")
    if answer.provenance is not None:
        lines.append(f"Provenance: {answer.provenance.citable}")
    elif answer.provenance_note is not None:
        lines.append(f"Provenance: (unavailable) {answer.provenance_note}")
    lines.append(answer.notebook_note)
    return "\n".join(lines), EXIT_ANSWERED


def _render_refuse(decision: Decision) -> tuple[str, int]:
    lines = [f"REFUSED  [{decision.reason_code}]", decision.message]
    if decision.suggested_alternative:
        lines.append(f"\nTry instead: {decision.suggested_alternative}")
    return "\n".join(lines), EXIT_REFUSED


def _render_clarify(decision: Decision) -> tuple[str, int]:
    clarification = decision.clarification
    assert clarification is not None
    lines = [f"CLARIFICATION NEEDED\n{clarification.question}"]
    for i, option in enumerate(clarification.options, start=1):
        lines.append(f"  {i}. {option.label}")
    return "\n".join(lines), EXIT_NEEDS_CLARIFICATION


def render_decision_with_exit_code(decision: Decision) -> tuple[str, int]:
    """Render any :class:`~earth_agent.agent.refuse.Decision` as plain text,
    with the exit code that distinguishes the four things a decision can mean.

    The one branch for each :class:`~earth_agent.agent.refuse.Outcome`: ALLOW
    composes (running the number guard along the way, and distinguishing a
    real answer from one :func:`~earth_agent.agent.compose.compose` still
    withheld); REFUSE and CLARIFY are rendered straight from the fields the
    refusal engine already filled in, exactly as its own module docstring
    says a caller should - there is nothing left to compute for either.
    """
    if decision.outcome is Outcome.ALLOW:
        return _render_allow(decision)
    if decision.outcome is Outcome.REFUSE:
        return _render_refuse(decision)
    return _render_clarify(decision)


def render_decision(decision: Decision) -> str:
    """The text :func:`render_decision_with_exit_code` would print, alone."""
    text, _ = render_decision_with_exit_code(decision)
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="+", help="a plain-English question")
    parser.add_argument(
        "--today",
        type=dt.date.fromisoformat,
        default=None,
        help="anchor relative terms ('yesterday', 'this monsoon') to this date (YYYY-MM-DD); "
        "defaults to the real current date",
    )
    args = parser.parse_args(argv)
    question = " ".join(args.question)

    decision = decide(question, today=args.today)
    text, exit_code = render_decision_with_exit_code(decision)
    print(text)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
