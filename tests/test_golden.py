"""Golden-test suite and regression runner (task P2-10).

Acceptance: "CI fails if any golden answer changes without an approved
update." :func:`test_the_committed_golden_file_matches_what_the_engine_computes_today`
is that gate, literally: it recomputes every gold question and fails, naming
every field that differs, unless the committed `benchmark/golden_v0.json`
matches exactly. The only approved way past it is
`python tools/golden.py --update`, committed as its own reviewable change.

Two further checks layer on top of plain regression:

* where `gold_v0.yaml` carries an independently verified value (only G01
  today - P0-05's hand-computed Surat ground truth), the engine's answer must
  be within tolerance of it, not merely unchanged from last time.
* the engine-layer refusals this phase can actually produce (a boundary
  change, a baseline the store does not yet cover) are asserted directly, so
  a regression in *why* something is refused is caught even though the full
  refusal engine (reason, alternative, English explanation) is P3-04's job,
  not this one's.
"""

from __future__ import annotations

import pytest
import yaml

from earth_agent.golden import (
    DEFAULT_GOLD_PATH,
    build_golden,
    compute_golden_entry,
    diff_golden,
    load_committed,
    load_gold_items,
)


def _store_has(short_name: str, variable: str, year: int) -> bool:
    from earth_agent.data.store import fact_table_path

    return fact_table_path(short_name, variable, year).is_file()


# Every answerable gold question needs at least 2023 IMERG; several need
# earlier years too. The regression test itself does not skip - a question
# losing coverage is exactly the kind of change it exists to catch - but
# building the live document at all needs the store to exist.
needs_store = pytest.mark.skipif(
    not _store_has("GPM_3IMERGDL", "precipitation", 2023), reason="needs a built IMERG store"
)


@needs_store
def test_the_committed_golden_file_matches_what_the_engine_computes_today():
    committed = load_committed()
    live = build_golden()
    diffs = diff_golden(committed, live)
    if diffs:
        lines = "\n".join(f"  {d}" for d in diffs)
        pytest.fail(
            f"{len(diffs)} golden field(s) changed since benchmark/golden_v0.json was "
            f"committed:\n{lines}\n\n"
            "If every change above is expected, run `python tools/golden.py --update`, "
            "review the diff, and commit benchmark/golden_v0.json with an explanation."
        )


def test_the_committed_file_itself_is_well_formed():
    """A golden file nobody can load is a golden file that silently stops checking anything."""
    committed = load_committed()
    assert committed["entries"], "benchmark/golden_v0.json is empty or missing"
    gold_ids = {item["id"] for item in load_gold_items()}
    assert set(committed["entries"]) == gold_ids, "the golden file and gold_v0.yaml disagree on ids"


# --- the regression mechanism itself, fixed after review ------------------------------


def test_a_tampered_committed_value_is_actually_caught():
    """diff_golden must genuinely fire on a real injected change, not merely look like it
    would. Found by review as a thing worth confirming by running, not just reading."""
    import copy

    committed = load_committed()
    tampered = copy.deepcopy(committed)
    tampered["entries"]["G01"]["reported_value"] = 1.0
    diffs = diff_golden(tampered, committed)
    (diff,) = [d for d in diffs if d.item_id == "G01" and d.field == "reported_value"]
    assert diff.committed == 1.0
    assert diff.live == committed["entries"]["G01"]["reported_value"]


def test_a_format_version_mismatch_is_reported_as_one_clear_diff_not_many():
    """Found by review: GOLDEN_FORMAT_VERSION was stored but never compared, so bumping it
    produced zero diffs - the opposite of the ADR's promise that a format change is 'a
    reviewable, explicit decision, not a silent reshape'."""
    import copy

    committed = load_committed()
    live = copy.deepcopy(committed)
    live["format_version"] = committed["format_version"] + 1
    diffs = diff_golden(committed, live)
    assert len(diffs) == 1
    assert diffs[0].item_id == "<document>"
    assert diffs[0].field == "format_version"


def test_a_real_programming_bug_in_query_conversion_is_not_recorded_as_a_golden_outcome():
    """Found by review: a bare `except Exception` made compute_golden_entry indistinguishable
    from an intentional validation rejection when a genuine bug - an AttributeError from a
    renamed field, say - occurred. Such a bug must propagate and fail loudly, never be
    silently baked into the golden file as 'expected' behaviour."""
    from earth_agent.agent.schema import Query

    original = Query.to_spec
    try:
        Query.to_spec = lambda self: self.this_attribute_does_not_exist
        item = {
            "id": "FAKE",
            "kind": "answerable",
            "spec": {
                "variable": "precipitation",
                "region": "Surat",
                "region_type": "district",
                "start_date": "2023-01-01",
                "end_date": "2023-01-31",
                "operation": "total",
            },
        }
        with pytest.raises(AttributeError):
            compute_golden_entry(item)
    finally:
        Query.to_spec = original


@needs_store
def test_a_timeseries_entrys_series_is_part_of_what_is_regressed():
    """Found by review: G09's entire answer is a 30-day series, and reported_value is None
    for a time series by design - without the series itself in the entry, nothing in this
    module could ever detect a regression in the one gold question whose answer is not a
    single number."""
    item = {i["id"]: i for i in load_gold_items()}["G09"]
    entry = compute_golden_entry(item)
    assert entry["status"] == "computed"
    assert entry["reported_value"] is None  # the premise: a scalar check alone sees nothing
    assert len(entry["series"]) == 30
    assert all(isinstance(day, str) for day, _ in entry["series"])


@needs_store
def test_anomaly_subfields_are_rounded_to_what_an_answer_actually_states():
    """Found by review: reading the raw AnomalyResult fields (rounded to 6 decimal places by
    _json_safe) instead of .reported(measure) could fail the regression check on changes
    finer than the 1-decimal precision percent/percentile are ever shown at."""
    gold = yaml.safe_load(DEFAULT_GOLD_PATH.read_text(encoding="utf-8"))
    item = next(i for i in gold["answerable"] if i["id"] == "G03")
    entry = compute_golden_entry({"kind": "answerable", **item})
    assert entry["status"] == "computed"
    anomaly = entry["anomaly"]
    # A display-rounded percent/percentile has at most one decimal place
    # (units.DISPLAY_DECIMALS); the unrounded float essentially never does.
    for field in ("percent", "percentile"):
        value = anomaly[field]
        assert value is None or round(value, 1) == value, (field, value)


# --- correctness, not just stability: where an independent value exists --------------------


@needs_store
def test_every_gold_value_with_an_independent_ground_truth_is_within_tolerance():
    """Regression alone cannot catch a wrong number that stays consistently wrong. Where
    gold_v0.yaml carries an independently computed value (P0-05's Surat ground truth,
    G01), the engine must actually agree with it, every time this suite runs."""
    gold = yaml.safe_load(DEFAULT_GOLD_PATH.read_text(encoding="utf-8"))
    checked = 0
    for item in gold["answerable"]:
        expect = item.get("expect") or {}
        if expect.get("value") is None:
            continue
        checked += 1
        entry = compute_golden_entry({"kind": "answerable", **item})
        assert entry["status"] == "computed", (item["id"], entry)
        tolerance = expect["value"] * expect["tolerance_pct"] / 100
        assert entry["reported_value"] == pytest.approx(expect["value"], abs=tolerance), item["id"]
    assert checked >= 1, "no gold item carries an independent value; nothing was actually checked"


# --- the engine-layer refusals this phase can produce, asserted directly -------------------


class TestEngineLayerRefusals:
    """The planner (P3-03) that would turn R01-R08's English questions into specs does not
    exist yet, so those items show up in golden_v0.json as 'not_applicable' - honestly, not
    silently skipped. What the engine layer built so far CAN refuse, correctly, is asserted
    here directly against a hand-built spec for the same scenario."""

    def test_a_point_region_is_refused_sub_grid_scale(self):
        """Caught at spec validation, before the region resolver or the store are touched."""
        from earth_agent.engine.spec import SpecError, parse_spec

        with pytest.raises(SpecError) as caught:
            parse_spec(
                {
                    "variable": "temperature_mean",
                    "region": {"name": "19.0760 N, 72.8777 E", "type": "point"},
                    "period": {"start": "2024-07-01", "end": "2024-07-01"},
                    "operation": "mean",
                }
            )
        assert "sub_grid_scale" in caught.value.codes

    def test_a_district_before_the_imerg_record_is_refused(self):
        from earth_agent.engine.spec import SpecError, parse_spec

        with pytest.raises(SpecError) as caught:
            parse_spec(
                {
                    "variable": "precipitation",
                    "region": {"name": "Pune", "type": "district"},
                    "period": {"start": "1975-06-01", "end": "1975-09-30"},
                    "operation": "total",
                }
            )
        assert "before_record_start" in caught.value.codes

    def test_a_boundary_changed_district_is_refused(self):
        """R06: Nubra, created after the boundary file was made."""
        from earth_agent.engine.analysis import RegionUnresolved, analyse

        with pytest.raises(RegionUnresolved) as caught:
            analyse(
                {
                    "variable": "precipitation",
                    "operation": "total",
                    "region": {"name": "Nubra", "type": "district"},
                    "period": {"start": "2024-06-01", "end": "2024-09-30"},
                }
            )
        assert caught.value.code == "boundary_changed"

    def test_final_run_past_its_own_end_is_refused(self):
        """R08: IMERG Final stopped on 2025-09-30."""
        from earth_agent.engine.spec import SpecError, parse_spec

        with pytest.raises(SpecError) as caught:
            parse_spec(
                {
                    "variable": "precipitation",
                    "region": {"name": "Chennai", "type": "district"},
                    "period": {"start": "2026-10-01", "end": "2026-10-31"},
                    "operation": "total",
                    "run": "final",
                }
            )
        assert "run_unavailable_for_period" in caught.value.codes
