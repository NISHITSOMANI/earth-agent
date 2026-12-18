"""Tests for the gold evaluation harness (task P3-07).

Imports ``tools/eval_gold.py`` directly via ``importlib`` rather than through
a package path - ``tools/`` is a scripts directory, not part of the installed
``earth_agent`` package (same reasoning :mod:`earth_agent.cli`'s own module
docstring gives for why the CLI itself is NOT here).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
spec = importlib.util.spec_from_file_location("eval_gold", TOOLS_DIR / "eval_gold.py")
assert spec is not None and spec.loader is not None
eval_gold = importlib.util.module_from_spec(spec)
sys.modules["eval_gold"] = eval_gold
spec.loader.exec_module(eval_gold)

TODAY = dt.date(2026, 12, 17)


def _item(gold_id: str, kind: str) -> dict:
    items = eval_gold.load_gold_items(eval_gold.DEFAULT_GOLD_PATH)
    for item in items:
        if item["id"] == gold_id and item["kind"] == kind:
            return item
    raise AssertionError(f"{gold_id} ({kind}) not found in the gold file")


class TestGradeRefusal:
    def test_r01_sub_grid_scale_passes(self) -> None:
        grade = eval_gold._grade_refusal(_item("R01", "refusal"), TODAY)
        assert grade.passed, grade.detail
        assert grade.kind == "refusal"

    def test_a_wrong_reason_code_fails_with_a_specific_detail(self) -> None:
        fake_item = {
            **_item("R01", "refusal"),
            "reason_code": "this_code_does_not_exist",
        }
        grade = eval_gold._grade_refusal(fake_item, TODAY)
        assert not grade.passed
        assert "this_code_does_not_exist" in grade.detail

    def test_a_missing_must_mention_word_fails(self) -> None:
        fake_item = {**_item("R01", "refusal"), "must_mention": ["zzz_not_in_any_message_zzz"]}
        grade = eval_gold._grade_refusal(fake_item, TODAY)
        assert not grade.passed
        assert "zzz_not_in_any_message_zzz" in grade.detail


class TestGradeAnswerable:
    @pytest.mark.store
    def test_g01_matches_its_independent_gold_value(self) -> None:
        grade = eval_gold._grade_answerable(_item("G01", "answerable"), TODAY)
        assert grade.passed, grade.detail
        assert grade.kind == "answerable_numeric"

    @pytest.mark.store
    def test_a_fabricated_gold_value_is_caught(self) -> None:
        fake_item = {
            **_item("G01", "answerable"),
            "expect": {"value": 999999.0, "units": "mm", "tolerance_pct": 2.0},
        }
        grade = eval_gold._grade_answerable(fake_item, TODAY)
        assert not grade.passed
        assert grade.kind == "answerable_numeric"
        assert "999999" in grade.detail

    @pytest.mark.store
    def test_g02_without_a_gold_value_is_a_labelled_shape_check(self) -> None:
        grade = eval_gold._grade_answerable(_item("G02", "answerable"), TODAY)
        assert grade.kind == "answerable_shape"
        assert "no independent gold value" in grade.detail

    @pytest.mark.store
    def test_shape_check_catches_a_wrong_baseline_window_not_just_variable(self) -> None:
        """Found by adversarial review: the shape check used to compare only
        variable/operation/region, silently ignoring start_date/end_date/
        baseline even though gold item G03's own note says "it must be
        2014-2023, not 2015-2024" - a baseline drifted one year off would
        still pass as long as variable/operation/region resolved correctly."""
        g03 = _item("G03", "answerable")
        wrong_baseline_item = {**g03, "spec": {**g03["spec"], "baseline": "2015-2024"}}
        grade = eval_gold._grade_answerable(wrong_baseline_item, TODAY)
        assert not grade.passed, grade.detail
        assert "baseline" in grade.detail

    @pytest.mark.store
    def test_shape_check_catches_a_wrong_date_not_just_variable(self) -> None:
        g02 = _item("G02", "answerable")
        wrong_date_item = {**g02, "spec": {**g02["spec"], "start_date": "1999-01-01"}}
        grade = eval_gold._grade_answerable(wrong_date_item, TODAY)
        assert not grade.passed, grade.detail
        assert "start_date" in grade.detail

    @pytest.mark.store
    def test_a_mismatched_spec_fails_the_shape_check(self) -> None:
        fake_item = {
            **_item("G02", "answerable"),
            "spec": {**_item("G02", "answerable")["spec"], "variable": "temperature_max"},
        }
        grade = eval_gold._grade_answerable(fake_item, TODAY)
        assert not grade.passed
        assert "variable" in grade.detail

    @pytest.mark.store
    def test_ingestion_pending_carve_out_requires_a_matching_spec_first(self) -> None:
        """Found by adversarial review: crediting INGESTION_PENDING_CODES
        without first checking the resolved spec against gold would let a
        parser that resolved the WRONG region pass, as long as that wrong
        region also happened to hit a baseline/period coverage gap."""
        bad_item = {
            **_item("G14", "answerable"),
            "spec": {**_item("G14", "answerable")["spec"], "region": "Surat"},
        }
        grade = eval_gold._grade_answerable(bad_item, TODAY)
        assert not grade.passed, grade.detail
        assert "ingestion pending" in grade.detail

    @pytest.mark.store
    def test_anomaly_gold_value_is_graded_against_percent_not_raw_value(self) -> None:
        """Found by adversarial review: _SCALAR_FACT_KEY used to map every
        anomaly to facts['anomaly.value'] (the raw period aggregate, e.g.
        874.7mm), but gold_v0.yaml's own anomaly items (G03, G14) carry
        expect.units: percent - the quantity actually being graded is
        anomaly.percent (e.g. 12.0), a completely different number. This was
        masked only because both items still carry expect.value: null; the
        fix must hold now, before P5-01 ever fills a real value in."""
        g03 = _item("G03", "answerable")
        fake_item = {
            **g03,
            "expect": {"value": 12.0, "units": "percent", "tolerance_pct": 3.0},
        }
        grade = eval_gold._grade_answerable(fake_item, TODAY)
        assert grade.kind == "answerable_numeric"
        assert "anomaly.percent" in grade.detail
        assert "anomaly.value" not in grade.detail

    def test_known_stale_boundary_district_passes_as_a_documented_exception(self) -> None:
        grade = eval_gold._grade_answerable(_item("G06", "answerable"), TODAY)
        assert grade.passed, grade.detail
        assert "boundary" in grade.detail.lower()

    @pytest.mark.store
    def test_ingestion_pending_baseline_passes_as_a_documented_exception(self) -> None:
        grade = eval_gold._grade_answerable(_item("G14", "answerable"), TODAY)
        assert grade.passed, grade.detail
        assert "ingestion not caught up" in grade.detail


class TestGradeOneNeverSilentlyDropsAFailure:
    def test_an_exception_inside_grading_is_counted_as_a_failure_not_excluded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _boom(item, today):
            raise RuntimeError("deliberate crash for this test")

        monkeypatch.setattr(eval_gold, "_grade_answerable", _boom)
        item = {**_item("G01", "answerable"), "kind": "answerable"}
        grade = eval_gold._grade_one(item, TODAY)
        assert grade.passed is False
        assert "CRASHED" in grade.detail
        assert grade.id == "G01"


class TestRun:
    @pytest.mark.store
    def test_run_reports_separate_numeric_and_shape_accuracy(self) -> None:
        result = eval_gold.run(today=TODAY)
        assert result["n_items"] == 22
        assert result["refusal_n"] == 8
        assert result["numeric_n"] == 1  # only G01 carries an independent gold value today
        assert result["refusal_accuracy_pct"] == pytest.approx(100.0)
        assert result["numeric_accuracy_pct"] == pytest.approx(100.0)
        # Numeric and shape accuracy must stay distinct statistics, never merged
        # into one number - a harness that folds a trivial n=1 numeric result
        # into a much larger shape-check denominator could report a misleadingly
        # confident "accuracy" that is mostly shape-checking in disguise.
        assert result["shape_n"] == 13

    def test_run_times_every_item_and_separates_allow_from_refuse_latency(self) -> None:
        """Task P3-08: every grade must carry a real, positive elapsed_s, and
        the ALLOW/compose path (real Parquet/DuckDB I/O) and REFUSE path (spec/
        region checks only, no store I/O) must be reported as separate
        statistics - folding them together would understate the data-reading
        path's own latency with the much faster refusal path."""
        result = eval_gold.run(today=TODAY)
        assert all(g.elapsed_s >= 0.0 for g in result["grades"])
        assert any(g.elapsed_s > 0.0 for g in result["grades"]), (
            "at least the ALLOW/compose items must take measurable time"
        )
        assert result["latency_answerable"]["n"] == 14  # numeric_n + shape_n
        assert result["latency_refusal"]["n"] == 8
        # The refusal path never touches the store - it should be at least as
        # fast as, and typically much faster than, the ALLOW path's median.
        assert result["latency_refusal"]["median_s"] <= result["latency_answerable"]["median_s"]


class TestLatencyStats:
    def test_median_and_p95_use_nearest_rank_not_interpolation(self) -> None:
        # 10 samples 1..10: p50 is the 5th value by nearest-rank (ceil(0.5*10)=5
        # -> index 4), p95 is the 10th (ceil(0.95*10)=10 -> index 9, the max).
        samples = [float(i) for i in range(1, 11)]
        stats = eval_gold._latency_stats(samples)
        assert stats["n"] == 10
        assert stats["median_s"] == 5.0
        assert stats["p95_s"] == 10.0
        assert stats["max_s"] == 10.0

    def test_empty_sample_reports_none_not_a_crash(self) -> None:
        stats = eval_gold._latency_stats([])
        assert stats == {"n": 0, "median_s": None, "p95_s": None, "max_s": None}
