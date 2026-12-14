# 2. Target Python 3.12

- **Status:** Accepted
- **Date:** 2026-12-14
- **Phase:** P0-11

## Context

The development machine has three Python installations on or near the PATH:

| Interpreter | Version | Location |
|---|---|---|
| Default `python` | 3.11.9 | `AppData/Local/Programs/Python/Python311` |
| Anaconda | 3.12.7 | `~/anaconda3` |
| A stale `Python313` PATH entry | — | directory does not exist |

The competitive-landscape research states that `earthaccess` — the library this
project depends on to search and stream NASA data — now requires Python 3.12 as a
minimum. If true, the default interpreter cannot run the data layer at all. The
exact minimum is being verified in P0-06; this decision does not depend on the
answer, because 3.12 satisfies the requirement either way.

## Decision

Target **Python 3.12**. Development uses a virtual environment created from the
Anaconda 3.12.7 interpreter; CI pins `python-version: "3.12"`. `pyproject.toml`
declares `requires-python = ">=3.12"` so an accidental 3.11 install fails fast with
a clear message instead of failing later inside a NASA data call.

The stale `Python313` PATH entry should be removed from the user environment; it
makes `python3.13` appear available when it is not.

## Alternatives considered

- **Python 3.11 (the default interpreter).** Rejected: likely incompatible with
  `earthaccess`, and the whole data layer depends on it.
- **Python 3.13.** Rejected for now: the scientific stack (`xarray`, `rioxarray`,
  `h5py`, GDAL-adjacent wheels) lags on the newest release, and this project cannot
  afford to debug wheel availability on a laptop.

## Confirmed in practice (2026-12-14)

`pip install earthaccess` resolved to **earthaccess 1.0.0**, whose metadata requires `>=3.12`. The
machine's default interpreter (3.11.9) cannot install it at all, so this was not a precaution — it was
load-bearing. The scientific stack installed cleanly on Anaconda's 3.12.7: `xarray 2026.12.0`,
`numpy 2.5.5`, `h5netcdf 1.8.3`, `h5py 3.16.0`, `pyarrow`, `shapely`.

Note the project's own quick-start docs still say "Python 3.8 or higher". That text is stale; the PyPI
metadata is authoritative.

## Consequences

- The virtual environment must be created explicitly from the Anaconda interpreter,
  not from whatever `python` resolves to. The README documents the exact command.
- CI and local development agree on 3.12, so "works on my machine" failures are less
  likely.
