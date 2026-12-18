"""Tests for the end-to-end CLI (task P3-07)."""

from __future__ import annotations

import datetime as dt

import pytest

from earth_agent.agent.refuse import Outcome, decide
from earth_agent.cli import (
    EXIT_ANSWERED,
    EXIT_CANNOT_ANSWER,
    EXIT_NEEDS_CLARIFICATION,
    EXIT_REFUSED,
    main,
    render_decision,
    render_decision_with_exit_code,
)

TODAY = dt.date(2026, 12, 17)


class TestRenderDecision:
    @pytest.mark.store
    def test_allow_renders_prose_confidence_and_provenance(self) -> None:
        decision = decide(
            "How much rain fell in Surat district during the 2023 monsoon?", today=TODAY
        )
        assert decision.outcome is Outcome.ALLOW
        text = render_decision(decision)
        assert "1333.26" in text
        assert "mm" in text
        assert "Confidence: high" in text
        assert "GPM_3IMERGDL" in text
        assert "Chart data:" in text
        assert "Map data:" in text

    def test_refuse_renders_reason_message_and_alternative(self) -> None:
        decision = decide("What was the air quality in Delhi in November 2025?", today=TODAY)
        assert decision.outcome is Outcome.REFUSE
        text = render_decision(decision)
        assert "REFUSED" in text
        assert decision.reason_code in text
        assert decision.message in text
        assert decision.suggested_alternative is not None
        assert decision.suggested_alternative in text

    def test_clarify_renders_question_and_every_option(self) -> None:
        decision = decide("Rainfall in Aurangabad in 2022", today=TODAY)
        assert decision.outcome is Outcome.CLARIFY
        text = render_decision(decision)
        assert "CLARIFICATION NEEDED" in text
        assert decision.clarification is not None
        assert decision.clarification.question in text
        for option in decision.clarification.options:
            assert option.label in text

    @pytest.mark.store
    def test_compose_rejection_renders_as_cannot_answer_not_a_number(self) -> None:
        # G14: the backfill has not reached its 2001-2020 baseline yet.
        decision = decide(
            "Rainfall in Cuttack during kharif 2021 compared with the previous 20 years.",
            today=TODAY,
        )
        assert decision.outcome is Outcome.ALLOW
        text = render_decision(decision)
        assert "CANNOT ANSWER" in text
        assert "baseline_incomplete" in text


class TestExitCodesAreDistinct:
    """Found by adversarial review: a single "0 unless REFUSE" rule gave the
    same exit code (0) to a real composed answer, a CLARIFY outcome that
    needs a human's input, and an ALLOW decision whose compose() call still
    withheld the number - a caller checking only the exit code could not
    tell any of the three apart. Each of the four outcomes now gets its own
    code."""

    @pytest.mark.store
    def test_true_answer_is_exit_answered(self) -> None:
        decision = decide(
            "How much rain fell in Surat district during the 2023 monsoon?", today=TODAY
        )
        _, code = render_decision_with_exit_code(decision)
        assert code == EXIT_ANSWERED == 0

    def test_refuse_is_exit_refused(self) -> None:
        decision = decide("What was the air quality in Delhi in November 2025?", today=TODAY)
        _, code = render_decision_with_exit_code(decision)
        assert code == EXIT_REFUSED == 1

    def test_clarify_is_exit_needs_clarification_not_zero(self) -> None:
        decision = decide("Rainfall in Aurangabad in 2022", today=TODAY)
        _, code = render_decision_with_exit_code(decision)
        assert code == EXIT_NEEDS_CLARIFICATION
        assert code != EXIT_ANSWERED

    def test_allow_but_compose_withheld_is_exit_cannot_answer_not_zero(self) -> None:
        # G14: the backfill has not reached its 2001-2020 baseline yet - an
        # ALLOW decision whose compose() call still has no number to show.
        decision = decide(
            "Rainfall in Cuttack during kharif 2021 compared with the previous 20 years.",
            today=TODAY,
        )
        assert decision.outcome is Outcome.ALLOW
        _, code = render_decision_with_exit_code(decision)
        assert code == EXIT_CANNOT_ANSWER
        assert code != EXIT_ANSWERED
        assert len({EXIT_ANSWERED, EXIT_REFUSED, EXIT_NEEDS_CLARIFICATION, EXIT_CANNOT_ANSWER}) == 4


class TestMain:
    @pytest.mark.store
    def test_main_returns_zero_for_an_allowed_question(self, capsys) -> None:
        code = main(
            [
                "--today",
                "2026-12-17",
                "How much rain fell in Surat district during the 2023 monsoon?",
            ]
        )
        assert code == 0
        out = capsys.readouterr().out
        assert "1333.26" in out

    def test_main_returns_one_for_a_refused_question(self, capsys) -> None:
        code = main(
            ["--today", "2026-12-17", "What was the air quality in Delhi in November 2025?"]
        )
        assert code == 1
        out = capsys.readouterr().out
        assert "REFUSED" in out

    def test_main_returns_distinct_code_for_clarify(self, capsys) -> None:
        code = main(["--today", "2026-12-17", "Rainfall in Aurangabad in 2022"])
        assert code == EXIT_NEEDS_CLARIFICATION
        out = capsys.readouterr().out
        assert "CLARIFICATION NEEDED" in out

    @pytest.mark.store
    def test_main_joins_multiple_argv_words_into_one_question(self, capsys) -> None:
        # argparse's nargs="+" splits an unquoted question on spaces; main()
        # must rejoin it, or every multi-word question typed without quotes
        # at a real shell would silently parse as a one-word question.
        code = main(
            ["--today", "2026-12-17", "How", "much", "rain", "fell", "in", "Surat", "in", "2023"]
        )
        assert code in (0, 1)
        out = capsys.readouterr().out
        assert out.strip()
