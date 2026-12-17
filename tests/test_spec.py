"""The production query spec (task P2-01).

Acceptance: "schema + validator + 20 valid/invalid examples tested". The
examples live in ``tests/fixtures/query_specs.yaml``; this file runs each of
them, pins the committed JSON Schema to the model, and tests the rules that are
easier to state as code than as an example - the baseline kinds that resolve
ADR 0013's tension, period shifting across year boundaries and leap days, and
the layering that keeps the registry below the engine.
"""

from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path

import pytest
import yaml

from earth_agent.engine.spec import (
    DEFAULT_BASELINE_YEARS,
    MIN_BASELINE_YEARS,
    QUERY_SPEC_JSON_SCHEMA,
    SCHEMA_PATH,
    BaselineKind,
    BaselineSpec,
    Operation,
    Period,
    QuerySpec,
    RunPolicy,
    SpecError,
    Variable,
    json_schema_text,
    parse_spec,
    shift_period,
)

REPO = Path(__file__).resolve().parent.parent
EXAMPLES = yaml.safe_load((REPO / "tests" / "fixtures" / "query_specs.yaml").read_text("utf-8"))


def spec(**overrides) -> QuerySpec:
    base = {
        "variable": "precipitation",
        "region": {"name": "Surat", "type": "district"},
        "period": {"start": "2023-06-01", "end": "2023-09-30"},
        "operation": "total",
    }
    return parse_spec(base | overrides)


# --- the examples --------------------------------------------------------------


def test_there_are_at_least_twenty_examples_of_each_outcome_combined():
    assert len(EXAMPLES["valid"]) + len(EXAMPLES["invalid"]) >= 20
    assert len(EXAMPLES["valid"]) >= 10
    assert len(EXAMPLES["invalid"]) >= 10
    ids = [e["id"] for e in EXAMPLES["valid"] + EXAMPLES["invalid"]]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("example", EXAMPLES["valid"], ids=lambda e: e["id"])
def test_valid_example_parses(example):
    parsed = parse_spec(example["spec"])
    if "overlaps" in example:
        assert parsed.baseline_overlaps_query is example["overlaps"]


@pytest.mark.parametrize("example", EXAMPLES["invalid"], ids=lambda e: e["id"])
def test_invalid_example_fails_with_exactly_its_codes(example):
    with pytest.raises(SpecError) as caught:
        parse_spec(example["spec"])
    assert set(caught.value.codes) == set(example["codes"]), str(caught.value)


def test_every_invalid_code_is_exercised_by_an_example():
    """A rule with no example is a rule nobody has seen fire."""
    seen = {code for e in EXAMPLES["invalid"] for code in e["codes"]}
    expected = {
        "anomaly_period_too_long",
        "baseline_forbidden",
        "baseline_not_reference",
        "baseline_not_trailing",
        "baseline_outside_record",
        "baseline_required",
        "baseline_reversed",
        "baseline_too_short",
        "before_record_start",
        "operation_invalid_for_variable",
        "period_reversed",
        "run_not_offered",
        "run_unavailable_for_period",
        "schema",
        "state_on_state",
        "sub_grid_scale",
    }
    assert expected <= seen, expected - seen


def test_the_gold_questions_all_convert_to_executable_specs():
    """Every answerable gold question must be expressible, or the engine cannot be graded on it."""
    from earth_agent.agent.schema import Query

    gold = yaml.safe_load((REPO / "benchmark" / "gold_v0.yaml").read_text("utf-8"))
    for item in gold["answerable"]:
        query = Query.model_validate({"baseline": "none"} | item["spec"])
        converted = query.to_spec()
        assert converted.variable.value == item["spec"]["variable"], item["id"]


# --- the JSON Schema -----------------------------------------------------------


def test_the_committed_json_schema_matches_the_model():
    committed = SCHEMA_PATH.read_text(encoding="utf-8")
    assert committed == json_schema_text(), (
        "engine/query_spec.schema.json is stale; regenerate it with the command in "
        "earth_agent.engine.spec.json_schema_text's docstring"
    )


def test_the_json_schema_forbids_unknown_fields_everywhere():
    assert QUERY_SPEC_JSON_SCHEMA["additionalProperties"] is False
    for name, definition in QUERY_SPEC_JSON_SCHEMA["$defs"].items():
        if definition.get("type") == "object":
            assert definition["additionalProperties"] is False, name


def test_a_spec_round_trips_through_json():
    original = parse_spec(EXAMPLES["valid"][1]["spec"])
    assert parse_spec(original.canonical_json()) == original


# --- the baseline kinds: ADR 0013's tension, resolved ----------------------------


class TestBaselineKinds:
    def test_reference_may_overlap_and_says_so(self):
        overlapping = spec(
            period={"start": "2015-06-01", "end": "2015-09-30"},
            operation="anomaly",
            baseline=BaselineSpec.reference().model_dump(),
        )
        assert overlapping.baseline_overlaps_query

    def test_reference_after_its_window_does_not_overlap(self):
        later = spec(operation="anomaly", baseline=BaselineSpec.reference().model_dump())
        assert not later.baseline_overlaps_query

    def test_trailing_is_a_definition_not_a_check(self):
        """The constructor cannot produce the error the planner model made."""
        made = BaselineSpec.trailing(10, dt.date(2024, 6, 1))
        assert (made.first_year, made.last_year) == (2014, 2023)
        assert made.kind is BaselineKind.TRAILING

    def test_trailing_cannot_overlap_for_any_valid_period(self):
        """A trailing baseline plus the 366-day cap means overlap is impossible."""
        for start, end in [
            ("2024-01-01", "2024-12-31"),
            ("2023-03-01", "2024-02-29"),
            ("2020-10-01", "2021-03-31"),
            ("2022-01-01", "2022-12-31"),
            ("2024-02-29", "2025-02-27"),
            ("2023-06-02", "2024-06-01"),
        ]:
            begin = dt.date.fromisoformat(start)
            made = spec(
                period={"start": start, "end": end},
                operation="anomaly",
                baseline=BaselineSpec.trailing(10, begin).model_dump(),
            )
            assert not made.baseline_overlaps_query, (start, end)

    def test_explicit_may_overlap_and_says_so(self):
        named = spec(
            period={"start": "2010-06-01", "end": "2010-09-30"},
            operation="anomaly",
            baseline={"first_year": 2005, "last_year": 2014, "kind": "explicit"},
        )
        assert named.baseline_overlaps_query

    def test_the_minimum_length_is_inclusive(self):
        spec(
            operation="anomaly",
            baseline={
                "first_year": 2018,
                "last_year": 2018 + MIN_BASELINE_YEARS - 1,
                "kind": "trailing",
            },
        )
        with pytest.raises(SpecError, match="baseline_too_short"):
            spec(
                operation="anomaly",
                baseline={"first_year": 2019, "last_year": 2022, "kind": "trailing"},
            )

    def test_the_reference_window_matches_the_climatology_module(self):
        """Two copies of one fact, pinned together; the spec cannot import numpy."""
        climatology = pytest.importorskip("earth_agent.data.climatology")
        reference = climatology.DEFAULT_BASELINE
        assert (reference.first_year, reference.last_year) == DEFAULT_BASELINE_YEARS


# --- shifting a period into a baseline year --------------------------------------


class TestShiftPeriod:
    def test_a_season_keeps_its_calendar_window(self):
        moved = shift_period(Period(start=dt.date(2023, 6, 1), end=dt.date(2023, 9, 30)), 2010)
        assert (moved.start, moved.end) == (dt.date(2010, 6, 1), dt.date(2010, 9, 30))

    def test_a_cross_year_season_keeps_crossing(self):
        rabi = Period(start=dt.date(2020, 10, 1), end=dt.date(2021, 3, 31))
        moved = shift_period(rabi, 2010)
        assert (moved.start, moved.end) == (dt.date(2010, 10, 1), dt.date(2011, 3, 31))

    def test_leap_day_maps_to_28_february(self):
        february = Period(start=dt.date(2024, 2, 1), end=dt.date(2024, 2, 29))
        assert shift_period(february, 2023).end == dt.date(2023, 2, 28)
        assert shift_period(february, 2020).end == dt.date(2020, 2, 29)

    def test_baseline_periods_are_in_year_order(self):
        made = spec(
            operation="anomaly",
            baseline=BaselineSpec.trailing(10, dt.date(2023, 6, 1)).model_dump(),
        )
        windows = made.baseline_periods()
        assert [w.start.year for w in windows] == list(range(2013, 2023))
        assert all(w.n_days == 122 for w in windows)


# --- what a spec gives the engine --------------------------------------------------


class TestWhatTheEngineReads:
    def test_the_product_comes_from_the_registry(self):
        assert spec().product().short_name == "GPM_3IMERGDL"
        assert spec(run="final").product().short_name == "GPM_3IMERGDF"
        temp = spec(variable="temperature_max", operation="max")
        assert temp.product().short_name == "M2SDNXSLV"
        assert temp.product_variable().name == "T2MMAX"

    def test_fingerprint_is_stable_and_sensitive(self):
        a, b = spec(), spec()
        assert a.fingerprint() == b.fingerprint()
        assert spec(operation="mean").fingerprint() != a.fingerprint()
        assert spec(run="final").fingerprint() != a.fingerprint()

    def test_a_spec_is_immutable(self):
        made = spec()
        with pytest.raises(Exception, match="frozen"):
            made.operation = Operation.MEAN

    def test_defaults(self):
        made = spec()
        assert made.run is RunPolicy.DEFAULT
        assert made.baseline is None
        assert made.spec_version == 1
        assert made.variable is Variable.PRECIPITATION

    def test_a_copied_spec_cannot_skip_the_rules(self):
        """model_copy(update=...) bypasses validation; every entry point re-validates."""
        bad = spec().model_copy(
            update={"operation": Operation.TOTAL, "variable": Variable.TEMPERATURE_MEAN}
        )
        with pytest.raises(SpecError, match="operation_invalid_for_variable"):
            parse_spec(bad)

    def test_whitespace_is_stripped_so_one_request_has_one_fingerprint(self):
        assert (
            spec(region={"name": " Surat ", "type": "district"}).fingerprint()
            == spec().fingerprint()
        )

    def test_every_problem_is_reported_at_once(self):
        with pytest.raises(SpecError) as caught:
            spec(
                region={"name": "x", "type": "point"},
                period={"start": "1990-01-01", "end": "1990-01-31"},
                operation="anomaly",
            )
        assert set(caught.value.codes) == {
            "sub_grid_scale",
            "before_record_start",
            "baseline_required",
        }


# --- layering ---------------------------------------------------------------------


def _absolute(node: ast.ImportFrom, path: Path) -> str:
    """``from .x import y`` inside earth_agent/registry -> ``earth_agent.registry.x``."""
    if not node.level:
        return node.module or ""
    package = list(path.relative_to(REPO / "src").with_suffix("").parts[:-1])
    base = package[: len(package) - (node.level - 1)]
    return ".".join([*base, node.module] if node.module else base)


def _imports(path: Path, *, module_level_only: bool) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = tree.body if module_level_only else list(ast.walk(tree))
    names: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.ImportFrom):
            names.add(_absolute(node, path))
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


def _module_level_imports(path: Path) -> set[str]:
    return _imports(path, module_level_only=True)


def test_the_registry_does_not_import_the_agent_or_engine_at_module_level():
    """The registry sits below both. It used to import Variable from the agent layer."""
    for path in (REPO / "src" / "earth_agent" / "registry").glob("*.py"):
        imported = _module_level_imports(path)
        assert not any(
            name.startswith(("earth_agent.agent", "earth_agent.engine")) for name in imported
        ), path


def test_the_engine_never_imports_the_agent_layer_or_a_framework():
    """ADR 0010: the numeric path stays framework-free and independently testable."""
    for path in (REPO / "src" / "earth_agent" / "engine").rglob("*.py"):
        for module in _imports(path, module_level_only=False):
            if True:
                assert not module.startswith("earth_agent.agent"), (path, module)
                assert module.split(".")[0] not in {
                    "langgraph",
                    "langchain",
                    "langchain_core",
                    "httpx",
                }, (
                    path,
                    module,
                )


#: Modules this repo must never load outside earth_agent.agent, by either
#: route the two layering checks below cover: a real ``import``/``from``
#: statement (static), or the process actually having loaded one as a
#: transitive side effect of importing the engine/registry/data layers
#: (dynamic - see the runtime sweep). An AST scan alone cannot see a
#: dynamic import like ``importlib.import_module("langgraph")``; found by
#: adversarial review, which built exactly that bypass by hand and confirmed
#: both static checks passed anyway.
_FORBIDDEN_FRAMEWORK_ROOTS = {"langgraph", "langchain", "langchain_core"}


def _dynamic_import_calls(path: Path) -> set[str]:
    """String-literal targets of ``importlib.import_module``/``__import__``.

    Not a general taint analysis - a target built from a variable or string
    concatenation is invisible to this, same as any AST-only check. It exists
    to catch the specific, cheap bypass adversarial review demonstrated
    (``importlib.import_module("langgraph" + ".graph")`` is NOT caught by
    this either, by the way - string concatenation defeats it - which is
    exactly why :func:`test_no_module_outside_the_agent_layer_ever_loads_langgraph_at_runtime`
    is the real, load-bearing check and this one is a cheap first line only.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    targets: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = None
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "import_module":
            name = "import_module"
        if name not in ("__import__", "import_module"):
            continue
        if (
            node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            targets.add(node.args[0].value)
    return targets


def test_no_module_outside_the_agent_layer_imports_langgraph():
    """P3-09: LangGraph is confined to earth_agent.agent, the way a framework
    adopted "around" the numeric core (ADR 0010) must be. This is the same
    rule the test above checks for the engine specifically, widened to every
    other package - registry, data, and the top-level modules - now that a
    second framework dependency exists in the repo for the first time."""
    src = REPO / "src" / "earth_agent"
    for path in src.rglob("*.py"):
        if path.relative_to(src).parts[0] == "agent":
            continue
        for module in _imports(path, module_level_only=False):
            assert module.split(".")[0] not in _FORBIDDEN_FRAMEWORK_ROOTS, (path, module)
        for target in _dynamic_import_calls(path):
            assert target.split(".")[0] not in _FORBIDDEN_FRAMEWORK_ROOTS, (path, target)


def test_no_module_outside_the_agent_layer_ever_loads_langgraph_at_runtime():
    """The real check: actually import every module in engine/registry/data and
    the top-level package, and confirm none of them pulls langgraph/langchain
    in as a side effect - static AST scanning cannot see a dynamic import
    built from a non-literal string (string concatenation, a variable,
    ``getattr``...), so this is the check that cannot be evaded by
    construction, only by not importing the module at all (which the scan
    directly above still catches for a *named* file).

    Run in a fresh subprocess, deliberately: this test file's own suite
    already imports ``tests.test_orchestrate``, which imports ``langgraph``
    for its own, legitimate reason (testing the orchestration layer itself).
    Checking ``sys.modules`` in that same process would see langgraph there
    for a reason that has nothing to do with whether *this* sweep's imports
    caused it - found while writing this test, not by adversarial review:
    the first version of this check passed in isolation and failed inside
    the full suite, for exactly that cross-test contamination reason.
    """
    import subprocess
    import sys

    script = (
        "import importlib, pkgutil, sys\n"
        "import earth_agent, earth_agent.data, earth_agent.engine, earth_agent.registry\n"
        "for package in (earth_agent, earth_agent.engine, earth_agent.registry, earth_agent.data):\n"
        "    for _finder, name, _is_pkg in pkgutil.walk_packages(\n"
        "        package.__path__, prefix=f'{package.__name__}.'\n"
        "    ):\n"
        "        if name.split('.')[1:2] == ['agent']:\n"
        "            continue\n"
        "        importlib.import_module(name)\n"
        "print(','.join(sorted({m.split('.')[0] for m in sys.modules})))\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", script],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    loaded_roots = set(result.stdout.strip().split(","))
    assert not (loaded_roots & _FORBIDDEN_FRAMEWORK_ROOTS), (
        loaded_roots & _FORBIDDEN_FRAMEWORK_ROOTS
    )


def test_the_import_checker_sees_relative_imports():
    """A layering test that cannot see ``from ..agent import x`` checks nothing."""
    node = ast.parse("from ..agent.schema import Query").body[0]
    path = REPO / "src" / "earth_agent" / "registry" / "_loader.py"
    assert _absolute(node, path) == "earth_agent.agent.schema"


# --- the planner wire format, as fixed after review -------------------------------


class TestWireFormat:
    def make(self, **overrides):
        from earth_agent.agent.schema import Query

        base = {
            "variable": "precipitation",
            "region": "Latur",
            "region_type": "district",
            "start_date": "2024-06-01",
            "end_date": "2024-09-30",
            "operation": "anomaly",
            "baseline": "2014-2023",
        }
        return Query.model_validate(base | overrides)

    def test_an_out_of_range_year_comes_back_coded(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError, match=r"\[schema\]"):
            self.make(baseline="0999-2010")

    @pytest.mark.parametrize("raw", ["\u0662\u0660\u0661\u0664-2023", "2014-2023\n", "2014-2023 "])
    def test_only_the_canonical_string_is_accepted(self, raw):
        from pydantic import ValidationError

        with pytest.raises(ValidationError, match="not 'YYYY-YYYY'"):
            self.make(baseline=raw)

    def test_a_refusal_code_is_never_hidden_behind_a_planner_code(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError) as caught:
            self.make(
                region="Pune",
                start_date="1975-06-01",
                end_date="1975-09-30",
                baseline="1990-2000",
            )
        text = str(caught.value)
        assert "before_record_start" in text
        assert "baseline_after_query" in text
        assert "baseline_overlaps_query" not in text

    def test_an_overlapping_planner_baseline_is_still_refused(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError, match="baseline_overlaps_query"):
            self.make(baseline="2015-2024")
