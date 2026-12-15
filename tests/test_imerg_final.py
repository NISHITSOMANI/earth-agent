"""IMERG Final: opt-in, separate, and never merged into Late (task P1-03).

The structural guarantee is that Final and Late are different CMR short names,
so every path that is keyed on short_name - the ingestion window, the ledger,
the derived store directory - separates them automatically rather than by a
rule someone has to remember to apply. These tests confirm that separation
holds end to end, not just that the registry says it should.
"""

from __future__ import annotations

import datetime as dt

import pytest

from earth_agent.data.ingest import granule_date_and_token, product_root
from earth_agent.data.store import fact_table_path, store_root
from earth_agent.registry import get_registry

IMERG_LATE = "GPM_3IMERGDL"
IMERG_FINAL = "GPM_3IMERGDF"


# --- the registry: opt-in, and serving nothing by default --------------------


def test_final_is_opt_in_and_serves_nothing_by_default():
    final = get_registry().get(IMERG_FINAL)
    assert final.opt_in is True
    assert final.serves == ()


def test_the_planner_can_never_select_final_as_a_default_source():
    registry = get_registry()
    assert registry.default_for("precipitation").short_name == IMERG_LATE
    alternatives = registry.alternatives_for("precipitation")
    assert [p.short_name for p in alternatives] == [IMERG_FINAL]


def test_final_refuses_any_period_after_its_own_end():
    final = get_registry().get(IMERG_FINAL)
    codes = {limitation.code for limitation in final.limitations_for(severity=None)}
    assert "imerg.final.record_ended" in codes
    assert "imerg.final.never_mixed_with_late" in codes


# --- ingestion: separate ledgers, separate month files, separate directories -


def test_late_and_final_ingest_to_different_directories():
    """The structural guarantee: different CMR short names, different roots.
    Nothing has to remember not to merge them - there is nowhere for them to
    collide."""
    late_root = product_root(IMERG_LATE)
    final_root = product_root(IMERG_FINAL)
    assert late_root != final_root
    assert IMERG_LATE in str(late_root)
    assert IMERG_FINAL in str(final_root)


def test_late_and_final_filenames_never_cross_match():
    """Pinned already in test_ingest.py; restated here because it is the
    specific mechanism that keeps a Final day from being filed into Late's
    ledger or vice versa."""
    late = get_registry().get(IMERG_LATE)
    final = get_registry().get(IMERG_FINAL)
    late_name = "3B-DAY-L.MS.MRG.3IMERG.20250930-S000000-E235959.V07B.nc4"
    final_name = "3B-DAY.MS.MRG.3IMERG.20250930-S000000-E235959.V07B.nc4"
    assert granule_date_and_token(late, late_name) is not None
    assert granule_date_and_token(final, late_name) is None
    assert granule_date_and_token(final, final_name) is not None
    assert granule_date_and_token(late, final_name) is None


def test_the_derived_store_paths_never_collide():
    """fact_table_path is keyed on short_name before variable before year, so
    GPM_3IMERGDL/precipitation/precipitation_2025.parquet and
    GPM_3IMERGDF/precipitation/precipitation_2025.parquet are different files
    on disk even though every other path component matches."""
    year = 2025
    late_path = fact_table_path(IMERG_LATE, "precipitation", year)
    final_path = fact_table_path(IMERG_FINAL, "precipitation", year)
    assert late_path != final_path
    assert late_path.parent.parent.name == IMERG_LATE
    assert final_path.parent.parent.name == IMERG_FINAL
    # Everything after the short name is identical by construction - that is
    # the point: the separation is the directory, not a naming convention
    # someone could get wrong further down.
    assert late_path.relative_to(store_root() / IMERG_LATE) == final_path.relative_to(
        store_root() / IMERG_FINAL
    )


# --- the end-to-end ingest, when a Final month has actually been pulled ------


def final_month_is_ingested() -> bool:
    ledger_path = product_root(IMERG_FINAL) / "ledger.jsonl"
    return ledger_path.is_file() and ledger_path.stat().st_size > 0


ingested = pytest.mark.skipif(
    not final_month_is_ingested(),
    reason="needs a real Final ingest; run tools/ingest.py --product GPM_3IMERGDF --start ... --end ...",
)


@ingested
@pytest.mark.slow
def test_a_real_final_ingest_lands_only_in_the_final_ledger():
    from earth_agent.data.ingest import Ledger

    final_ledger = Ledger(product_root(IMERG_FINAL) / "ledger.jsonl").read()
    assert final_ledger, "expected at least one ingested Final day"

    late_ledger_path = product_root(IMERG_LATE) / "ledger.jsonl"
    if late_ledger_path.is_file():
        from earth_agent.data.ingest import Ledger as LateLedger

        late_ledger = LateLedger(late_ledger_path).read()
        # The two ledgers may legitimately share a DATE (both products can
        # describe 2025-09-15), but never the same RECORD: Final's granule_id
        # never carries the Late-only "-L" filename infix, and vice versa.
        for date, record in final_ledger.items():
            if date in late_ledger:
                assert "3B-DAY-L" not in record.granule_id
                assert late_ledger[date].granule_id != record.granule_id


@ingested
@pytest.mark.slow
def test_a_real_final_ingest_carries_the_final_run_and_research_tier():
    import xarray as xr

    month_files = sorted(product_root(IMERG_FINAL).rglob("*.nc4"))
    assert month_files, "expected at least one ingested Final month file"
    dataset = xr.open_dataset(month_files[0], engine="h5netcdf", decode_timedelta=False)
    try:
        assert dataset.attrs["run"] == "final"
        assert dataset.attrs["quality_tier"] == "research"
        assert dataset.attrs["doi"] == "10.5067/GPM/IMERGDF/DAY/07"
    finally:
        dataset.close()


@ingested
@pytest.mark.slow
def test_final_cannot_be_ingested_past_its_own_record_end():
    """ingest_months clamps to the product's declared record automatically;
    asking for a range that extends past 2025-09-30 must not silently pull
    nothing-shaped-like-an-error past the end."""
    from earth_agent.data.ingest import _expected_days

    final = get_registry().get(IMERG_FINAL)
    beyond = _expected_days(final, 2025, 10, dt.date(2026, 12, 15))
    assert beyond == [], "October 2025 does not exist for Final; it ended 2025-09-30"
