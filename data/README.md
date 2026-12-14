# data/

Everything in this directory is **downloaded or generated, and none of it is committed**.
It is all reproducible from the code plus the product registry.

| Path | What | Where it comes from |
|---|---|---|
| `raw/` | NASA granules | `tools/verify_earthdata.py`, and the P1 ingestion job |
| `boundaries/` | District and state polygons | `LGD_Districts.parquet`, see [ADR 0006](../docs/decisions/0006-boundary-source-and-district-key.md) |
| `derived/` | Per-district daily statistics | The ingestion pipeline. Published as **release assets**, not committed |
| `*.log`, `*.json` | Benchmark run output | `tools/benchmark_planner.py` |

Results worth keeping — a benchmark number, a measured file size — are written up in
[`docs/research/`](../docs/research/) with their conditions recorded, rather than left as a raw log
whose provenance nobody can reconstruct later.

## Getting the data

```bash
# NASA granules: needs an Earthdata Login and a one-time DAAC authorisation.
# See docs/decisions/0004-earthdata-credentials.md
python tools/verify_earthdata.py

# District boundaries (~34 MB)
curl -sL --retry 5 -o data/boundaries/LGD_Districts.parquet \
  https://github.com/ramSeraph/indian_admin_boundaries/releases/download/districts/LGD_Districts.parquet
```

Use `curl`, not PowerShell's `Invoke-WebRequest` — the latter measured about 9 KB/s against curl's
~1 MB/s for the same file on the same connection.
