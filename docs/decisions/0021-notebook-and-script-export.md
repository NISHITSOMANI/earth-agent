# 21. Notebook and script export: re-run the same code, check honestly, never reimplement

- **Status:** Accepted
- **Date:** 2026-12-16
- **Phase:** P2-09
- **Builds on:** [ADR 0003](0003-llm-plans-code-computes.md), [ADR 0018](0018-analysis-and-anomaly-engine.md)
- **Evidence:** `tests/test_notebook.py::test_executing_the_notebook_reproduces_the_phase_0_ground_truth`

## Context

ADR 0003 promised a re-runnable notebook as part of the tool-based architecture's whole case: a
user does not have to trust the product, because they can rerun the computation themselves. P2-09
builds that promise, and two decisions shaped it before any template was written.

**What does the exported code actually do — call the engine, or reimplement it?** A notebook that
read Parquet and summed columns by hand would *look* more transparent, showing raw arithmetic
instead of a function call. It would also be a second implementation of the same computation,
exactly the "two copies of one fact" failure ADR 0018 already named and fixed once for the
climatology-baseline constant — except here the two copies would be the entire engine.

**What happens when the rerun disagrees with the original answer?** It can, legitimately: the
store gets rebuilt, a provisional Late-run period is superseded by Final data, a bug gets fixed.
ADR 0010's whole revision model treats a stored answer going stale as an expected event with its
own process, not an error.

## Decision

### The exported code calls the same engine functions the product itself calls

`parse_spec`, `analyse`, `verify`, `build_provenance` — the identical four calls, against whatever
derived store is present when the file is run. Not a reimplementation: a rerun of the product's
own vetted, tested path. `engine.notebook` needs no scientific-stack dependency to *produce* this
code — it is a list of markdown and Python-source strings (`build_cells`), serialised by hand into
either form.

### One shared cell list produces both the notebook and the script

`export_notebook` and `export_script` both call `build_cells(result)` and render its output —
`.ipynb` JSON for one, the Jupytext/VS Code "percent" format (`# %%` cell markers) for the other.
Neither can show different code for the same answer, because there is only one source of the code.
The percent format means the "script" half of the task name is not a separate, simpler artifact: it
is the identical content, runnable with `python exported.py` or opened as cells in VS Code.

### The comparison at the end is honest, not a check built to always pass

The original answer's headline value *and* full daily series are embedded at export time
(`original_payload`) and compared, on rerun, against what the engine computes fresh. A match prints
"Reproduced exactly." A mismatch prints both numbers and says plainly that the store may have
changed since export — it does not raise, and it does not silently show the new number as if it had
always been the one exported. A hard `assert` would be the wrong failure mode here: it would turn
an expected, documented event (ADR 0010's revision model) into a crash, and would be the one place
in this codebase where "the data changed" is treated as a bug rather than as the thing the freshness
and revision machinery (P1-09, P1-10) exists to track.

### Cell content is fully deterministic

No `datetime.now()`, no random id. Every notebook cell gets a stable id (`cell-00`, `cell-01`, …)
instead of nbformat's usual UUID default, so exporting the same answer twice produces byte-identical
output — useful for diffing exported notebooks in version control, and required for the exporter to
be testable at all without re-deriving "what should this byte-for-byte equal" on every run.

### Executing a notebook is a test-time and user-time concern, not a runtime one

`nbformat` is used to *write* the `.ipynb` JSON structure by hand — the format is a public
specification, not a reason to depend on the library that happens to also read it. `nbformat`,
`nbclient` and `ipykernel` are declared only in the `dev` optional-dependency group, next to
`pytest`: they are needed to *verify* an exported notebook actually runs, never to produce one. The
product's own runtime carries none of them.

## Alternatives considered

- **Reimplement the computation inline in the notebook (read Parquet, sum by hand).** Rejected: a
  second implementation of the engine is a second place to be wrong, and a notebook disagreeing
  with the product it was exported from would be the single worst failure mode this feature could
  have — the one artifact explicitly built to be checked is the one that silently drifted.
- **Hard-assert the reproduction and let a stale answer raise.** Rejected: conflates "the data
  changed, as designed" with "this is broken." A reader rerunning a six-month-old notebook after a
  provisional-to-final upgrade should see an honest note, not a stack trace.
- **Depend on `nbformat` at export time, not just at test time.** Rejected: the `.ipynb` structure
  this module writes is small and stable (four top-level keys, a handful of per-cell fields); adding
  a dependency to the product's runtime to avoid writing that JSON by hand did not pay for itself,
  and keeps `engine.notebook` as dependency-free as the rest of `earth_agent.engine`.

## Found before and during adversarial review, fixed before commit

- **Embedding JSON inside a hand-wrapped `r'''{json}'''` literal is not safe for arbitrary string
  content, and the exporter embeds a region name.** JSON escaping never touches a single quote, only
  `"` and backslashes — so a region name containing the literal sequence `'''` closes the raw string
  early, and whatever text follows on that logical line becomes live Python. Caught while writing the
  review brief, before the review itself ran: a region name of
  `Surat'''; import os; os.system('calc')  #` produced a generated cell whose source was no longer
  the intended two statements. Fixed by embedding every JSON payload through `repr()` instead of a
  hand-rolled quote wrap — `repr` is what Python itself uses to answer "how do I write this string so
  reading it back gives the same string," correct for every character, not only the ones a human
  happened to think to escape. A regression test constructs exactly that adversarial region name and
  asserts every exported code cell still parses to only its intended statements.
- **`json.dumps`'s default (`allow_nan=True`) would silently write `NaN`/`Infinity`, which RFC 8259
  forbids even though Python's own reader tolerates them.** `export_notebook` accepts any
  `AnalysisResult`, verified or not — `engine.verify` is what normally excludes a non-finite value,
  but the exporter does not require it to have run. Found by adversarial review. Fixed with
  `allow_nan=False`, so a non-finite value reaching export now fails loudly, at export time, rather
  than producing a payload only this one JSON reader can parse back correctly.

## Consequences

- The acceptance criterion is met literally: `tests/test_notebook.py` executes the exported
  notebook through `nbclient` — the same mechanism Jupyter itself uses — against the real derived
  store, and asserts the output names the exact P0-05 ground truth, 1333.26 mm.
- A test tampering with the embedded original value and re-executing confirms the honesty property
  directly: the notebook reports `DIFFERS`, not a silently substituted new number.
- `export_script`'s percent-format output is importable as a module and runnable as a script
  (`python exported.py`) with no Jupyter installed at all — useful for a CI job or a reviewer who
  wants the number without a kernel.
