#!/usr/bin/env python3
"""Run every gold question's plain English through the whole pipeline (task P3-07).

    python tools/eval_gold.py
    python tools/eval_gold.py --out eval_gold_result.json

This is the first harness that grades the WHOLE pipeline - parsing included.
:mod:`earth_agent.golden` (P2-10) feeds ``gold_v0.yaml``'s ``spec:`` blocks
straight to the engine; its own module docstring is explicit that this is
engine regression testing, not benchmark accuracy, and it never calls the
parser at all. This script instead takes each item's ``question:`` text -
exactly what a real user would type - through
:func:`earth_agent.agent.refuse.decide` and, for an ALLOW outcome,
:func:`earth_agent.agent.compose.compose`. A question the parser cannot
translate, or translates to the wrong spec, is a failure here even when
``golden.py``'s own suite is green, because that suite was never asked the
question in English at all.

Two different things are reported, and they are kept visually and
numerically separate on purpose:

**Refusal accuracy** - all 8 refusal items (R01-R08) grade cleanly today:
each one either reaches :attr:`~earth_agent.agent.refuse.Outcome.REFUSE` with
the gold file's own ``reason_code``, every ``must_mention`` word in the
message, and a real suggested alternative, or it does not.

**Numeric accuracy** - ``gold_v0.yaml``'s own STATUS comment says only one
item, G01, carries an independently computed gold ``value`` today; the other
13 answerable items carry ``value: null``, pending P5-01's full benchmark.
Grading "accuracy" against a null expected value is not accuracy at all, so
those 13 items get a separate, explicitly-labelled "shape" check instead
(right variable/operation/region, :attr:`Answer.ok` reached) that is NEVER
folded into the numeric accuracy percentage. Conflating the two would let a
tiny, trivially gameable n=1 numeric statistic hide behind a much larger
shape-check denominator and read as something it is not.

**"20" vs "22" gold questions.** The implementation plan's exit gate G3 reads
"the 20 gold questions"; ``gold_v0.yaml`` as committed holds 22 (14
answerable, 8 refusal). This script grades against the real, current file (22
items) and reports the discrepancy rather than silently truncating to 20 or
rewriting the plan's wording - see ADR 0027.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import time
import traceback
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from earth_agent.agent.compose import compose
from earth_agent.agent.refuse import Outcome, decide
from earth_agent.golden import DEFAULT_GOLD_PATH, load_gold_items

#: Anchors every clock-dependent check (future-date, latency-tier, and the
#: parser's own relative terms) so a re-run on a different calendar day grades
#: the same way. Matches tests/test_refuse.py's own ``TODAY`` exactly, so this
#: harness's numbers are directly comparable to what the test suite already
#: asserts about the same gold file.
DEFAULT_TODAY = dt.date(2026, 12, 17)

#: Jaipur and Jodhpur are labelled answerable in ``gold_v0.yaml``, but both now
#: carry ``DistrictStatus.BOUNDARY_CUT`` in the committed
#: ``district_changes.yaml`` (the 2024-12-29 Rajasthan reorganisation) -
#: confirmed directly against ``earth_agent.engine.regions.resolve_region``,
#: independent of this script, and already the refusal engine's own tested
#: behaviour (``tests/test_refuse.py``'s ``_KNOWN_STALE_ANSWERABLE``, ADR
#: 0024's "Found by testing"). The honest current outcome for both is REFUSE
#: (``boundary_changed``); grading that as a failure here would penalise the
#: pipeline for being honest about boundary data that moved since the gold
#: file was written. Duplicated here, not imported from a ``tests/`` module -
#: a ``tools/`` harness does not import test modules, the same discipline
#: ``golden.py`` and ``benchmark_planner.py`` already follow.
KNOWN_STALE_ANSWERABLE = {"G06", "G07"}

#: ``compose()`` reason codes that mean "the backfill has not reached this
#: data yet", not "something is wrong with the parse or the composition".
#: ``golden.py``'s own module docstring names this exact situation for G14's
#: 2001-2020 baseline and is explicit that it is not skipped - it is recorded
#: as whatever it resolves to today, refusal included, and that is itself
#: regression-worthy, not a defect to paper over. This harness follows the
#: same philosophy: an item that resolves to one of these codes is reported
#: as a pass with the real reason named, not folded silently into "it worked"
#: and not counted as a parser/composer failure either - the two are
#: different events and must read differently in the per-item table.
INGESTION_PENDING_CODES = {"period_incomplete", "baseline_incomplete"}

PASS_THRESHOLD_PCT = 90.0

#: IMPLEMENTATION-PLAN.md's P3-08 exit criterion: median < 60s, p95 < 90s on
#: the gold set, measured on the ALLOW/compose path (the one that reads real
#: Parquet/DuckDB data) - see ADR 0028.
LATENCY_MEDIAN_TARGET_S = 60.0
LATENCY_P95_TARGET_S = 90.0


@dataclass
class ItemGrade:
    id: str
    kind: str  # "refusal" | "answerable_numeric" | "answerable_shape"
    question: str
    passed: bool
    detail: str
    #: Wall-clock seconds for this one item alone (task P3-08). Added here
    #: rather than only timing the whole run, because a median/p95 over the
    #: gold set needs a real per-item sample, not the total divided by count -
    #: the items are not uniform (a 20-year anomaly baseline reads far more
    #: data than a one-month scalar), so an average would hide exactly the
    #: spread the latency target cares about.
    elapsed_s: float = 0.0


def _grade_refusal(item: dict, today: dt.date) -> ItemGrade:
    decision = decide(item["question"], today=today)
    if decision.outcome is not Outcome.REFUSE:
        return ItemGrade(
            item["id"],
            "refusal",
            item["question"],
            False,
            f"expected REFUSE, got {decision.outcome.value} (reason_code={decision.reason_code!r})",
        )
    if decision.reason_code != item["reason_code"]:
        return ItemGrade(
            item["id"],
            "refusal",
            item["question"],
            False,
            f"reason_code {decision.reason_code!r} != expected {item['reason_code']!r}",
        )
    lowered = decision.message.lower()
    missing = [w for w in item["must_mention"] if str(w).lower() not in lowered]
    if missing:
        return ItemGrade(
            item["id"], "refusal", item["question"], False, f"message missing words: {missing}"
        )
    if item.get("must_offer_alternative") and not (
        decision.suggested_alternative and len(decision.suggested_alternative) > 10
    ):
        return ItemGrade(
            item["id"],
            "refusal",
            item["question"],
            False,
            "must_offer_alternative is set but suggested_alternative is missing or too short",
        )
    return ItemGrade(item["id"], "refusal", item["question"], True, f"ok [{decision.reason_code}]")


def _spec_mismatches(decision_spec: Any, spec: dict) -> list[str]:
    """Every way ``decision_spec`` (the parsed/resolved ``QuerySpec``) disagrees
    with ``spec`` (the gold file's own expected spec dict).

    Checks variable, operation, region, the period's start/end dates and the
    baseline window - not just variable/operation/region. Found by
    adversarial review: the first version of this check stopped at
    region, so a parser bug that shifted a date or a baseline window (exactly
    what gold item G03's own note says is graded: "it must be 2014-2023, not
    2015-2024") would still resolve the same variable/operation/region and
    silently pass. Shared between the shape-only check and the
    ingestion-pending carve-out below, so a question that resolves to the
    WRONG region cannot be waved through as "ingestion not caught up yet"
    just because that wrong region also happens to hit a coverage gap.
    """
    if decision_spec is None:
        return ["no QuerySpec to compare (decision did not reach ALLOW)"]
    mismatches: list[str] = []
    if spec.get("variable") and decision_spec.variable.value != spec["variable"]:
        mismatches.append(
            f"variable: got {decision_spec.variable.value!r}, want {spec['variable']!r}"
        )
    if spec.get("operation") and decision_spec.operation.value != spec["operation"]:
        mismatches.append(
            f"operation: got {decision_spec.operation.value!r}, want {spec['operation']!r}"
        )
    if spec.get("region") and decision_spec.region.name.lower() != str(spec["region"]).lower():
        mismatches.append(f"region: got {decision_spec.region.name!r}, want {spec['region']!r}")
    if spec.get("start_date") and decision_spec.period.start.isoformat() != str(spec["start_date"]):
        mismatches.append(
            f"start_date: got {decision_spec.period.start.isoformat()!r}, "
            f"want {spec['start_date']!r}"
        )
    if spec.get("end_date") and decision_spec.period.end.isoformat() != str(spec["end_date"]):
        mismatches.append(
            f"end_date: got {decision_spec.period.end.isoformat()!r}, want {spec['end_date']!r}"
        )
    gold_baseline = spec.get("baseline")
    if gold_baseline and gold_baseline != "none":
        got_baseline = (
            decision_spec.baseline.label if decision_spec.baseline is not None else "none"
        )
        if got_baseline != gold_baseline:
            mismatches.append(f"baseline: got {got_baseline!r}, want {gold_baseline!r}")
    return mismatches


def _numeric_fact(answer, operation: str, units: str) -> tuple[float | None, str]:
    """The ``Answer.facts`` value to grade against ``gold_v0.yaml``'s own
    ``expect.value``/``expect.units``, and which fact key it came from.

    Keyed by (operation, units), not by operation alone. Found by adversarial
    review: an anomaly's gold ``expect.units`` is ``"percent"`` for every
    anomaly item today (G03, G14), so the quantity being graded is
    :attr:`~earth_agent.engine.anomaly.AnomalyResult.percent`, never
    :attr:`~earth_agent.engine.anomaly.AnomalyResult.value` (the raw period
    aggregate, in native units) - comparing a percent gold value against a
    native-units fact is not almost right, it is a different quantity with
    different magnitude entirely, masked today only because both anomaly
    items still carry ``expect.value: null``.
    """
    if operation != "anomaly":
        return answer.facts.get("value"), "value"
    if units == "percent":
        if "anomaly.percent" not in answer.facts:
            return None, "anomaly.percent (withheld)"
        return answer.facts["anomaly.percent"], "anomaly.percent"
    # A native-units anomaly gold value (none exists in gold_v0.yaml today) is
    # the delta from normal, not the raw period aggregate.
    return answer.facts.get("anomaly.absolute_abs"), "anomaly.absolute_abs"


def _grade_answerable(item: dict, today: dt.date) -> ItemGrade:
    decision = decide(item["question"], today=today)
    spec = item.get("spec") or {}

    if item["id"] in KNOWN_STALE_ANSWERABLE:
        if decision.outcome is Outcome.REFUSE and decision.reason_code == "boundary_changed":
            return ItemGrade(
                item["id"],
                "answerable_shape",
                item["question"],
                True,
                "known-stale boundary drift (ADR 0024): correctly refused, not graded as a miss",
            )
        return ItemGrade(
            item["id"],
            "answerable_shape",
            item["question"],
            False,
            f"expected known-stale REFUSE/boundary_changed, got "
            f"{decision.outcome.value}/{decision.reason_code}",
        )

    if decision.outcome is not Outcome.ALLOW:
        return ItemGrade(
            item["id"],
            "answerable_shape",
            item["question"],
            False,
            f"expected ALLOW, got {decision.outcome.value} "
            f"({decision.reason_code}): {decision.message}",
        )

    # The spec must match the gold file's own spec BEFORE any ingestion-pending
    # carve-out is applied - found by adversarial review: without this check
    # first, a parser that resolved the wrong region could still be credited a
    # pass if that wrong region happened to also hit a baseline/period gap.
    mismatches = _spec_mismatches(decision.spec, spec)

    answer = compose(decision)
    if not answer.ok:
        if answer.reason_code in INGESTION_PENDING_CODES and not mismatches:
            return ItemGrade(
                item["id"],
                "answerable_shape",
                item["question"],
                True,
                f"ingestion not caught up yet [{answer.reason_code}] (not a parser/composer "
                "defect - see golden.py's own G14 precedent; spec confirmed to match gold "
                "before crediting this): " + answer.message[:160],
            )
        if answer.reason_code in INGESTION_PENDING_CODES:
            return ItemGrade(
                item["id"],
                "answerable_shape",
                item["question"],
                False,
                f"reached [{answer.reason_code}] but the resolved spec did not match gold, "
                f"so this is not credited as 'ingestion pending': mismatches: {mismatches}",
            )
        return ItemGrade(
            item["id"],
            "answerable_shape",
            item["question"],
            False,
            f"compose() withheld the answer: [{answer.reason_code}] {answer.message}",
        )

    expect = item.get("expect") or {}
    gold_value = expect.get("value")

    if gold_value is not None:
        operation = spec.get("operation", "")
        units = expect.get("units", "")
        reported, fact_key = _numeric_fact(answer, operation, units)
        if reported is None:
            return ItemGrade(
                item["id"],
                "answerable_numeric",
                item["question"],
                False,
                f"no fact ({fact_key}) to grade for operation {operation!r}/units {units!r}",
            )
        tolerance_pct = expect.get("tolerance_pct", 0.0)
        if gold_value == 0:
            pct_off = 0.0 if reported == 0 else float("inf")
        else:
            pct_off = abs(reported - gold_value) / abs(gold_value) * 100
        passed = pct_off <= tolerance_pct
        return ItemGrade(
            item["id"],
            "answerable_numeric",
            item["question"],
            passed,
            f"got {reported} (fact {fact_key}), gold {gold_value} {units} "
            f"(off by {pct_off:.3f}%, tolerance {tolerance_pct}%)",
        )

    # No independent gold value exists yet (gold_v0.yaml's own STATUS comment:
    # pending P5-01). A looser "did the pipeline get the shape right" check -
    # NEVER counted as numeric accuracy. Checks variable/operation/region AND
    # the period's dates and the baseline window (see _spec_mismatches).
    detail = "shape-only check (no independent gold value yet, pending P5-01): " + (
        "matches the gold spec" if not mismatches else f"mismatches: {mismatches}"
    )
    return ItemGrade(item["id"], "answerable_shape", item["question"], not mismatches, detail)


def _grade_one(item: dict, today: dt.date) -> ItemGrade:
    """Never let one item's exception vanish the item from the count - a crash
    is a failure, not a silent exclusion from the denominator.

    Timed as one call (task P3-08): the per-item wall-clock cost is recorded
    here, wrapping the existing grading functions rather than touching their
    internal ``ItemGrade`` construction sites, so timing can never change what
    any of them decides to pass or fail.
    """
    started = time.perf_counter()
    try:
        if item["kind"] == "refusal":
            grade = _grade_refusal(item, today)
        else:
            grade = _grade_answerable(item, today)
    except Exception:
        grade = ItemGrade(
            item["id"],
            item["kind"],
            item["question"],
            False,
            f"CRASHED: {traceback.format_exc(limit=3)}",
        )
    return replace(grade, elapsed_s=time.perf_counter() - started)


def _latency_stats(samples: list[float]) -> dict[str, float | int | None]:
    """Median and p95 over ``samples``, nearest-rank (no interpolation, no numpy).

    Nearest-rank is the simpler, more conservative choice for a sample this
    small (22 items at most): interpolating between two real measurements
    would invent a latency nobody actually observed.
    """
    if not samples:
        return {"n": 0, "median_s": None, "p95_s": None, "max_s": None}
    ordered = sorted(samples)
    n = len(ordered)

    def rank(pct: float) -> float:
        index = max(0, math.ceil(pct * n) - 1)
        return ordered[min(index, n - 1)]

    return {"n": n, "median_s": rank(0.50), "p95_s": rank(0.95), "max_s": ordered[-1]}


def run(today: dt.date = DEFAULT_TODAY, gold_path: Path = DEFAULT_GOLD_PATH) -> dict[str, Any]:
    items = load_gold_items(gold_path)
    started = time.perf_counter()
    grades = [_grade_one(item, today) for item in items]
    elapsed_s = time.perf_counter() - started

    refusals = [g for g in grades if g.kind == "refusal"]
    numeric = [g for g in grades if g.kind == "answerable_numeric"]
    shape = [g for g in grades if g.kind == "answerable_shape"]
    answerable = numeric + shape

    def pct(graded: list[ItemGrade]) -> float | None:
        return 100.0 * sum(g.passed for g in graded) / len(graded) if graded else None

    return {
        "n_items": len(items),
        "n_expected_by_plan": 20,  # IMPLEMENTATION-PLAN.md's exit gate G3 wording; see ADR 0027
        "elapsed_s": elapsed_s,
        "refusal_accuracy_pct": pct(refusals),
        "refusal_n": len(refusals),
        "numeric_accuracy_pct": pct(numeric),
        "numeric_n": len(numeric),
        "shape_accuracy_pct": pct(shape),
        "shape_n": len(shape),
        "grades": grades,
        # Latency (task P3-08). Reported separately for the ALLOW/compose path
        # (the one that reads real Parquet/DuckDB data - "answerable" here
        # means the parser routed to ALLOW, whether or not it then composed
        # successfully) versus REFUSE/CLARIFY (resolved from the spec/region
        # layer alone, no store I/O at all) - see ADR 0028 for why these are
        # not combined into one figure: the 60s/90s exit-gate target is about
        # the data-reading path, and folding in the much faster refusal path
        # would understate it.
        "latency_answerable": _latency_stats([g.elapsed_s for g in answerable]),
        "latency_refusal": _latency_stats([g.elapsed_s for g in refusals]),
        "latency_all": _latency_stats([g.elapsed_s for g in grades]),
    }


def _print_report(result: dict[str, Any]) -> None:
    print(
        f"gold items graded: {result['n_items']} "
        f'(plan\'s exit gate G3 says "20"; the committed gold file holds '
        f"{result['n_items']} - see ADR 0027)"
    )
    print(f"elapsed: {result['elapsed_s']:.2f}s\n")

    print("--- per item ---")
    for g in result["grades"]:
        mark = "PASS" if g.passed else "FAIL"
        print(f"  {mark}  {g.id:<4} [{g.kind:<17}]  {g.detail}  ({g.elapsed_s:.2f}s)")

    print("\n--- summary ---")
    if result["refusal_accuracy_pct"] is not None:
        print(
            f"  refusal accuracy      {result['refusal_accuracy_pct']:5.1f}%  "
            f"({result['refusal_n']} items)"
        )
    if result["numeric_accuracy_pct"] is not None:
        print(
            f"  numeric accuracy      {result['numeric_accuracy_pct']:5.1f}%  "
            f"({result['numeric_n']} item(s) with an independent gold value)"
        )
    else:
        print("  numeric accuracy      n/a (no item carries an independent gold value)")
    if result["shape_accuracy_pct"] is not None:
        print(
            f"  shape-only accuracy   {result['shape_accuracy_pct']:5.1f}%  "
            f"({result['shape_n']} items, NOT numeric accuracy - see module docstring)"
        )

    gate_numeric = result["numeric_accuracy_pct"]
    gate_refusal = result["refusal_accuracy_pct"]
    print("\n--- exit gate G3 ---")
    if gate_numeric is None or result["numeric_n"] < 5:
        print(
            f"  NOT MEANINGFULLY MEASURABLE YET: only {result['numeric_n']} item(s) carry an "
            "independent gold value today (gold_v0.yaml's own STATUS comment: the rest are "
            "pending P5-01's full benchmark). A pass/fail on this small an n would not mean "
            "what the exit gate intends."
        )
    elif gate_numeric >= PASS_THRESHOLD_PCT and gate_refusal >= PASS_THRESHOLD_PCT:
        print(f"  MET: numeric {gate_numeric:.1f}% and refusal {gate_refusal:.1f}% both >= 90%")
    else:
        print(
            f"  NOT MET: numeric {gate_numeric:.1f}%, refusal {gate_refusal:.1f}% "
            "(both must be >= 90%)"
        )

    print("\n--- latency (task P3-08) ---")
    lat = result["latency_answerable"]
    if lat["n"]:
        print(
            f"  ALLOW/compose path   n={lat['n']}  median {lat['median_s']:.2f}s  "
            f"p95 {lat['p95_s']:.2f}s  max {lat['max_s']:.2f}s"
        )
    lat_r = result["latency_refusal"]
    if lat_r["n"]:
        print(
            f"  REFUSE path          n={lat_r['n']}  median {lat_r['median_s']:.2f}s  "
            f"p95 {lat_r['p95_s']:.2f}s  max {lat_r['max_s']:.2f}s"
        )
    if lat["n"]:
        latency_ok = (
            lat["median_s"] < LATENCY_MEDIAN_TARGET_S and lat["p95_s"] < LATENCY_P95_TARGET_S
        )
        verdict = "MET" if latency_ok else "NOT MET"
        print(
            f"  exit gate (ALLOW path): {verdict} - target median < "
            f"{LATENCY_MEDIAN_TARGET_S:.0f}s, p95 < {LATENCY_P95_TARGET_S:.0f}s"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--today", type=dt.date.fromisoformat, default=DEFAULT_TODAY)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD_PATH)
    parser.add_argument("--out", type=Path, help="write the full result as JSON")
    args = parser.parse_args(argv)

    result = run(today=args.today, gold_path=args.gold)
    _print_report(result)

    if args.out:
        serialisable = {**result, "grades": [asdict(g) for g in result["grades"]]}
        args.out.write_text(json.dumps(serialisable, indent=2, default=str), encoding="utf-8")
        print(f"\nwrote {args.out}")

    refusal_ok = (result["refusal_accuracy_pct"] or 0) >= PASS_THRESHOLD_PCT
    numeric_ok = (
        result["numeric_n"] >= 5 and (result["numeric_accuracy_pct"] or 0) >= PASS_THRESHOLD_PCT
    )
    return 0 if refusal_ok and numeric_ok else 1


if __name__ == "__main__":
    sys.exit(main())
