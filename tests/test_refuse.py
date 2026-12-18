"""Tests for the refusal engine (task P3-04)."""

from __future__ import annotations

import datetime as dt

import pytest
import yaml

from earth_agent.agent.refuse import (
    CODE_FUTURE_DATE,
    CODE_LATENCY_UNAVAILABLE,
    Decision,
    Outcome,
    decide,
)
from earth_agent.golden import DEFAULT_GOLD_PATH

TODAY = dt.date(2026, 12, 17)


def _load_items(kind: str) -> list[dict]:
    raw = yaml.safe_load(DEFAULT_GOLD_PATH.read_text(encoding="utf-8"))
    return raw[kind]


REFUSALS = _load_items("refusals")
ANSWERABLE = _load_items("answerable")

#: Jaipur and Jodhpur (G06, G07) are listed answerable in gold_v0.yaml, but
#: both now carry DistrictStatus.BOUNDARY_CUT in the committed
#: district_changes.yaml (the 2024-12-29 Rajasthan reorganisation absorbed
#: territory into them) - confirmed directly against
#: earth_agent.engine.regions.resolve_region, independent of this module, and
#: already anticipated by tests/test_golden.py's own
#: "a boundary-changed district is refused" check. This is drift between a
#: gold item's assumptions and the boundary data that has since moved, not a
#: bug this refusal engine introduces; asserting the honest current outcome
#: (refuse) is the golden-suite's own philosophy (golden.py's module
#: docstring: record what the engine computes today, not what used to be
#: true). See ADR 0024's "Found by testing" section.
_KNOWN_STALE_ANSWERABLE = {"G06", "G07"}


class TestGoldRefusals:
    @pytest.mark.parametrize("item", REFUSALS, ids=[i["id"] for i in REFUSALS])
    def test_matches_reason_code_message_and_alternative(self, item: dict) -> None:
        decision = decide(item["question"], today=TODAY)
        assert decision.outcome is Outcome.REFUSE, (item["id"], decision)
        assert decision.reason_code == item["reason_code"], item["id"]
        lowered = decision.message.lower()
        for word in item["must_mention"]:
            assert str(word).lower() in lowered, (item["id"], word, decision.message)
        if item.get("must_offer_alternative"):
            assert decision.suggested_alternative, item["id"]
            assert len(decision.suggested_alternative) > 10, item["id"]


class TestGoldAnswerable:
    @pytest.mark.parametrize("item", ANSWERABLE, ids=[i["id"] for i in ANSWERABLE])
    def test_is_allowed_unless_known_stale(self, item: dict) -> None:
        decision = decide(item["question"], today=TODAY)
        if item["id"] in _KNOWN_STALE_ANSWERABLE:
            assert decision.outcome is Outcome.REFUSE, item["id"]
            assert decision.reason_code == "boundary_changed", item["id"]
            return
        assert decision.outcome is Outcome.ALLOW, (
            item["id"],
            decision.reason_code,
            decision.message,
        )
        assert decision.spec is not None


class TestClockDependentChecks:
    def test_a_period_starting_after_today_is_refused_as_future_not_latency(self) -> None:
        decision = decide("How much rain fell in Pune next week?", today=TODAY)
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == CODE_FUTURE_DATE
        assert "forecast" in decision.message.lower()

    def test_a_period_past_today_but_inside_latency_is_refused_as_latency_not_future(self) -> None:
        # MERRA-2's record has no fixed end (open-ended product), so a date one
        # day before "today" sits inside its processing latency, not literally
        # unhappened - the two refusals must read differently.
        decision = decide("What was the average temperature in Delhi yesterday?", today=TODAY)
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == CODE_LATENCY_UNAVAILABLE
        assert decision.reason_code != CODE_FUTURE_DATE
        # The message explicitly disclaims the future-date framing rather than
        # merely omitting it, so "forecast" legitimately appears in a negation.
        assert "not a forecast" in decision.message.lower()

    def test_a_period_safely_within_the_published_record_is_allowed(self) -> None:
        decision = decide("How much rain fell in Pune in June 2023?", today=TODAY)
        assert decision.outcome is Outcome.ALLOW

    def test_a_period_exactly_at_todays_boundary_is_not_future(self) -> None:
        decision = decide(f"How much rain fell in Pune on {TODAY.isoformat()}?", today=TODAY)
        assert decision.reason_code != CODE_FUTURE_DATE


class TestClarificationNotRefusal:
    def test_an_ambiguous_district_clarifies_rather_than_refuses_or_guesses(self) -> None:
        decision = decide(
            "What was the rainfall in Aurangabad during the 2023 monsoon?", today=TODAY
        )
        assert decision.outcome is Outcome.CLARIFY
        assert decision.outcome is not Outcome.REFUSE
        assert decision.clarification is not None
        labels = {c.label for c in decision.clarification.options}
        assert any("Bihar" in label for label in labels)
        assert any("Maharashtra" in label for label in labels)

    def test_the_clarification_object_is_the_resolvers_own_not_a_paraphrase(self) -> None:
        from earth_agent.engine.regions import resolve_region
        from earth_agent.engine.spec import Region, RegionType

        resolution = resolve_region(Region(name="Aurangabad", type=RegionType.DISTRICT))
        decision = decide("Rainfall in Aurangabad in 2023", today=TODAY)
        assert decision.clarification == resolution.clarification


class TestTerrainCaveatIsAFlagNotARefusal:
    def test_a_resolved_regions_caveats_are_carried_on_an_allow_decision(self) -> None:
        # No currently-AVAILABLE district in the committed boundary file
        # carries a terrain caveat today (Leh Ladakh and Kargil, the two real
        # examples, are both BOUNDARY_CUT and so refused for that reason
        # instead - see district_changes.yaml's own caveats section: "Refused
        # separately as boundary_cut, but the caveat stands on its own"). The
        # plumbing is still real production code, so it is exercised directly
        # against the resolver rather than skipped.
        import earth_agent.agent.refuse as refuse_module
        from earth_agent.engine.regions import ResolvedRegion
        from earth_agent.engine.spec import RegionType

        fake_region = ResolvedRegion(
            type=RegionType.DISTRICT,
            label="Shimla, Himachal Pradesh",
            state="Himachal Pradesh",
            district_ids=("himachal-pradesh/shimla",),
            caveats=("terrain.mountainous_unvalidated",),
        )

        class _FakeResolution:
            status = refuse_module.Status.RESOLVED
            region = fake_region
            code = ""
            message = ""
            clarification = None
            candidates = ()

        original = refuse_module.resolve_region
        refuse_module.resolve_region = lambda region: _FakeResolution()
        try:
            decision = decide("Minimum temperature in Shimla in January 2023", today=TODAY)
        finally:
            refuse_module.resolve_region = original

        assert decision.outcome is Outcome.ALLOW
        assert decision.caveat_codes == ("terrain.mountainous_unvalidated",)

    def test_shimla_today_allows_with_whatever_caveats_the_real_boundary_data_carries(self) -> None:
        # Documents today's actual state (empty caveats) rather than assuming it.
        decision = decide("Minimum temperature in Shimla in January 2023", today=TODAY)
        assert decision.outcome is Outcome.ALLOW
        assert decision.caveat_codes == ()


class TestOutOfScopeAndRunPolicy:
    def test_air_quality_is_refused_before_any_region_or_date_work(self) -> None:
        decision = decide("What was the air quality in Delhi in November 2025?", today=TODAY)
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == "variable_out_of_scope"

    def test_a_misspelt_variable_gets_a_did_you_mean_not_an_out_of_scope(self) -> None:
        decision = decide("what was average railfall in assam", today=TODAY)
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == "variable_not_found"
        assert "did you mean 'rainfall'" in decision.suggested_alternative

    def test_no_variable_at_all_says_which_two_it_can_answer(self) -> None:
        decision = decide("What is the weather in Pune in 2023?", today=TODAY)
        assert decision.reason_code == "variable_not_found"
        assert "rainfall or temperature" in decision.suggested_alternative

    def test_final_run_request_is_refused_with_a_dynamic_record_end_date(self) -> None:
        from earth_agent.registry import RunType, get_registry

        registry = get_registry()
        final_end = next(
            p.record.end
            for p in registry.alternatives_for("precipitation")
            if p.run is RunType.FINAL
        )
        decision = decide(
            "Give me the gauge-calibrated Final-run rainfall for Chennai in October 2026.",
            today=TODAY,
        )
        assert decision.outcome is Outcome.REFUSE
        assert final_end.isoformat() in decision.message


class TestSubGridScale:
    def test_a_coordinate_pair_is_refused_sub_grid_scale_with_resolution_and_district(self) -> None:
        decision = decide(
            "What was the average temperature at 19.0760 N, 72.8777 E yesterday?", today=TODAY
        )
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == "sub_grid_scale"
        assert "resolution" in decision.message.lower()
        assert "district" in decision.message.lower()

    def test_a_farm_or_field_is_refused_sub_grid_scale_the_same_way_as_a_coordinate(self) -> None:
        decision = decide(
            "What was the rainfall on my two-acre farm near Warangal last monsoon?", today=TODAY
        )
        assert decision.reason_code == "sub_grid_scale"


class TestDecisionShape:
    def test_allow_never_carries_a_reason_code_or_alternative(self) -> None:
        decision = decide("How much rain fell in Pune in June 2023?", today=TODAY)
        assert decision.outcome is Outcome.ALLOW
        assert decision.spec is not None
        assert decision.clarification is None

    def test_refuse_always_carries_a_reason_code(self) -> None:
        decision = decide("What was the air quality in Delhi in November 2025?", today=TODAY)
        assert decision.reason_code
        assert decision.spec is None

    def test_a_decision_is_frozen(self) -> None:
        decision = decide("How much rain fell in Pune in June 2023?", today=TODAY)
        with pytest.raises(AttributeError):
            decision.reason_code = "nope"  # type: ignore[misc]


def test_decide_defaults_today_to_the_real_calendar(monkeypatch: pytest.MonkeyPatch) -> None:
    import earth_agent.agent.refuse as refuse_module

    class _FixedDate(dt.date):
        @classmethod
        def today(cls) -> dt.date:
            return TODAY

    monkeypatch.setattr(refuse_module.dt, "date", _FixedDate)
    decision = decide("How much rain fell in Pune in June 2023?")
    assert isinstance(decision, Decision)


class TestFoundByAdversarialReview:
    """Regression tests for the five defects the 3-lens review of P3-04 confirmed
    (see ADR 0024's "Found by adversarial review" section)."""

    def test_before_record_start_alternative_names_the_real_product_and_date_not_precipitation_1998(
        self,
    ) -> None:
        # M2SDNXSLV (temperature) begins 1980-01-01, not 1998 - the old code
        # hardcoded "precipitation data begins 1998" unconditionally.
        decision = decide("What was the average temperature in Delhi in January 1970?", today=TODAY)
        assert decision.reason_code == "before_record_start"
        assert "1980-01-01" in decision.suggested_alternative
        assert "M2SDNXSLV" in decision.suggested_alternative
        assert "precipitation" not in decision.suggested_alternative.lower()
        assert "1998" not in decision.suggested_alternative

    def test_run_policy_refusal_for_a_non_precipitation_variable_does_not_mention_imerg_runs(
        self,
    ) -> None:
        # Temperature has no Final/Late distinction at all; the old code
        # always explained IMERG's Final/Late split regardless of variable.
        decision = decide(
            "Give me the gauge-calibrated Final-run temperature for Delhi in October 2023.",
            today=TODAY,
        )
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == "run_unavailable_for_period"
        assert "late run" not in decision.suggested_alternative.lower()
        assert "2025-09-30" not in decision.message
        assert "no final/late distinction" in decision.message.lower()

    def test_run_policy_refusal_for_precipitation_still_names_the_real_final_run_end_date(
        self,
    ) -> None:
        from earth_agent.registry import RunType, get_registry

        registry = get_registry()
        final_end = next(
            p.record.end
            for p in registry.alternatives_for("precipitation")
            if p.run is RunType.FINAL
        )
        decision = decide(
            "Give me the gauge-calibrated Final-run rainfall for Chennai in October 2026.",
            today=TODAY,
        )
        assert final_end.isoformat() in decision.message
        assert "late" in decision.suggested_alternative.lower()

    def test_a_boundary_cut_district_message_does_not_falsely_claim_no_boundary_is_published(
        self,
    ) -> None:
        # Jaipur (BOUNDARY_CUT): a polygon IS stored, just stale/too small -
        # the old code appended "boundary has not been published" to every
        # UNANSWERABLE district message regardless of which status it was.
        decision = decide("Rainfall in Jaipur district for the whole of 2021.", today=TODAY)
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == "boundary_changed"
        assert "has not been published" not in decision.message

    def test_a_missing_district_message_does_say_its_boundary_is_not_published(self) -> None:
        # Nubra (MISSING): genuinely no polygon exists - the one case the
        # sentence is true for.
        decision = decide(
            "What was the rainfall in Nubra district during the 2024 monsoon?", today=TODAY
        )
        assert decision.reason_code == "boundary_changed"
        assert "has not been published" in decision.message

    def test_a_dead_end_state_alternative_is_not_suggested_when_the_state_is_itself_incomplete(
        self,
    ) -> None:
        # Rajasthan itself is state_incomplete (9 abolished, 12 redrawn
        # districts of its own) - the old code suggested "ask about Rajasthan
        # as a whole" unconditionally, a dead end that would itself refuse.
        decision = decide("Rainfall in Jaipur district for the whole of 2021.", today=TODAY)
        assert "rajasthan as a whole" not in decision.suggested_alternative.lower()
        assert "rajasthan" in decision.suggested_alternative.lower()

    def test_a_precipitation_question_for_today_is_refused_not_silently_allowed(self) -> None:
        # GPM_3IMERGDL's nominal_hours (14) is under 24; the old formula
        # (now - nominal_hours) collapsed onto the SAME calendar day and
        # silently allowed a rainfall question about today itself.
        decision = decide(f"How much rain fell in Shimla on {TODAY.isoformat()}?", today=TODAY)
        assert decision.outcome is Outcome.REFUSE
        assert decision.reason_code == CODE_LATENCY_UNAVAILABLE

    def test_a_precipitation_question_three_days_back_is_allowed(self) -> None:
        three_days_back = (TODAY - dt.timedelta(days=3)).isoformat()
        decision = decide(f"How much rain fell in Shimla on {three_days_back}?", today=TODAY)
        assert decision.outcome is Outcome.ALLOW

    def test_before_record_start_and_after_record_end_alternatives_follow_the_real_message_format(
        self,
    ) -> None:
        import earth_agent.agent.refuse as refuse_module

        before = refuse_module._record_boundary_alternative(
            "GPM_3IMERGDL begins on 1998-01-01; nothing before it exists", before=True
        )
        assert (
            before == "ask about a period on or after 1998-01-01, when GPM_3IMERGDL's record begins"
        )
        after = refuse_module._record_boundary_alternative(
            "GPM_3IMERGDL (late run) ends on 2026-12-01; the period runs to 2026-12-05",
            before=False,
        )
        assert "2026-12-01" in after
        assert "GPM_3IMERGDL" in after
        unmatched = refuse_module._record_boundary_alternative("no date here at all", before=True)
        assert unmatched == "ask about a period within the product's published record"
