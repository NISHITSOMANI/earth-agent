"""The benchmark files are data, and wrong data is worse than no data.

Every `expected` block in the planner set is validated against the real
:class:`Query` model, so a mistake in a hand-written gold answer fails the build
instead of quietly becoming the standard the model is graded against.
"""

from __future__ import annotations

import yaml

from earth_agent.agent.schema import GRADED_FIELDS, Operation, Query
from earth_agent.paths import REPO_ROOT

PLANNER_SET = REPO_ROOT / "benchmark" / "planner_questions.yaml"
GOLD_SET = REPO_ROOT / "benchmark" / "gold_v0.yaml"

MIN_REFUSAL_FRACTION = 0.30  # published benchmarks must be at least 30% unanswerable


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class TestPlannerQuestions:
    def test_file_parses_and_is_not_trivial(self):
        items = load(PLANNER_SET)
        assert len(items) >= 20, "a set this small cannot separate a good model from a lucky one"

    def test_ids_are_unique(self):
        ids = [i["id"] for i in load(PLANNER_SET)]
        assert len(ids) == len(set(ids))

    def test_every_expected_answer_is_itself_a_valid_query(self):
        """If a hand-written expectation would be rejected by our own validator,
        the expectation is wrong, not the model."""
        for item in load(PLANNER_SET):
            Query.model_validate(item["expected"])

    def test_every_item_specifies_every_graded_field(self):
        for item in load(PLANNER_SET):
            missing = set(GRADED_FIELDS) - set(item["expected"])
            assert not missing, f"{item['id']} omits {missing}"

    def test_the_set_covers_every_operation(self):
        seen = {item["expected"]["operation"] for item in load(PLANNER_SET)}
        missing = {op.value for op in Operation} - seen
        assert not missing, f"no question exercises {missing}"

    def test_anomalies_are_represented(self):
        """The operation with the field an earlier harness forgot to grade."""
        anomalies = [i for i in load(PLANNER_SET) if i["expected"]["operation"] == "anomaly"]
        assert len(anomalies) >= 4


class TestGoldSet:
    def test_file_parses(self):
        gold = load(GOLD_SET)
        assert {"meta", "answerable", "refusals"} <= set(gold)

    def test_at_least_thirty_percent_must_be_refused(self):
        gold = load(GOLD_SET)
        total = len(gold["answerable"]) + len(gold["refusals"])
        assert len(gold["refusals"]) / total >= MIN_REFUSAL_FRACTION

    def test_ids_are_unique_across_both_sections(self):
        gold = load(GOLD_SET)
        ids = [i["id"] for i in gold["answerable"]] + [i["id"] for i in gold["refusals"]]
        assert len(ids) == len(set(ids))

    def test_every_answerable_spec_is_a_valid_query(self):
        for item in load(GOLD_SET)["answerable"]:
            spec = {"baseline": "none"} | item["spec"]
            Query.model_validate(spec)

    def test_every_refusal_states_a_reason_and_offers_a_way_forward(self):
        """A refusal that only says 'no' is a bad answer, not an honest one."""
        for item in load(GOLD_SET)["refusals"]:
            assert item.get("reason_code"), f"{item['id']} has no reason_code"
            assert item.get("must_mention"), f"{item['id']} names nothing it must explain"
            assert item.get("must_offer_alternative") is True, f"{item['id']} offers no alternative"
            assert item.get("why"), f"{item['id']} does not record why it is unanswerable"

    def test_refusal_reasons_are_varied(self):
        """A set that only tests one refusal rule proves only that one rule works."""
        codes = {i["reason_code"] for i in load(GOLD_SET)["refusals"]}
        assert len(codes) >= 4, f"only {len(codes)} distinct refusal reasons: {codes}"

    def test_every_gold_value_carries_its_provenance(self):
        """A number without provenance is not a gold answer, it is a guess.

        Values are null until computed. When one is filled in, how it was
        produced, by what, and when must be filled in with it.
        """
        for item in load(GOLD_SET)["answerable"]:
            if item["expect"]["value"] is None:
                continue
            truth = item["ground_truth"]
            assert truth.get("method"), f"{item['id']} has a value but no stated method"
            assert truth.get("computed_by"), f"{item['id']} has a value but no attribution"
            assert truth.get("computed_on"), f"{item['id']} has a value but no date"

    def test_gold_values_declare_whether_they_are_independently_verified(self):
        """The guard against a circular benchmark.

        A gold number produced by our own reference implementation, then used to
        grade an engine built on the same method, proves only that the two agree.
        Every value must therefore say whether it has been checked against an
        independent tool, and a PROVISIONAL one must name what would settle it.
        """
        allowed = {"PROVISIONAL", "VERIFIED"}
        for item in load(GOLD_SET)["answerable"]:
            if item["expect"]["value"] is None:
                continue
            truth = item["ground_truth"]
            status = truth.get("status")
            assert status in allowed, f"{item['id']} status {status!r} not in {allowed}"
            assert truth.get("verified_against"), (
                f"{item['id']} does not say what it was verified against"
            )
            if status == "PROVISIONAL":
                assert truth["verified_against"] == "pending", (
                    f"{item['id']} is PROVISIONAL but claims verification"
                )
                assert truth.get("caveat"), (
                    f"{item['id']} is PROVISIONAL without recording why that matters"
                )
            else:
                assert truth["verified_against"] != "pending", (
                    f"{item['id']} claims VERIFIED with nothing to verify against"
                )
