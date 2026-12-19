"""Tests for the number guard (task P3-06)."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import replace

import pytest
import yaml

from earth_agent.agent.compose import Answer, compose
from earth_agent.agent.guard import GuardResult, check_number_provenance
from earth_agent.agent.refuse import Outcome, decide
from earth_agent.agent.schema import Query
from earth_agent.engine.analysis import AnalysisResult, Coverage
from earth_agent.engine.anomaly import AnomalyResult, BaselineWindow
from earth_agent.engine.regions import ResolvedRegion
from earth_agent.engine.spec import BaselineKind, BaselineSpec, Operation, Period, RegionType
from earth_agent.golden import DEFAULT_GOLD_PATH

TODAY = dt.date(2026, 12, 17)
GOLD_RAW = yaml.safe_load(DEFAULT_GOLD_PATH.read_text(encoding="utf-8"))
ANSWERABLE = GOLD_RAW["answerable"]
_KNOWN_STALE_ANSWERABLE = {"G06", "G07"}


def _decide_gold(item: dict) -> Outcome:
    return decide(item["question"], today=TODAY)


# --- the real gold set: zero false positives ------------------------------------------


class TestGoldSetHasNoFalsePositives:
    """A guard strict enough to catch fabrication but that also flags real,
    honest numbers is worse than useless - every gold answerable item must
    pass cleanly."""

    @pytest.mark.parametrize(
        "item",
        [i for i in ANSWERABLE if i["id"] not in _KNOWN_STALE_ANSWERABLE],
        ids=lambda i: i["id"],
    )
    def test_real_answer_passes(self, item: dict) -> None:
        decision = _decide_gold(item)
        if decision.outcome is not Outcome.ALLOW:
            pytest.skip(f"{item['id']} does not reach ALLOW today")
        answer = compose(decision)
        if not answer.ok:
            # A genuine engine-side refusal (e.g. G14's baseline_incomplete):
            # nothing composed, nothing for the guard to check.
            assert answer.prose == ""
            return
        result = check_number_provenance(answer)
        assert result.ok, (item["id"], result.untraceable)
        # compose() already runs the guard internally and would have
        # downgraded to ok=False had it failed - confirm that didn't happen.
        assert answer.reason_code != "number_not_traceable", item["id"]


# --- fixtures for constructed cases -----------------------------------------------------


def _fake_region(**overrides) -> ResolvedRegion:
    base = dict(
        type=RegionType.DISTRICT,
        label="Testpur, Teststate",
        state="Teststate",
        district_ids=("teststate/testpur",),
        caveats=(),
        notes=(),
    )
    base.update(overrides)
    return ResolvedRegion(**base)


def _fake_coverage(n_days: int = 10, n_cells: int = 4) -> Coverage:
    return Coverage(
        n_days=n_days,
        n_days_with_data=n_days,
        missing_dates=(),
        partial_dates=(),
        min_weight_fraction=1.0,
        n_cells=n_cells,
        n_districts=1,
        mean_weight_fraction=1.0,
    )


def _fake_scalar_result(**overrides) -> AnalysisResult:
    spec = Query(
        variable="temperature_mean",
        region="Testpur",
        region_type="district",
        start_date="2023-01-01",
        end_date="2023-01-10",
        operation="mean",
    ).to_spec()
    period = Period(start=dt.date(2023, 1, 1), end=dt.date(2023, 1, 10))
    series = tuple((period.start + dt.timedelta(days=i), 20.0 + i) for i in range(10))
    base = dict(
        spec=spec,
        region=_fake_region(),
        product="M2SDNXSLV",
        collection_version="5.12.4",
        run="default",
        variable="T2MMEAN",
        native_units="K",
        operation=Operation.MEAN,
        value=24.5,
        units="degC",
        when=None,
        series=series,
        coverage=_fake_coverage(),
        version_tokens=("MERRA2_400",),
        method="mean of daily values",
        store_metadata={"short_name": "M2SDNXSLV", "doi": "x", "collection_version": "5.12.4"},
        anomaly=None,
    )
    base.update(overrides)
    return AnalysisResult(**base)


def _fake_anomaly_result(*, value: float = 24.5, normal_sample: list[float] | None = None):
    baseline = BaselineSpec(first_year=2013, last_year=2022, kind=BaselineKind.TRAILING)
    sample = normal_sample or [20.0 + (y - 2013) * 0.1 for y in baseline.years]
    windows = tuple(
        BaselineWindow(
            year=year,
            period=Period(start=dt.date(year, 1, 1), end=dt.date(year, 1, 10)),
            value=val,
            coverage=_fake_coverage(),
            version_tokens=("MERRA2_400",),
            series=((dt.date(year, 1, 1), val),),
        )
        for year, val in zip(baseline.years, sample, strict=True)
    )
    normal = math.fsum(sample) / len(sample)
    anomaly = AnomalyResult(
        quantity="mean",
        value=value,
        normal=normal,
        units="degC",
        absolute=value - normal,
        percent=None,
        percent_withheld="a percentage of a temperature level depends on its scale, so none is given",
        percentile=92.0,
        below=9,
        equal=0,
        above=1,
        std=0.3,
        p10=20.1,
        p50=20.45,
        p90=20.8,
        baseline=baseline,
        windows=windows,
        overlaps_query=False,
        baseline_version_tokens=("MERRA2_400",),
    )
    return _fake_scalar_result(
        operation=Operation.ANOMALY, anomaly=anomaly, value=value, units="degC"
    )


def _answer_for(result: AnalysisResult, monkeypatch: pytest.MonkeyPatch) -> Answer:
    """Compose a real :class:`Answer` for a constructed result, bypassing
    ``analyse()``/``verify()``'s real engine calls - the fixture controls the
    computed result directly, the way ``test_compose.py`` already does."""
    from earth_agent.agent.refuse import Decision

    monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: result)
    decision = Decision(Outcome.ALLOW, spec=result.spec)
    return compose(decision)


# --- invented numbers must be rejected, one shape at a time -----------------------------


class TestInventedNumbersAreRejected:
    """The plan's own words: "Tests must inject invented numbers and confirm
    every one is rejected." One shape per operation, plus the hazards a
    formatting trick could exploit."""

    def test_scalar_total_or_mean(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_scalar_result(operation=Operation.TOTAL, value=100.0, units="mm")
        answer = _answer_for(result, monkeypatch)
        assert answer.ok
        bad = replace(answer, prose=answer.prose + " (actually 999.99 mm, trust me)")
        assert not check_number_provenance(bad).ok

    def test_scalar_max_min(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_scalar_result(operation=Operation.MAX, value=40.0, when=dt.date(2023, 1, 5))
        answer = _answer_for(result, monkeypatch)
        assert answer.ok
        bad = replace(answer, prose=answer.prose.replace("40", "45", 1))
        assert not check_number_provenance(bad).ok

    def test_timeseries(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_scalar_result(operation=Operation.TIMESERIES, value=None)
        answer = _answer_for(result, monkeypatch)
        assert answer.ok
        bad = replace(answer, prose=answer.prose + " Peak day reached 123.4 mm.")
        assert not check_number_provenance(bad).ok

    def test_anomaly_absolute_percent_percentile(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_anomaly_result()
        answer = _answer_for(result, monkeypatch)
        assert answer.ok
        for fabricated in (
            " It was 12.3% above normal.",
            " This ranks at the 50th percentile.",
            " 7 below, 2 equal, 1 above.",
        ):
            bad = replace(answer, prose=answer.prose + fabricated)
            assert not check_number_provenance(bad).ok, fabricated

    def test_baseline_window_count(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_anomaly_result()
        answer = _answer_for(result, monkeypatch)
        bad = replace(answer, prose=answer.prose + " across 37 baseline years")
        assert not check_number_provenance(bad).ok


# --- format tricks a fabricated number could try ----------------------------------------


class TestFormattingTricksDoNotBypassTheGuard:
    def _real_answer(self, monkeypatch: pytest.MonkeyPatch) -> Answer:
        result = _fake_scalar_result(operation=Operation.TOTAL, value=1333.26, units="mm")
        return _answer_for(result, monkeypatch)

    def test_trailing_zero(self, monkeypatch: pytest.MonkeyPatch) -> None:
        answer = self._real_answer(monkeypatch)
        bad = replace(answer, prose=answer.prose.replace("1333.26", "1333.260"))
        assert not check_number_provenance(bad).ok

    def test_thousands_separator(self, monkeypatch: pytest.MonkeyPatch) -> None:
        answer = self._real_answer(monkeypatch)
        bad = replace(answer, prose=answer.prose.replace("1333.26", "1,333.26"))
        assert not check_number_provenance(bad).ok

    def test_scientific_notation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        answer = self._real_answer(monkeypatch)
        bad = replace(answer, prose=answer.prose + " (1.33326e3 mm)")
        assert not check_number_provenance(bad).ok

    def test_hex(self, monkeypatch: pytest.MonkeyPatch) -> None:
        answer = self._real_answer(monkeypatch)
        bad = replace(answer, prose=answer.prose + " (0x53A code)")
        assert not check_number_provenance(bad).ok

    def test_unicode_fullwidth_digits(self, monkeypatch: pytest.MonkeyPatch) -> None:
        answer = self._real_answer(monkeypatch)
        bad = replace(answer, prose=answer.prose + " ９９９ extra")  # noqa: RUF001
        assert not check_number_provenance(bad).ok

    def test_negative_number(self, monkeypatch: pytest.MonkeyPatch) -> None:
        answer = self._real_answer(monkeypatch)
        bad = replace(answer, prose=answer.prose + " a change of -42.0 mm")
        assert not check_number_provenance(bad).ok

    def test_legitimate_negative_number_is_accepted(self) -> None:
        facts: dict = {"delta": -4.5}
        answer = Answer(ok=True, prose="The change was -4.5 units.", facts=facts)
        assert check_number_provenance(answer).ok


class TestUnicodeTrickBypassesFoundByAdversarialReview:
    """Three real bypasses the P3-06 adversarial review reproduced against an
    earlier version of this module - each one let a fabricated number reach
    ``answer.prose`` with ``check_number_provenance(answer).ok`` still
    ``True``. See the ADR's "Found by adversarial review" section."""

    def test_superscript_digit_is_rejected(self) -> None:
        """U+00B2 ('²') carries a numeric value but is not matched by
        ``\\d`` (category ``No``, not ``Nd``), so a fabricated number written
        in superscript digits passed every rule with zero provenance
        checking."""
        answer = Answer(ok=True, prose="Total rainfall was 10 mm, not ²³.", facts={"value": 10.0})
        assert not check_number_provenance(answer).ok

    def test_zero_width_space_joining_two_real_facts_is_rejected(self) -> None:
        """Two honest, individually-traceable facts (1 and 2) joined by a
        zero-width space read, to a person, as the fabricated number "12" -
        neither half alone is false, but the join is."""
        answer = Answer(
            ok=True,
            prose="The count was 1​2, from facts 1 and 2.",
            facts={"a": 1, "b": 2},
        )
        assert not check_number_provenance(answer).ok

    def test_bidi_override_is_rejected(self) -> None:
        """A bidi override/control character can visually reorder digits from
        separate real facts into an unlisted number, the same class of attack
        as the zero-width-space join above."""
        answer = Answer(
            ok=True,
            prose=f"The count was 1{chr(0x202E)}2{chr(0x202C)}, from facts 1 and 2.",
            facts={"a": 1, "b": 2},
        )
        assert not check_number_provenance(answer).ok

    def test_ordinary_honest_prose_with_no_such_characters_still_passes(self) -> None:
        """The fix must not be a blanket rejection of anything non-ASCII -
        only invisible/bidi-control characters and non-ASCII numeric-valued
        characters are suspicious."""
        answer = Answer(ok=True, prose="Rainfall in Śrīnagar was 10° mm.", facts={"value": 10.0})
        assert check_number_provenance(answer).ok


# --- dates: structural, but still checked for real ---------------------------------------


class TestDatesAreCheckedNotJustExempted:
    def test_real_period_dates_pass(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_scalar_result(operation=Operation.TOTAL, value=5.0, units="mm")
        answer = _answer_for(result, monkeypatch)
        assert check_number_provenance(answer).ok

    def test_fabricated_date_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_scalar_result(operation=Operation.TOTAL, value=5.0, units="mm")
        answer = _answer_for(result, monkeypatch)
        bad = replace(answer, prose=answer.prose.replace("2023-01-10", "2099-01-01"))
        assert not check_number_provenance(bad).ok

    def test_real_baseline_year_range_passes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_anomaly_result()
        answer = _answer_for(result, monkeypatch)
        assert check_number_provenance(answer).ok

    def test_fabricated_baseline_year_range_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result = _fake_anomaly_result()
        answer = _answer_for(result, monkeypatch)
        bad = replace(answer, prose=answer.prose.replace("2013-2022", "1990-2020"))
        assert not check_number_provenance(bad).ok

    def test_bare_year_outside_any_date_token_is_still_checked(self) -> None:
        answer = Answer(ok=True, prose="Rainfall was unusually high in 1950.", facts={"value": 1.0})
        assert not check_number_provenance(answer).ok


# --- VerifyIssue messages: exempt because they are vouched for elsewhere, not trusted blindly


class TestVerifyIssueTextIsExemptOnlyWhenAlreadyVouchedFor:
    def test_coverage_gap_caveat_numbers_pass_when_in_caveats(self) -> None:
        answer = Answer(
            ok=True,
            prose="Total rainfall was 10 mm. Confidence: medium (3 of 10 days of the "
            "period have no data (e.g. 2023-01-02)).",
            facts={"value": 10.0},
            caveats=("3 of 10 days of the period have no data (e.g. 2023-01-02)",),
        )
        assert check_number_provenance(answer).ok

    def test_same_numbers_without_being_in_caveats_are_rejected(self) -> None:
        """The exemption is for *vouched-for* text, not for any number that
        happens to resemble a coverage statistic - it must actually appear
        in ``answer.caveats``/``limitation_texts``, not just look plausible."""
        answer = Answer(
            ok=True,
            prose="Total rainfall was 10 mm. 3 of 10 days of the period have no data.",
            facts={"value": 10.0},
        )
        assert not check_number_provenance(answer).ok

    def test_limitation_text_numbers_are_exempt_too(self) -> None:
        answer = Answer(
            ok=True,
            prose="Total rainfall was 10 mm. The grid cell is about 10 km across.",
            facts={"value": 10.0},
            limitation_texts=("The grid cell is about 10 km across.",),
        )
        assert check_number_provenance(answer).ok


# --- the single-cell confidence-note fix made while building this guard -----------------


class TestConfidenceNoteNumbersAreTraceable:
    """Found while first exercising the guard against real code, not just
    against hand-built prose: ``_confidence_note`` interpolated
    ``coverage.n_cells`` directly, without going through ``_record`` - exactly
    the defect this guard exists to catch. Fixed in ``compose.py`` as part of
    this task; this test pins the fix."""

    def test_single_cell_confidence_note_traces(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = _fake_scalar_result(
            operation=Operation.MEAN, value=20.0, units="degC", coverage=_fake_coverage(n_cells=1)
        )
        answer = _answer_for(result, monkeypatch)
        assert answer.ok
        assert answer.confidence != "high"
        assert "1" in answer.prose
        assert check_number_provenance(answer).ok


# --- ok=False answers carry no prose, nothing to check -----------------------------------


def test_no_number_answer_is_trivially_ok() -> None:
    answer = Answer(ok=False, reason_code="coverage_insufficient", message="only 3% covered")
    result = check_number_provenance(answer)
    assert result.ok
    assert result.untraceable == ()


def test_guard_result_is_frozen_and_reports_every_untraceable_token() -> None:
    answer = Answer(ok=True, prose="It was 7 and also 8.", facts={"value": 7.0})
    result = check_number_provenance(answer)
    assert isinstance(result, GuardResult)
    assert not result.ok
    assert "8" in result.untraceable
    assert "7" not in result.untraceable


class TestANumberInAPlaceName:
    """North and South 24 Parganas: found by the explorer (ADR 0043), which
    asked every district at once. Every answer about them was withheld because
    the guard read the "24" in the name as an untraceable number."""

    def _parganas(self, monkeypatch: pytest.MonkeyPatch) -> Answer:
        region = _fake_region(
            label="24 Paraganas North, West Bengal",
            state="West Bengal",
            district_ids=("west-bengal/24-paraganas-north",),
        )
        result = _fake_scalar_result(
            operation=Operation.TOTAL, value=100.0, units="mm", region=region
        )
        return _answer_for(result, monkeypatch)

    def test_a_district_whose_name_holds_a_number_can_be_answered(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        answer = self._parganas(monkeypatch)
        assert answer.ok, answer.message
        assert "24 Paraganas North" in answer.prose

    def test_the_same_number_elsewhere_in_the_sentence_is_still_caught(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        answer = self._parganas(monkeypatch)
        bad = replace(answer, prose=answer.prose + " It rained on 24 days.")
        result = check_number_provenance(bad)
        assert not result.ok
        assert result.untraceable == ("24",)

    def test_only_the_exact_name_is_exempt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        answer = self._parganas(monkeypatch)
        bad = replace(
            answer, prose=answer.prose.replace("24 Paraganas North", "25 Paraganas North")
        )
        assert not check_number_provenance(bad).ok
