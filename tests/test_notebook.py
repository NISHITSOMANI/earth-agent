"""Notebook and script exporter (task P2-09).

Acceptance: "a test executes the exported notebook and matches the original
number exactly." That is :func:`test_executing_the_notebook_reproduces_the_phase_0_ground_truth`
below, against the real derived store, via ``nbclient`` - the same way a
person would actually open and rerun the file in Jupyter. Everything else
here is offline: notebook/script structure, determinism, and that a real
mismatch is reported honestly rather than hidden.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import subprocess
import sys

import pytest

from earth_agent.engine.analysis import AnalysisResult, Coverage, analyse
from earth_agent.engine.notebook import (
    NOTEBOOK_FORMAT_VERSION,
    build_cells,
    export_notebook,
    export_script,
    original_payload,
)
from earth_agent.engine.regions import ResolvedRegion
from earth_agent.engine.source import DailyRow, MemorySource
from earth_agent.engine.spec import Operation, QuerySpec, RegionType
from earth_agent.paths import REPO_ROOT

nbformat = pytest.importorskip("nbformat")

SURAT = "gujarat/surat"


def total_result():
    rows = [DailyRow(SURAT, __import__("datetime").date(2023, 6, 1), 10.0, 61, 61, 1.0, "V07B")]
    source = MemorySource(
        "GPM_3IMERGDL",
        "precipitation",
        rows=rows,
        provenance={"method": "test", "short_name": "GPM_3IMERGDL"},
    )
    return analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-06-01"},
        },
        source=source,
    )


def timeseries_result():
    import datetime as dt

    rows = [
        DailyRow(SURAT, dt.date(2023, 6, 1), 10.0, 61, 61, 1.0, "V07B"),
        DailyRow(SURAT, dt.date(2023, 6, 2), None, 61, 0, 0.0, ""),
    ]
    source = MemorySource("GPM_3IMERGDL", "precipitation", rows=rows, provenance={"method": "test"})
    return analyse(
        {
            "variable": "precipitation",
            "operation": "timeseries",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-06-02"},
        },
        source=source,
    )


# --- structure and validity ----------------------------------------------------------------


class TestNotebookStructure:
    def test_the_exported_notebook_is_valid_nbformat(self):
        text = export_notebook(total_result())
        nb = nbformat.reads(text, as_version=NOTEBOOK_FORMAT_VERSION[0])
        nbformat.validate(nb)  # raises on an invalid document; must not warn either

    def test_every_cell_has_a_stable_deterministic_id(self):
        nb = json.loads(export_notebook(total_result()))
        ids = [cell["id"] for cell in nb["cells"]]
        assert ids == sorted(set(ids), key=ids.index)  # all present, all unique
        assert all(isinstance(i, str) and i for i in ids)

    def test_code_cells_carry_no_stored_output_or_execution_count(self):
        """An exported notebook is unrun: nothing here should look like a stale result."""
        nb = json.loads(export_notebook(total_result()))
        for cell in nb["cells"]:
            if cell["cell_type"] == "code":
                assert cell["outputs"] == []
                assert cell["execution_count"] is None

    def test_exporting_the_same_result_twice_is_byte_identical(self):
        """No wall-clock timestamp, no random id: re-exporting the same answer must not churn."""
        result = total_result()
        assert export_notebook(result) == export_notebook(result)
        assert export_script(result) == export_script(result)

    def test_the_notebook_and_the_script_share_every_cells_content(self):
        """Built from one shared cell list (build_cells): neither can drift from the other."""
        result = total_result()
        nb = json.loads(export_notebook(result))
        script = export_script(result)
        for cell in nb["cells"]:
            if cell["cell_type"] == "code":
                # Every non-blank line of a code cell appears verbatim in the script.
                for line in "".join(cell["source"]).splitlines():
                    if line.strip():
                        assert line in script, line

    @pytest.mark.parametrize(
        "make_result",
        [total_result, timeseries_result],
        ids=["total", "timeseries-with-a-missing-day"],
    )
    def test_every_operation_shape_exports_without_error(self, make_result):
        result = make_result()
        nb_text = export_notebook(result)
        nbformat.validate(nbformat.reads(nb_text, as_version=NOTEBOOK_FORMAT_VERSION[0]))
        assert export_script(result)  # must not raise


def test_a_region_name_containing_triple_quotes_cannot_inject_code():
    """Found by review: embedding JSON in a hand-wrapped r'''{json}''' literal breaks the
    moment the JSON text itself contains '\\'\\'\\'' - which JSON escaping never touches, since
    it only escapes '\"' and backslashes, not single quotes. A region name carrying that
    sequence closed the raw string early and spliced the rest of the line in as live Python.
    Fixed by embedding every payload through repr(), which is correct for any string."""
    spec = QuerySpec(
        variable="precipitation",
        region={"name": "Surat'''; import os; os.system('calc')  #", "type": "district"},
        period={"start": dt.date(2023, 6, 1), "end": dt.date(2023, 6, 1)},
        operation="total",
    )
    region = ResolvedRegion(
        type=RegionType.DISTRICT, label=spec.region.name, state="Gujarat", district_ids=(SURAT,)
    )
    coverage = Coverage(
        n_days=1,
        n_days_with_data=1,
        missing_dates=(),
        partial_dates=(),
        min_weight_fraction=1.0,
        n_cells=61,
        n_districts=1,
        mean_weight_fraction=1.0,
    )
    result = AnalysisResult(
        spec=spec,
        region=region,
        product="GPM_3IMERGDL",
        collection_version="07",
        run="late",
        variable="precipitation",
        native_units="mm/day",
        operation=Operation.TOTAL,
        value=10.0,
        units="mm",
        when=None,
        series=((dt.date(2023, 6, 1), 10.0),),
        coverage=coverage,
        version_tokens=("V07B",),
        method="test",
        store_metadata={"method": "test"},
    )

    for cell in build_cells(result):
        if cell.kind != "code":
            continue
        tree = ast.parse(cell.source)  # raises SyntaxError if the string literal broke open
        # No node of the *code itself* - as opposed to the inside of a string constant,
        # which ast.Constant carries as inert text - may reference 'os' or 'system': if the
        # injection landed, `import os` and `os.system(...)` would appear as real statements.
        for node in ast.walk(tree):
            assert not (isinstance(node, ast.Name) and node.id == "os"), cell.source
            assert not (isinstance(node, ast.alias) and node.name == "os"), cell.source
            assert not (isinstance(node, ast.Attribute) and node.attr == "system"), cell.source


def test_a_non_finite_value_fails_export_loudly_instead_of_writing_invalid_json():
    """Found by review: json.dumps's default allow_nan=True would silently write the
    non-standard tokens NaN/Infinity, which RFC 8259 forbids even though Python's own
    reader tolerates them. export_notebook() takes any AnalysisResult, verified or not
    (engine.verify is what normally excludes a non-finite value), so this is an export-time
    bug to raise on, not something to write quietly."""
    import dataclasses

    result = total_result()
    bad = dataclasses.replace(result, value=float("nan"))
    with pytest.raises(ValueError, match="not JSON compliant"):
        export_notebook(bad)


def test_original_payload_carries_the_full_series_even_for_a_time_series():
    result = timeseries_result()
    payload = original_payload(result)
    assert payload["reported_value"] is None  # a time series has no single headline value
    assert payload["series"] == [["2023-06-01", 10.0], ["2023-06-02", None]]


# --- the script form runs standalone, against the real store --------------------------------


def _store_has(short_name: str, variable: str, year: int) -> bool:
    from earth_agent.data.store import fact_table_path

    return fact_table_path(short_name, variable, year).is_file()


real_imerg_2023 = pytest.mark.skipif(
    not _store_has("GPM_3IMERGDL", "precipitation", 2023), reason="needs the IMERG 2023 store"
)


@real_imerg_2023
def test_the_exported_script_runs_standalone_and_reproduces_the_number(tmp_path):
    pytest.importorskip("duckdb")
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-09-30"},
        }
    )
    script_path = tmp_path / "exported.py"
    script_path.write_text(export_script(result), encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    assert "Reproduced exactly: 1333.26 mm" in completed.stdout


# --- the acceptance criterion: a notebook is actually executed --------------------------------

nbclient = pytest.importorskip("nbclient")


def _run_notebook(nb_text: str):
    from nbclient import NotebookClient

    nb = nbformat.reads(nb_text, as_version=NOTEBOOK_FORMAT_VERSION[0])
    NotebookClient(
        nb, timeout=180, kernel_name="python3", resources={"metadata": {"path": str(REPO_ROOT)}}
    ).execute()
    return nb


def _cell_text(nb) -> str:
    return "".join(
        text
        for cell in nb.cells
        if cell.cell_type == "code"
        for out in cell.get("outputs", [])
        for text in (out.get("text", ""),)
    )


@real_imerg_2023
@pytest.mark.slow
def test_executing_the_notebook_reproduces_the_phase_0_ground_truth():
    """P0-05: Surat, 2023 monsoon, 1333.26 mm. Executed through nbclient, the same way a
    person opening this file in Jupyter and running every cell would see it."""
    pytest.importorskip("duckdb")
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-09-30"},
        }
    )
    assert result.reported_value == 1333.26  # the premise: this is the number being reproduced

    nb = _run_notebook(export_notebook(result))
    output = _cell_text(nb)
    assert "Reproduced exactly: 1333.26 mm" in output
    assert "DIFFERS" not in output


@real_imerg_2023
@pytest.mark.slow
def test_a_tampered_original_value_is_reported_as_a_difference_not_hidden():
    """The comparison is honest, not a check that only ever wants to pass (ADR 0021):
    if the embedded original does not match what the engine recomputes, the notebook
    must say DIFFERS, never silently print the new number as if nothing changed."""
    pytest.importorskip("duckdb")
    result = analyse(
        {
            "variable": "precipitation",
            "operation": "total",
            "region": {"name": "Surat", "type": "district"},
            "period": {"start": "2023-06-01", "end": "2023-09-30"},
        }
    )
    nb_text = export_notebook(result)
    # The embedded payload is itself JSON, re-escaped as a line inside the notebook's own
    # JSON, so the literal number (occurring exactly once) is the robust thing to target.
    assert nb_text.count("1333.26") == 1
    tampered = nb_text.replace("1333.26", "1.0")
    assert tampered != nb_text  # the premise: the replacement actually landed

    nb = _run_notebook(tampered)
    output = _cell_text(nb)
    assert "DIFFERS from the exported answer" in output
    assert "Reproduced exactly" not in output
