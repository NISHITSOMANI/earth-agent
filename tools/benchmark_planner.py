#!/usr/bin/env python3
"""Benchmark planner models against the held-out question set (task P0-07).

    python tools/benchmark_planner.py --models qwen3.5:2b-q4_K_M granite4:7b-a1b-h

Grades **all seven** fields. The earlier bake-off this replaces silently omitted
``baseline`` from its field list and reported "12/12 on all 7 fields" for what was
really 12 x 6 - and the model it recommended got ``baseline`` wrong. The graded
field list therefore lives in :data:`earth_agent.agent.schema.GRADED_FIELDS` and is
imported, never retyped.

Also records the machine's power and memory state, because a previous run was
taken on battery under memory pressure and every latency figure moved by 3-4x
when re-run. Numbers taken on battery are reported as such and should not be
compared against numbers taken on AC.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from earth_agent.agent.planner import OllamaPlanner, list_models, model_licence
from earth_agent.agent.schema import GRADED_FIELDS
from earth_agent.paths import REPO_ROOT

QUESTIONS_PATH = REPO_ROOT / "benchmark" / "planner_questions.yaml"


@dataclass
class ItemResult:
    qid: str
    question: str
    ok: bool
    error: str | None
    latency_s: float
    tokens_per_second: float | None
    field_correct: dict[str, bool] = field(default_factory=dict)
    got: dict[str, Any] = field(default_factory=dict)
    expected: dict[str, Any] = field(default_factory=dict)

    @property
    def all_fields_correct(self) -> bool:
        return bool(self.field_correct) and all(self.field_correct.values())


def power_state() -> dict[str, Any]:
    """AC or battery, and free memory. Latency numbers are meaningless without it."""
    if platform.system() != "Windows":
        return {"platform": platform.system(), "on_ac": None, "free_ram_gb": None}
    script = (
        "$b=Get-CimInstance Win32_Battery;"
        "$o=Get-CimInstance Win32_OperatingSystem;"
        "$ac = if($b){ $b.BatteryStatus -ne 1 } else { $true };"
        "[pscustomobject]@{on_ac=$ac; free_ram_gb=[math]::Round($o.FreePhysicalMemory/1MB,2)}"
        "| ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        ).stdout.strip()
        return json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return {"on_ac": None, "free_ram_gb": None}


def normalise(value: Any) -> str:
    """Compare as trimmed, case-folded strings. Dates from YAML arrive as objects."""
    return str(value).strip().casefold()


def grade(model: str, questions: list[dict], warm_up: bool) -> list[ItemResult]:
    planner = OllamaPlanner(model=model)
    if warm_up:
        print(f"  warming up {model} ...", flush=True)
        planner.warm_up()

    results: list[ItemResult] = []
    for item in questions:
        expected = {k: normalise(v) for k, v in item["expected"].items()}
        outcome = planner.plan(item["question"])
        raw = outcome.raw or {}
        got = {f: normalise(raw.get(f, "<missing>")) for f in GRADED_FIELDS}
        results.append(
            ItemResult(
                qid=item["id"],
                question=item["question"],
                ok=outcome.ok,
                error=outcome.error,
                latency_s=outcome.latency_s,
                tokens_per_second=outcome.tokens_per_second,
                field_correct={f: got[f] == expected.get(f, "<absent>") for f in GRADED_FIELDS},
                got=got,
                expected=expected,
            )
        )
        mark = "ok  " if results[-1].all_fields_correct else "FAIL"
        wrong = [f for f, c in results[-1].field_correct.items() if not c]
        detail = f"  wrong: {', '.join(wrong)}" if wrong else ""
        print(f"  {mark} {item['id']}  {outcome.latency_s:5.1f}s{detail}", flush=True)
    return results


def report(model: str, results: list[ItemResult], licence: str) -> dict[str, Any]:
    n = len(results)
    exact = sum(r.all_fields_correct for r in results)
    per_field = {f: sum(r.field_correct.get(f, False) for r in results) for f in GRADED_FIELDS}
    valid = [r for r in results if r.ok]
    latencies = sorted(r.latency_s for r in results)
    rates = [r.tokens_per_second for r in results if r.tokens_per_second]

    print(f"\n--- {model} ---")
    print(f"  licence              {licence}")
    print(f"  exact match (7/7)    {exact}/{n}  ({100 * exact / n:.0f}%)")
    print(f"  schema+semantic ok   {len(valid)}/{n}")
    print("  per field:")
    for f in GRADED_FIELDS:
        print(f"    {f:<14} {per_field[f]:>2}/{n}")
    if latencies:
        print(f"  latency median       {latencies[len(latencies) // 2]:.1f}s")
        print(f"  latency max          {latencies[-1]:.1f}s")
    if rates:
        print(f"  generation           {sum(rates) / len(rates):.1f} tok/s mean")

    failures = [r for r in results if not r.all_fields_correct]
    if failures:
        print(f"  failures ({len(failures)}):")
        for r in failures:
            for f, correct in r.field_correct.items():
                if not correct:
                    print(f"    {r.qid} {f}: got {r.got[f]!r}, want {r.expected.get(f)!r}")
            if r.error:
                print(f"    {r.qid} error: {r.error}")

    return {
        "model": model,
        "licence": licence,
        "n": n,
        "exact_match": exact,
        "valid": len(valid),
        "per_field": per_field,
        "latency_median_s": latencies[len(latencies) // 2] if latencies else None,
        "latency_max_s": latencies[-1] if latencies else None,
        "tokens_per_second_mean": sum(rates) / len(rates) if rates else None,
        "failures": [
            {
                "id": r.qid,
                "question": r.question,
                "wrong": {
                    f: {"got": r.got[f], "want": r.expected.get(f)}
                    for f, c in r.field_correct.items()
                    if not c
                },
                "error": r.error,
            }
            for r in failures
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--questions", type=Path, default=QUESTIONS_PATH)
    parser.add_argument("--out", type=Path, help="write the full result as JSON")
    parser.add_argument("--no-warm-up", action="store_true")
    parser.add_argument(
        "--allow-battery",
        action="store_true",
        help="run even on battery; results will be flagged unreliable",
    )
    args = parser.parse_args()

    state = power_state()
    print(f"power: on_ac={state.get('on_ac')}  free_ram_gb={state.get('free_ram_gb')}")
    if state.get("on_ac") is False and not args.allow_battery:
        sys.exit(
            "Refusing to benchmark on battery. A previous run on battery produced latency\n"
            "figures 3-4x worse than the same test on mains, which invalidated the model\n"
            "choice built on them. Plug in, or pass --allow-battery to record flagged numbers."
        )

    questions = yaml.safe_load(args.questions.read_text(encoding="utf-8"))
    available = set(list_models())
    print(f"questions: {len(questions)}   models available: {len(available)}\n")

    summaries = []
    for model in args.models:
        if model not in available:
            print(f"--- {model} --- NOT INSTALLED, skipping (ollama pull {model})\n")
            continue
        licence = model_licence(model)
        print(f"running {model}  [{licence}]")
        summaries.append(report(model, grade(model, questions, not args.no_warm_up), licence))

    if summaries:
        print("\n=== comparison ===")
        print(f"  {'model':<24} {'7/7':>6}  {'median':>7}  licence")
        for s in sorted(summaries, key=lambda s: -s["exact_match"]):
            pct = f"{s['exact_match']}/{s['n']}"
            med = f"{s['latency_median_s']:.1f}s" if s["latency_median_s"] else "-"
            print(f"  {s['model']:<24} {pct:>6}  {med:>7}  {s['licence'][:40]}")

    if args.out:
        args.out.write_text(
            json.dumps({"power": state, "results": summaries}, indent=2), encoding="utf-8"
        )
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
