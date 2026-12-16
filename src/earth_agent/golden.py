"""Golden-test suite and regression runner (task P2-10).

A **golden answer** is what the engine computes for one gold question
*today*, frozen into a committed file (`benchmark/golden_v0.json`). The
regression runner recomputes every question and compares the result against
that file. A difference fails the test, by design: the acceptance criterion
is "CI fails if any golden answer changes without an approved update," and
"approved" means a person ran :func:`write_golden` (via
``tools/golden.py --update``) and committed the new file, not that a number
happened to come out different.

**This is not the same thing as benchmark accuracy.** Only one gold question
(G01) has an independently verified value today (`docs/research/ground-truth-surat-2023.json`
via P0-05); the rest carry `value: null` in `benchmark/gold_v0.yaml`, pending
P5-01's full benchmark. A golden entry without an independent value still has
*something* to regress against: whatever the engine computed the day the
golden file was last approved. Drift from that is worth a human's attention
regardless of whether the old or the new number is the "right" one - which is
exactly why change detection is a different, and prior, concern from
correctness measurement.

**An item answers differently as the backfill completes, and that is itself
regression-worthy, not noise to filter out.** The IMERG backfill (P1-02) is
still running as Phase 2 is built; some gold questions do not yet have full
store coverage (notably G14's 2001-2020 baseline). Such a question is not
skipped - it is recorded as whatever it resolves to *today*, refusal
included. When coverage arrives and the same question starts returning a
value instead of a refusal, that is a real, approvable change: the person
running ``tools/golden.py --update`` sees exactly what changed and why.

**Only the stable part of a refusal is recorded.** `EngineError` messages for
`period_incomplete`/`baseline_incomplete` name the exact missing dates, which
shrinks week by week as ingestion proceeds even while the *question itself*
is still correctly refused. Recording the full message would make the golden
file drift on every ingest run for a reason nobody needs to approve. Only the
stable `code` is kept; the full message is available by rerunning the query
by hand.

**Why this module is not under `earth_agent.engine`.** `gold_v0.yaml`'s
question specs are in the planner's flat wire format (`agent.schema.Query`:
region as a bare string, baseline as `"YYYY-YYYY"` or `"none"`), not the
engine's own nested `QuerySpec`. Converting one into the other is exactly
`Query.to_spec()` - reusing it, rather than copying its baseline-kind
inference a second time, is what ADR 0018's "two copies of one fact" warning
argues for. But `engine.*` modules must never import `earth_agent.agent`
(ADR 0010, ADR 0016's layering test): the agent layer sits *above* the
engine, and importing it from inside the engine would invert that. This
module sits beside both, consuming the engine's computation and the agent
layer's wire format on purpose, the same way `tools/benchmark_planner.py`
already does - a harness is allowed to depend on both halves it bridges; the
numeric core may depend on neither.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pydantic
import yaml

from earth_agent.agent.schema import Query
from earth_agent.engine.analysis import EngineError, RegionUnresolved, analyse
from earth_agent.engine.provenance import ProvenanceError, build_provenance
from earth_agent.engine.spec import SpecError
from earth_agent.engine.verify import verify
from earth_agent.paths import REPO_ROOT

__all__ = [
    "DEFAULT_GOLDEN_PATH",
    "DEFAULT_GOLD_PATH",
    "GoldenDiff",
    "build_golden",
    "diff_golden",
    "load_committed",
    "load_gold_items",
    "write_golden",
]

DEFAULT_GOLD_PATH = REPO_ROOT / "benchmark" / "gold_v0.yaml"
DEFAULT_GOLDEN_PATH = REPO_ROOT / "benchmark" / "golden_v0.json"

#: Bumped whenever the shape of a golden entry changes, so an old committed
#: file is recognised as stale by its own content rather than compared
#: field-by-field against a shape it was never written in.
GOLDEN_FORMAT_VERSION = 1


@dataclass(frozen=True, slots=True)
class GoldenDiff:
    item_id: str
    field: str
    committed: Any
    live: Any

    def __str__(self) -> str:
        return f"{self.item_id}.{self.field}: committed={self.committed!r}  live={self.live!r}"


# --- reading the gold file -------------------------------------------------------------


def load_gold_items(path: Path = DEFAULT_GOLD_PATH) -> list[dict]:
    """Every gold question, answerable and refusal alike, in one flat list.

    Each item carries ``id``, ``kind`` ("answerable" or "refusal"), the
    question text, and whatever ``spec``/``expect`` or
    ``reason_code``/``must_mention`` fields ``gold_v0.yaml`` gives it.
    """
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    items: list[dict] = []
    for entry in raw.get("answerable", []):
        items.append({"kind": "answerable", **entry})
    for entry in raw.get("refusals", []):
        items.append({"kind": "refusal", **entry})
    return items


# --- computing one entry -----------------------------------------------------------------


def _query_dict(item: dict) -> dict:
    """``item["spec"]`` in the planner's flat wire format, the shape ``gold_v0.yaml`` uses."""
    spec = item["spec"]
    return {"baseline": "none", **spec}


def _json_safe(value: Any) -> Any:
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 6)  # enough precision to catch a real change, not float noise
    return value


def compute_golden_entry(item: dict) -> dict:
    """What the engine says about ``item`` right now. Never raises - every outcome is a value."""
    try:
        query_dict = _query_dict(item)
    except KeyError:
        return {"status": "not_applicable", "reason": "no spec in gold_v0.yaml for this item"}

    try:
        spec = Query.model_validate(query_dict).to_spec()
    except (pydantic.ValidationError, SpecError) as error:
        # Only the two exceptions that mean "this question was intentionally
        # rejected" are caught here. Anything else - AttributeError, TypeError,
        # a typo'd field name after a refactor - is a programming bug, not a
        # golden outcome, and must propagate and fail the build loudly rather
        # than be committed as if it were expected behaviour. Found by review:
        # a bare `except Exception` swallowed exactly that class of bug and
        # would have baked it into the golden file as a permanent "pass".
        return {"status": "rejected", "error_type": type(error).__name__}

    try:
        result = analyse(spec)
    except SpecError as error:
        return {"status": "refused", "codes": sorted(error.codes)}
    except RegionUnresolved as error:
        return {"status": "refused", "codes": [error.code]}
    except EngineError as error:
        return {"status": "refused", "codes": [error.code]}

    report = verify(result)
    entry: dict[str, Any] = {
        "status": "computed",
        "spec_fingerprint": spec.fingerprint(),
        "region": result.region.label,
        "operation": result.operation.value,
        "reported_value": _json_safe(result.reported_value),
        "units": result.units,
        "when": _json_safe(result.when),
        "coverage_complete": result.coverage.complete,
        "coverage_n_days": result.coverage.n_days,
        "coverage_n_days_with_data": result.coverage.n_days_with_data,
        "coverage_n_cells": result.coverage.n_cells,
        "verify_ok": report.ok,
        "confidence": report.confidence.value,
        "issue_codes": sorted({issue.code for issue in report.issues}),
        "limitation_codes": sorted(report.limitation_codes),
        "version_tokens": list(result.version_tokens),
        # A time series' entire answer IS this field - reported_value is None
        # for that operation by design (AnalysisResult's own docstring). Without
        # it, a regression in the per-day numbers (a swapped day, one computed
        # from the wrong cells) would be invisible to every check in this
        # module, for the one gold question whose answer is a series rather
        # than a scalar. Found by review.
        "series": [[_json_safe(day), _json_safe(value)] for day, value in result.series],
    }
    if result.anomaly is not None:
        # .reported(measure), not the raw dataclass field: the same
        # display-rounded precision an answer actually states, exactly as
        # reported_value above is the rounded form of result.value. Reading
        # the raw float and rounding it again to 6 decimal places (done for
        # every other field by _json_safe) is far finer than the 1-decimal
        # precision percent/percentile are ever shown at, and would fail the
        # regression check on changes no answer could ever surface. Found by
        # review.
        anomaly = result.anomaly
        entry["anomaly"] = {
            "value": anomaly.reported("value"),
            "normal": anomaly.reported("normal"),
            "absolute": anomaly.reported("absolute"),
            "percent": anomaly.reported("percent"),
            "percentile": anomaly.reported("percentile"),
            "n_years": anomaly.n_years,
            "overlaps_query": anomaly.overlaps_query,
        }
    try:
        provenance = build_provenance(result)
        entry["citable"] = provenance.citable
    except ProvenanceError as error:
        entry["provenance_error"] = str(error)
    return entry


def build_golden(gold_path: Path = DEFAULT_GOLD_PATH) -> dict:
    """The full golden document: one entry per gold question, keyed by id."""
    items = load_gold_items(gold_path)
    entries = {item["id"]: compute_golden_entry(item) for item in items}
    return {"format_version": GOLDEN_FORMAT_VERSION, "entries": dict(sorted(entries.items()))}


# --- committing and comparing -----------------------------------------------------------


def load_committed(path: Path = DEFAULT_GOLDEN_PATH) -> dict:
    if not path.is_file():
        return {"format_version": GOLDEN_FORMAT_VERSION, "entries": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def write_golden(document: dict, path: Path = DEFAULT_GOLDEN_PATH) -> None:
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def diff_golden(committed: dict, live: dict) -> list[GoldenDiff]:
    """Every field that differs between a committed golden document and a live one.

    An id present in only one of the two is reported as a diff on a
    synthetic ``"<missing>"`` field, so a gold question added or removed from
    ``gold_v0.yaml`` is caught the same way a changed value is. A
    ``format_version`` mismatch is reported as its own single diff, on a
    synthetic ``"<document>"`` id, ahead of any per-entry comparison: a
    format change is a different kind of event from a value changing inside
    the same format, and conflating the two (found by review:
    ``GOLDEN_FORMAT_VERSION`` was stored but never actually compared) would
    report twenty confusing per-field diffs instead of the one true cause.
    """
    diffs: list[GoldenDiff] = []
    if committed.get("format_version") != live.get("format_version"):
        diffs.append(
            GoldenDiff(
                "<document>",
                "format_version",
                committed.get("format_version"),
                live.get("format_version"),
            )
        )
        return diffs
    committed_entries = committed.get("entries", {})
    live_entries = live.get("entries", {})
    for item_id in sorted(set(committed_entries) | set(live_entries)):
        before = committed_entries.get(item_id)
        after = live_entries.get(item_id)
        if before is None:
            diffs.append(GoldenDiff(item_id, "<missing>", None, "present"))
            continue
        if after is None:
            diffs.append(GoldenDiff(item_id, "<missing>", "present", None))
            continue
        for field in sorted(set(before) | set(after)):
            if before.get(field) != after.get(field):
                diffs.append(GoldenDiff(item_id, field, before.get(field), after.get(field)))
    return diffs
