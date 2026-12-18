"""Tests for the answer composer (task P3-05)."""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import replace

import pytest
import yaml

from earth_agent.agent.compose import compose
from earth_agent.agent.refuse import Decision, Outcome, decide
from earth_agent.engine.analysis import AnalysisResult, Coverage
from earth_agent.engine.anomaly import AnomalyResult, BaselineWindow
from earth_agent.engine.regions import ResolvedRegion
from earth_agent.engine.spec import BaselineKind, BaselineSpec, Operation, Period, RegionType
from earth_agent.engine.units import display_round
from earth_agent.golden import DEFAULT_GOLD_PATH, load_committed

TODAY = dt.date(2026, 12, 17)

GOLD_RAW = yaml.safe_load(DEFAULT_GOLD_PATH.read_text(encoding="utf-8"))
ANSWERABLE = GOLD_RAW["answerable"]
GOLDEN = load_committed()["entries"]

#: Same drift tests/test_refuse.py already documents: the Rajasthan
#: reorganisation makes these two gold items refuse today, so ``decide()``
#: never reaches ALLOW for them and there is nothing for this module to compose.
_KNOWN_STALE_ANSWERABLE = {"G06", "G07"}


def _decide_gold(item: dict) -> Decision:
    return decide(item["question"], today=TODAY)


class TestGoldAnswerable:
    """Every gold answerable item composes to exactly what ``golden_v0.json`` committed.

    This is the acceptance test the module docstring promises: a composed
    number is cross-checked against the one independent record of "what the
    engine says today" this repo already keeps (P2-10), not re-derived here a
    second time.
    """

    @pytest.mark.store
    @pytest.mark.parametrize("item", ANSWERABLE, ids=[i["id"] for i in ANSWERABLE])
    def test_matches_committed_golden_entry(self, item: dict) -> None:
        item_id = item["id"]
        if item_id in _KNOWN_STALE_ANSWERABLE:
            pytest.skip(
                "boundary data has moved since gold_v0.yaml was written; see test_refuse.py"
            )
        decision = _decide_gold(item)
        assert decision.outcome is Outcome.ALLOW, (item_id, decision.reason_code, decision.message)

        answer = compose(decision)
        golden = GOLDEN[item_id]

        if golden["status"] == "refused":
            assert not answer.ok, item_id
            assert answer.reason_code in golden["codes"], (item_id, answer.reason_code, golden)
            return

        assert golden["status"] == "computed", (item_id, golden)
        assert answer.ok, (item_id, answer.reason_code, answer.message)
        assert answer.confidence == golden["confidence"], item_id

        operation = golden["operation"]
        if operation == "anomaly":
            assert answer.facts["anomaly.value"] == golden["anomaly"]["value"], item_id
            assert answer.facts["anomaly.normal"] == golden["anomaly"]["normal"], item_id
            assert answer.facts["anomaly.percentile"] == golden["anomaly"]["percentile"], item_id
            if golden["anomaly"]["percent"] is not None:
                assert answer.facts["anomaly.percent"] == golden["anomaly"]["percent"], item_id
            else:
                assert "anomaly.percent" not in answer.facts, item_id
        elif operation == "timeseries":
            assert "value" not in answer.facts, item_id
            assert answer.facts["coverage.n_days_with_data"] == golden["coverage_n_days_with_data"]
        else:
            assert answer.facts["value"] == golden["reported_value"], item_id

        assert answer.chart_data, item_id
        # golden_v0.json rounds series values to 6 decimals (golden.py's own
        # _json_safe); chart_data carries full precision, so round the same way.
        series_pairs = [
            (p.date.isoformat(), round(p.value, 6) if p.value is not None else None)
            for p in answer.chart_data
        ]
        golden_pairs = [(d, v) for d, v in golden["series"]]
        assert series_pairs == golden_pairs, item_id

        if "provenance_error" in golden:
            assert answer.provenance is None, item_id
            assert answer.provenance_note, item_id
        else:
            assert answer.provenance is not None, item_id
            assert answer.provenance.citable == golden["citable"], item_id


class TestRejectIsNotComposed:
    """A verifier REJECT must never reach prose - see the module docstring's
    distinction between a P3-04 refusal and this module's own "no number"."""

    @pytest.mark.store
    def test_verify_not_ok_yields_no_number_answer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        decision = _decide_gold(ANSWERABLE[0])
        assert decision.outcome is Outcome.ALLOW

        from earth_agent.engine.verify import (
            ConfidenceLevel,
            IssueSeverity,
            VerifyIssue,
            VerifyReport,
        )

        fake_report = VerifyReport(
            ok=False,
            confidence=ConfidenceLevel.LOW,
            issues=(VerifyIssue("coverage_insufficient", IssueSeverity.REJECT, "only 3% covered"),),
            limitation_codes=(),
        )
        monkeypatch.setattr("earth_agent.agent.compose.verify", lambda result: fake_report)

        answer = compose(decision)
        assert not answer.ok
        assert answer.reason_code == "coverage_insufficient"
        assert "3%" in answer.message
        assert answer.prose == ""
        assert not answer.facts

    @pytest.mark.store
    def test_engine_error_yields_no_number_answer_not_a_crash(self) -> None:
        """G14 (kharif 2021 vs the 20-year baseline) is this exact case against
        the real store: ``decide()`` allows it, but the backfill has not
        reached every baseline year yet."""
        item = next(i for i in ANSWERABLE if i["id"] == "G14")
        decision = _decide_gold(item)
        assert decision.outcome is Outcome.ALLOW

        answer = compose(decision)
        assert not answer.ok
        assert answer.reason_code == "baseline_incomplete"
        assert answer.prose == ""


class TestComposeRejectsNonAllow:
    def test_refuse_decision_raises(self) -> None:
        decision = Decision(Outcome.REFUSE, reason_code="variable_out_of_scope", message="x")
        with pytest.raises(ValueError, match="ALLOW"):
            compose(decision)

    def test_clarify_decision_raises(self) -> None:
        decision = Decision(Outcome.CLARIFY, reason_code="ambiguous_region")
        with pytest.raises(ValueError, match="ALLOW"):
            compose(decision)


# --- constructed fixtures for cases the real store cannot cheaply exercise -------------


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


def _fake_coverage(n_days: int = 10) -> Coverage:
    return Coverage(
        n_days=n_days,
        n_days_with_data=n_days,
        missing_dates=(),
        partial_dates=(),
        min_weight_fraction=1.0,
        n_cells=4,
        n_districts=1,
        mean_weight_fraction=1.0,
    )


def _fake_scalar_result(**overrides) -> AnalysisResult:
    from earth_agent.agent.schema import Query as _Query

    spec = _Query(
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


def _fake_temperature_anomaly_result() -> AnalysisResult:
    """A temperature anomaly: ``percent`` is always withheld (not a summed
    variable), which is the one path the real gold set never exercises
    (G03/G14 are both precipitation)."""
    baseline = BaselineSpec(first_year=2013, last_year=2022, kind=BaselineKind.TRAILING)
    windows = tuple(
        BaselineWindow(
            year=year,
            period=Period(start=dt.date(year, 1, 1), end=dt.date(year, 1, 10)),
            value=20.0 + (year - 2013) * 0.1,
            coverage=_fake_coverage(),
            version_tokens=("MERRA2_400",),
            series=((dt.date(year, 1, 1), 20.0),),
        )
        for year in baseline.years
    )
    sample = [w.value for w in windows]
    normal = math.fsum(sample) / len(sample)
    value = 24.5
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


class TestAnomalyPercentWithheld:
    def test_temperature_anomaly_states_no_percent_and_names_why(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_result = _fake_temperature_anomaly_result()
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)
        decision = Decision(Outcome.ALLOW, spec=fake_result.spec)
        answer = compose(decision)
        assert answer.ok
        assert "anomaly.percent" not in answer.facts
        assert "percentage" in answer.prose.lower()
        assert "scale" in answer.prose.lower()
        assert "a trailing baseline" in answer.prose


class TestCaveatSurfacing:
    """Leh Ladakh and Kargil, the real carriers of ``boundary.leh_unadministered_extent``,
    are themselves refused as ``boundary_cut`` today (no currently-answerable
    district carries this caveat - see ADR 0024/0025), so this is exercised
    against a real, answerable spec with the caveat code attached by hand,
    exactly the way ``decide()`` would attach a real one via
    ``ResolvedRegion.caveats``."""

    @pytest.mark.store
    def test_known_caveat_code_gets_specific_text(self) -> None:
        item = next(i for i in ANSWERABLE if i["id"] == "G01")
        allowed = _decide_gold(item)
        assert allowed.outcome is Outcome.ALLOW
        decision_with_caveat = replace(
            allowed, caveat_codes=("boundary.leh_unadministered_extent",)
        )
        answer = compose(decision_with_caveat)
        assert answer.ok
        assert any("unadministered" in c or "high-altitude" in c for c in answer.caveats), (
            answer.caveats
        )

    @pytest.mark.store
    def test_unknown_caveat_code_still_surfaces_by_code(self) -> None:
        item = next(i for i in ANSWERABLE if i["id"] == "G01")
        allowed = _decide_gold(item)
        decision_with_caveat = replace(allowed, caveat_codes=("made.up.code",))
        answer = compose(decision_with_caveat)
        assert any("made.up.code" in c for c in answer.caveats)


class TestProvenanceErrorIsNotWithheld:
    @pytest.mark.store
    def test_stale_store_still_composes_the_number(self, monkeypatch: pytest.MonkeyPatch) -> None:
        item = next(i for i in ANSWERABLE if i["id"] == "G01")
        decision = _decide_gold(item)

        from earth_agent.engine.provenance import ProvenanceError

        def _raise(result):
            raise ProvenanceError("the derived store disagrees with the registry")

        monkeypatch.setattr("earth_agent.agent.compose.build_provenance", _raise)
        answer = compose(decision)
        assert answer.ok
        assert answer.provenance is None
        assert answer.provenance_note is not None
        assert "citation" in answer.provenance_note.lower()
        assert answer.facts["value"] == 1333.26


class TestNumberProvenance:
    """A lightweight precursor to P3-06's own, dedicated number guard: every
    number literal in a sample of composed prose must trace back to
    ``Answer.facts``."""

    _NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
    #: An ISO date echoes the question's own period (already validated
    #: upstream, in the spec, not computed), so it is stripped before
    #: scanning for numbers: this test's scope is "does a computed figure
    #: trace to a fact", not "does the query's own period appear verbatim".
    _ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
    #: A baseline label ("2014-2023") is the spec's own baseline window, not a
    #: computed figure either - same reasoning as the ISO-date exclusion above.
    _YEAR_RANGE_RE = re.compile(r"\d{4}-\d{4}")

    @pytest.mark.store
    @pytest.mark.parametrize("item_id", ["G01", "G03", "G13", "G09"])
    def test_every_number_in_prose_is_in_facts(self, item_id: str) -> None:
        item = next(i for i in ANSWERABLE if i["id"] == item_id)
        decision = _decide_gold(item)
        answer = compose(decision)
        assert answer.ok, item_id

        formatted_facts = set()
        for value in answer.facts.values():
            if isinstance(value, float):
                formatted_facts.add(f"{value:g}")
            else:
                formatted_facts.add(str(value))

        prose_without_dates = self._YEAR_RANGE_RE.sub("", self._ISO_DATE_RE.sub("", answer.prose))
        for token in self._NUMBER_RE.findall(prose_without_dates):
            as_float = float(token)
            assert (
                any(
                    math.isclose(as_float, float(f), abs_tol=1e-6) if _is_number(f) else False
                    for f in formatted_facts
                )
                or token in formatted_facts
            ), (item_id, token, formatted_facts, answer.prose)


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


# --- regression tests for the 3-lens adversarial review's confirmed defects ------------


class TestAnomalyArithmeticIsMutuallyConsistent:
    """Found by adversarial review: value, normal and absolute were each
    independently display-rounded from their own raw source, so a displayed
    "X above/below" could contradict the two displayed figures either side of
    it. The exact case the review reproduced: value=10.004, normal=9.996
    (raw absolute=0.008) used to render as "10 degC, 0.01 degC above ...
    normal of 10 degC" - 10 - 10 = 0, not 0.01."""

    def test_rounded_value_and_normal_equal_states_about_equal_not_a_nonzero_gap(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_result = _fake_temperature_anomaly_result()
        fake_anomaly = replace(fake_result.anomaly, value=10.004, normal=9.996, absolute=0.008)
        fake_result = replace(fake_result, value=10.004, anomaly=fake_anomaly)
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)

        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.ok
        assert answer.facts["anomaly.value"] == 10.0
        assert answer.facts["anomaly.normal"] == 10.0
        assert answer.facts["anomaly.absolute_abs"] == 0.0
        assert "about equal" in answer.prose
        assert "degC above the" not in answer.prose
        assert "degC below the" not in answer.prose
        # The old, buggy independent rounding of anomaly.absolute (0.008 -> 0.01
        # degC) must not appear anywhere in the composed text.
        assert "0.01" not in answer.prose

    def test_a_genuine_nonzero_gap_still_states_direction_from_the_rounded_figures(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_result = _fake_temperature_anomaly_result()
        fake_anomaly = replace(fake_result.anomaly, value=22.0, normal=20.0, absolute=2.0)
        fake_result = replace(fake_result, value=22.0, anomaly=fake_anomaly)
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)

        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.ok
        assert answer.facts["anomaly.absolute_abs"] == 2.0
        assert "2 degC above" in answer.prose


class TestPercentIsADepartureNotAShare:
    """Found in P4-06, reading G03's real answer through the web app: the
    engine's ``percent`` is the departure from normal (100 * absolute /
    normal), but the prose said "That is 12% of normal" - a deep drought, for
    a monsoon that was 12% *wetter* than normal (874.7 mm vs 780.82 mm)."""

    def _compose(self, monkeypatch, value: float, normal: float):
        fake_result = _fake_temperature_anomaly_result()
        absolute = value - normal
        fake_anomaly = replace(
            fake_result.anomaly,
            value=value,
            normal=normal,
            absolute=absolute,
            units="mm",
            percent=100.0 * absolute / normal,
            percent_withheld="",
        )
        fake_result = replace(fake_result, value=value, units="mm", anomaly=fake_anomaly)
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)
        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.ok, answer.message  # the number guard accepted every figure
        return answer

    def test_a_wetter_season_is_stated_as_above_normal(self, monkeypatch) -> None:
        answer = self._compose(monkeypatch, 874.7, 780.82)
        assert "That is 12% above normal." in answer.prose
        assert "% of normal" not in answer.prose
        assert answer.facts["anomaly.percent"] == 12.0  # signed fact unchanged for grading
        assert answer.facts["anomaly.percent_abs"] == 12.0

    def test_a_drier_season_is_stated_as_below_normal_without_a_negative_share(
        self, monkeypatch
    ) -> None:
        answer = self._compose(monkeypatch, 600.0, 800.0)
        assert "That is 25% below normal." in answer.prose
        assert "-25" not in answer.prose
        assert answer.facts["anomaly.percent"] == -25.0

    def test_no_direction_is_claimed_when_the_difference_rounds_to_zero(self, monkeypatch) -> None:
        answer = self._compose(monkeypatch, 500.004, 500.0)
        assert "about equal" in answer.prose
        assert "above normal" not in answer.prose
        assert "below normal" not in answer.prose
        assert "no percentage departure is stated" in answer.prose


class TestSilentConfidenceDowngrade:
    """Found by adversarial review: a single-cell region with otherwise
    complete coverage downgraded confidence to MEDIUM with report.caveats
    empty, so the composed prose could only say "see the limitations listed",
    which listed nothing relevant."""

    def test_single_cell_confidence_downgrade_is_explained_in_prose(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        single_cell_coverage = Coverage(
            n_days=10,
            n_days_with_data=10,
            missing_dates=(),
            partial_dates=(),
            min_weight_fraction=1.0,
            n_cells=1,
            n_districts=1,
            mean_weight_fraction=1.0,
        )
        fake_result = _fake_scalar_result(coverage=single_cell_coverage)
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)

        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.ok
        assert answer.confidence == "medium"
        assert "single grid cell" in answer.prose


class TestAnomalyPercentWithheldIsAStructuralCaveat:
    """Found by adversarial review: percent_withheld only ever reached the
    prose string, never Answer.caveats, so a caller rendering caveats
    structurally (not re-parsing prose) missed it."""

    def test_percent_withheld_appears_in_caveats_not_only_prose(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_result = _fake_temperature_anomaly_result()
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)

        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.ok
        assert fake_result.anomaly.percent_withheld in answer.caveats


class TestStoreErrorIsNotACrash:
    """Found by adversarial review: a bare StoreError (district_weights()/
    read_metadata() raising directly, not wrapped as SourceError/EngineError)
    propagated out of compose() uncaught, crashing instead of producing an
    honest no-number Answer. Distinct reason code from EngineError's own
    "store_unavailable" (a coverage question), since this is the store
    itself failing to read at all (an operational problem)."""

    def test_bare_store_error_becomes_a_no_number_answer(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from earth_agent.data.store import StoreError

        def _raise(spec):
            raise StoreError("district weights cache missing for this product")

        monkeypatch.setattr("earth_agent.agent.compose.analyse", _raise)
        item = next(i for i in ANSWERABLE if i["id"] == "G01")
        decision = _decide_gold(item)

        answer = compose(decision)
        assert not answer.ok
        assert answer.reason_code == "store_broken"
        assert "district weights cache missing" in answer.message
        assert answer.prose == ""


class TestBaselineValuesForTheAnomalyChart:
    """P4-08: the anomaly chart plots each baseline year's aggregate. Those are
    the engine's own window values, display-rounded - never re-derived from the
    daily series by the client."""

    def test_each_baseline_window_value_is_passed_through_rounded(self, monkeypatch) -> None:
        fake_result = _fake_temperature_anomaly_result()
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)
        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.ok
        expected = {
            w.year: display_round(w.value, fake_result.anomaly.units)
            for w in fake_result.anomaly.windows
        }
        assert answer.baseline_values == expected
        assert set(answer.baseline_values) == set(answer.baseline_chart_data)

    def test_a_non_anomaly_answer_has_no_baseline_values(self, monkeypatch) -> None:
        fake_result = _fake_scalar_result()
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)
        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.baseline_values == {}


class TestChartMetaSaysWhatTheChartDataIs:
    """Found by rendering P4-08's charts: guessing units from the provenance card
    labelled an anomaly's millimetres "percent"."""

    def test_an_anomaly_chart_is_in_the_anomaly_units_not_the_headline_units(
        self, monkeypatch
    ) -> None:
        fake_result = _fake_temperature_anomaly_result()
        monkeypatch.setattr("earth_agent.agent.compose.analyse", lambda spec: fake_result)
        answer = compose(Decision(Outcome.ALLOW, spec=fake_result.spec))
        assert answer.chart_meta["units"] == fake_result.anomaly.units
        assert answer.chart_meta["variable"] == fake_result.spec.variable.value
        assert answer.chart_meta["variable_label"]  # human words, never a product code
        assert answer.chart_meta["period_label"] == fake_result.spec.period.label
