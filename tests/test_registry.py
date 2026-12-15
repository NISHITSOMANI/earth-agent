"""The product registry: the facts every answer rests on.

These tests do two different jobs and it is worth keeping them apart.

The first half pins **the facts themselves** - that IMERG Late starts in 1998,
that Final stopped on 2025-09-30, that the version token flips on 2026-03-03,
that MERRA-2's fill value is 1e15 and not -9999.9. Each of those was measured
against CMR or against a downloaded granule, and each would be invisible if it
silently changed. If one of these fails, the world changed, and the right
response is to re-measure and update the ADR, not to adjust the test.

The second half pins **the schema's own guards** - that a product cannot be
opt-in and a default at the same time, that version tokens must tile the record
with no gap or overlap, that an access pattern must parse its own example. Those
are the checks that stop a future product file from being wrong in a way nobody
notices until a number is wrong.
"""

from __future__ import annotations

import datetime as dt

import pytest
import yaml

from earth_agent.agent.schema import Variable
from earth_agent.registry import (
    Product,
    RegistryError,
    Severity,
    get_registry,
    load_registry,
)

IMERG_LATE = "GPM_3IMERGDL"
IMERG_FINAL = "GPM_3IMERGDF"
MERRA2 = "M2SDNXSLV"


@pytest.fixture(scope="module")
def registry():
    return load_registry()


@pytest.fixture(scope="module")
def late(registry) -> Product:
    return registry.get(IMERG_LATE)


@pytest.fixture(scope="module")
def final(registry) -> Product:
    return registry.get(IMERG_FINAL)


@pytest.fixture(scope="module")
def merra2(registry) -> Product:
    return registry.get(MERRA2)


# --- the registry loads and holds what we think it holds --------------------


def test_registry_loads_every_product(registry):
    assert set(registry.short_names) == {IMERG_LATE, IMERG_FINAL, MERRA2}


def test_registry_is_cached():
    assert get_registry() is get_registry()


def test_every_query_variable_has_exactly_one_default_source(registry):
    """A planner that can emit a variable nothing serves produces a confusing
    refusal rather than an honest one."""
    for variable in Variable:
        product = registry.default_for(variable)
        assert variable.value in product.serves


def test_rainfall_defaults_to_late_not_final(registry):
    """ADR 0005. Final stopped 440+ days ago; defaulting to it would make the
    product look as though it had no recent data at all."""
    assert registry.default_for(Variable.PRECIPITATION).short_name == IMERG_LATE


def test_final_is_offered_only_as_an_alternative(registry):
    alternatives = registry.alternatives_for(Variable.PRECIPITATION)
    assert [p.short_name for p in alternatives] == [IMERG_FINAL]
    assert registry.get(IMERG_FINAL).opt_in is True
    assert registry.get(IMERG_FINAL).serves == ()


def test_temperature_comes_from_the_daily_statistics_collection(registry):
    """M2SDNXSLV, not M2T1NXSLV: 249x smaller and the right shape."""
    for variable in (
        Variable.TEMPERATURE_MEAN,
        Variable.TEMPERATURE_MAX,
        Variable.TEMPERATURE_MIN,
    ):
        assert registry.default_for(variable).short_name == MERRA2


# --- the measured facts ------------------------------------------------------


def test_imerg_late_record_starts_in_1998_and_is_still_running(late):
    assert late.record.start == dt.date(1998, 1, 1)
    assert late.record.end is None
    assert late.record.ends_at_present is True


def test_imerg_final_stopped_on_2025_09_30(final):
    """The single most important finding of Phase 0."""
    assert final.record.end == dt.date(2025, 9, 30)
    assert final.record.ends_at_present is False
    assert final.status.value == "complete"
    assert not final.record.covers(dt.date(2025, 10, 1))


def test_merra2_record_starts_eighteen_years_before_imerg(late, merra2):
    """A 30-year temperature climatology is legitimate; a 30-year rainfall
    climatology does not exist. The asymmetry is the point."""
    assert merra2.record.start == dt.date(1980, 1, 1)
    assert merra2.record.start.year == late.record.start.year - 18


def test_the_imerg_late_version_token_flips_on_2026_03_03(late):
    """The CMR collection version is '07' on both sides of this date, so citing
    it alone does not identify the bytes that produced a number."""
    assert late.token_for(dt.date(2026, 3, 2)) == "V07B"
    assert late.token_for(dt.date(2026, 3, 3)) == "V07C"
    assert late.token_for(dt.date(1998, 1, 1)) == "V07B"
    assert late.token_for(dt.date(2026, 12, 13)) == "V07C"


def test_tokens_outside_the_record_resolve_to_nothing(late):
    assert late.token_for(dt.date(1997, 12, 31)) is None


def test_the_whole_imerg_final_record_is_one_token(final):
    assert {t.token for t in final.version_tokens} == {"V07B"}
    assert final.token_for(dt.date(2025, 9, 30)) == "V07B"
    assert final.token_for(dt.date(2025, 10, 1)) is None


def test_merra2_has_a_401_block_inside_the_400_era(merra2):
    """Four months reprocessed under a separate stream number, sitting inside
    what is otherwise MERRA2_400. Found by binary search over CMR, 2026-12-15."""
    assert merra2.token_for(dt.date(2021, 5, 31)) == "MERRA2_400"
    assert merra2.token_for(dt.date(2021, 6, 1)) == "MERRA2_401"
    assert merra2.token_for(dt.date(2021, 9, 30)) == "MERRA2_401"
    assert merra2.token_for(dt.date(2021, 10, 1)) == "MERRA2_400"


def test_merra2_stream_boundaries_fall_on_new_year(merra2):
    for last, first in [
        (dt.date(1991, 12, 31), "MERRA2_100"),
        (dt.date(2000, 12, 31), "MERRA2_200"),
        (dt.date(2010, 12, 31), "MERRA2_300"),
    ]:
        assert merra2.token_for(last) == first
        assert merra2.token_for(last + dt.timedelta(days=1)) != first


def test_fill_values_differ_between_products(late, merra2):
    """A shared fill-value constant would be a bug waiting to happen: IMERG uses
    -9999.9 and MERRA-2 uses 1e15."""
    assert late.variable("precipitation").fill_value == pytest.approx(-9999.9)
    assert merra2.variable("T2MMEAN").fill_value == pytest.approx(1e15)


def test_dimension_order_differs_between_products(late, merra2):
    """IMERG stores (time, lon, lat); MERRA-2 stores (time, lat, lon). Reading
    one as the other transposes India onto the Pacific without raising."""
    assert late.grid.dim_order == ("time", "lon", "lat")
    assert merra2.grid.dim_order == ("time", "lat", "lon")


def test_grids_match_what_the_granules_actually_contain(late, merra2):
    assert (late.grid.n_lat, late.grid.n_lon) == (1800, 3600)
    assert (late.grid.resolution_lat_deg, late.grid.resolution_lon_deg) == (0.1, 0.1)
    assert (merra2.grid.n_lat, merra2.grid.n_lon) == (361, 576)
    assert (merra2.grid.resolution_lat_deg, merra2.grid.resolution_lon_deg) == (0.5, 0.625)


def test_units_are_native_and_display_units_are_separate(late, merra2):
    rain = late.variable_for("precipitation")
    assert (rain.units, rain.display_units) == ("mm/day", "mm")
    temp = merra2.variable_for("temperature_mean")
    assert (temp.units, temp.display_units) == ("K", "degC")


def test_rainfall_sums_over_time_and_temperature_does_not(late, merra2):
    """Getting this backwards produces a number wrong by a factor of the number
    of days in the period."""
    assert late.variable_for("precipitation").aggregation.value == "sum"
    assert merra2.variable_for("temperature_mean").aggregation.value == "mean"
    assert merra2.variable_for("temperature_max").aggregation.value == "max"
    assert merra2.variable_for("temperature_min").aggregation.value == "min"


def test_every_product_uses_the_utc_day_convention(registry):
    for product in registry:
        assert product.time_convention.value == "utc_day"


def test_granule_counts_imply_a_gapless_daily_record(registry):
    """RecordSpan validates this at load time for a closed record. For an open
    one it cannot, so it is checked here against the day the count was taken."""
    for product in registry:
        if product.record.granule_count is None or product.record.counted_on is None:
            continue
        if product.record.end is not None:
            continue
        span = (product.record.counted_on - product.record.start).days + 1
        shortfall = span - product.record.granule_count
        assert 0 <= shortfall <= 60, (
            f"{product.short_name}: {product.record.granule_count} granules over a "
            f"{span}-day span implies {shortfall} missing days, which is not a latency gap"
        )


# --- limitations and the refusal contract ------------------------------------


def test_every_product_refuses_sub_grid_requests(registry):
    """The median Indian district is about one MERRA-2 cell, so a point request
    is never honestly answerable from any of these products."""
    for product in registry:
        refusals = {
            limitation.code for limitation in product.limitations_for(severity=Severity.REFUSE)
        }
        assert any("sub_grid_scale" in code for code in refusals), (
            f"{product.short_name} does not refuse sub-grid requests"
        )


def test_every_product_carries_the_utc_day_caveat(registry):
    for product in registry:
        caveats = product.limitations_for(severity=Severity.CAVEAT)
        assert any("utc_day" in limitation.code for limitation in caveats), (
            f"{product.short_name} has no UTC-day caveat; every Indian answer needs one"
        )


def test_late_run_declares_that_it_is_not_gauge_calibrated(late):
    codes = {limitation.code for limitation in late.limitations_for(severity=Severity.CAVEAT)}
    assert "imerg.late.not_gauge_calibrated" in codes


def test_final_refuses_both_recent_dates_and_mixing_runs(final):
    codes = {limitation.code for limitation in final.limitations_for(severity=Severity.REFUSE)}
    assert "imerg.final.record_ended" in codes
    assert "imerg.final.never_mixed_with_late" in codes


def test_merra2_declares_that_a_district_is_about_one_cell(merra2):
    codes = {limitation.code for limitation in merra2.limitations_for(severity=Severity.CAVEAT)}
    assert "merra2.coarse_grid_vs_district" in codes
    # A district roughly 0.5 x 0.5 degrees - near the Indian median - lands on
    # about one cell. This is the arithmetic behind the caveat, not a restatement.
    assert merra2.grid.approx_cells_over(0.5, 0.5) < 1.5


def test_limitations_can_be_filtered_by_variable(merra2):
    """The UTC-day extrema caveat applies to the max and min, not to the mean:
    for extrema the convention changes the quantity, not just its window."""
    codes_for_max = {limitation.code for limitation in merra2.limitations_for("T2MMAX")}
    codes_for_mean = {limitation.code for limitation in merra2.limitations_for("T2MMEAN")}
    assert "merra2.utc_day_extrema" in codes_for_max
    assert "merra2.utc_day_extrema" not in codes_for_mean


def test_a_limitation_can_be_found_by_its_code(registry):
    short_name, limitation = registry.find_limitation("imerg.final.record_ended")
    assert short_name == IMERG_FINAL
    assert limitation.severity is Severity.REFUSE
    with pytest.raises(KeyError):
        registry.find_limitation("no.such.code")


def test_limitation_codes_are_globally_unique(registry):
    codes = [limitation.code for product in registry for limitation in product.limitations]
    assert len(codes) == len(set(codes))


# --- latency and freshness ---------------------------------------------------


def test_the_resolver_reads_latency(registry):
    """Named in the P1-01 acceptance criterion."""
    assert registry.latency(IMERG_LATE).nominal_hours == 14
    assert registry.latency(IMERG_LATE).alert_after_hours == 72
    assert registry.latency(MERRA2).measured_lag_days == 14


def test_a_frozen_collection_never_triggers_a_freshness_alert(registry):
    """IMERG Final has not produced a granule in over a year. That is correct
    behaviour for it, so its expected latest day is its last day, forever."""
    far_future = dt.datetime(2030, 1, 1, tzinfo=dt.UTC)
    assert registry.expected_latest_day(IMERG_FINAL, far_future) == dt.date(2025, 9, 30)


def test_expected_latest_day_tracks_the_clock_for_a_live_collection(registry):
    now = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.UTC)
    assert registry.expected_latest_day(IMERG_LATE, now) == dt.date(2026, 12, 14)
    # MERRA-2's 14-day nominal lag puts its expected newest day a fortnight back.
    assert registry.expected_latest_day(MERRA2, now) == dt.date(2026, 12, 1)


# --- the schema's own guards -------------------------------------------------


def _product_dict(path_name: str) -> dict:
    from earth_agent.config import get_settings

    return yaml.safe_load((get_settings().registry_dir / path_name).read_text(encoding="utf-8"))


def test_a_product_cannot_be_opt_in_and_a_default(tmp_path):
    raw = _product_dict("gpm_3imergdf.yaml")
    raw["serves"] = ["precipitation"]
    with pytest.raises(ValueError, match="opt-in"):
        Product.model_validate(raw)


def test_version_tokens_must_tile_the_record(tmp_path):
    raw = _product_dict("gpm_3imergdl.yaml")
    raw["version_tokens"][0]["last_date"] = dt.date(2026, 2, 1)  # leaves a gap
    with pytest.raises(ValueError, match="gap in token coverage"):
        Product.model_validate(raw)


def test_version_tokens_must_not_overlap():
    raw = _product_dict("gpm_3imergdl.yaml")
    raw["version_tokens"][1]["first_date"] = dt.date(2026, 1, 1)  # overlaps V07B
    with pytest.raises(ValueError, match="overlap"):
        Product.model_validate(raw)


def test_the_first_token_must_start_where_the_record_starts():
    raw = _product_dict("gpm_3imergdl.yaml")
    raw["record"]["start"] = dt.date(1997, 1, 1)
    with pytest.raises(ValueError, match="no token"):
        Product.model_validate(raw)


def test_an_access_pattern_must_parse_its_own_example():
    """A pattern that cannot read its own example silently skips every granule
    at ingest time, and an ingestion that finds nothing looks like a quiet day."""
    raw = _product_dict("gpm_3imergdl.yaml")
    raw["access"]["granule_id_example"] = "something-else.nc4"
    with pytest.raises(ValueError, match="does not match"):
        Product.model_validate(raw)


def test_a_freshness_alert_looser_than_normal_operation_is_rejected():
    raw = _product_dict("gpm_3imergdl.yaml")
    raw["latency"]["alert_after_hours"] = 10  # tighter than the 14 h nominal
    with pytest.raises(ValueError, match="alert_after_hours"):
        Product.model_validate(raw)


def test_a_complete_collection_cannot_claim_to_be_current():
    raw = _product_dict("gpm_3imergdf.yaml")
    raw["record"]["ends_at_present"] = True
    with pytest.raises(ValueError, match=r"end date does not end at present|COMPLETE"):
        Product.model_validate(raw)


def test_a_granule_count_that_contradicts_the_record_is_rejected():
    raw = _product_dict("gpm_3imergdf.yaml")
    raw["record"]["granule_count"] = 9000
    with pytest.raises(ValueError, match="does not match"):
        Product.model_validate(raw)


def test_a_limitation_targeting_an_unknown_variable_is_rejected():
    raw = _product_dict("m2sdnxslv.yaml")
    raw["limitations"][0]["applies_to"] = ["T2MAVG"]
    with pytest.raises(ValueError, match="unknown variables"):
        Product.model_validate(raw)


def test_two_products_cannot_both_be_the_default(tmp_path):
    for name in ("gpm_3imergdl.yaml", "m2sdnxslv.yaml"):
        (tmp_path / name).write_text(
            yaml.safe_dump(_product_dict(name), sort_keys=False), encoding="utf-8"
        )
    clash = _product_dict("gpm_3imergdf.yaml")
    clash["opt_in"] = False
    clash["serves"] = ["precipitation"]
    (tmp_path / "gpm_3imergdf.yaml").write_text(
        yaml.safe_dump(clash, sort_keys=False), encoding="utf-8"
    )
    with pytest.raises(RegistryError, match="claimed as a default"):
        load_registry(tmp_path)


def test_a_query_variable_with_no_product_is_rejected(tmp_path):
    (tmp_path / "gpm_3imergdl.yaml").write_text(
        yaml.safe_dump(_product_dict("gpm_3imergdl.yaml"), sort_keys=False), encoding="utf-8"
    )
    with pytest.raises(RegistryError, match="no product serves"):
        load_registry(tmp_path)


def test_a_file_named_after_the_wrong_product_is_rejected(tmp_path):
    (tmp_path / "imerg.yaml").write_text(
        yaml.safe_dump(_product_dict("gpm_3imergdl.yaml"), sort_keys=False), encoding="utf-8"
    )
    with pytest.raises(RegistryError, match="named after its short name"):
        load_registry(tmp_path)


def test_an_empty_registry_directory_is_rejected(tmp_path):
    with pytest.raises(RegistryError, match="no product files"):
        load_registry(tmp_path)
