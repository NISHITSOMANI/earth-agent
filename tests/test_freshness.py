"""Freshness and revision detection: the two ways a store can be wrong by drifting.

Freshness asks whether new data has arrived. A product that stops producing
looks exactly like a product nobody is asking about - which is how IMERG Final
went unnoticed for 440 days - so every status transition here is exercised
deliberately rather than trusted to "probably work".

Revision asks whether data already held has changed underneath us. NASA
reprocesses, and a day whose granule now carries a different version token than
the one ingested is a day whose number may be different, silently, unless
something checks.
"""

from __future__ import annotations

import datetime as dt

import pytest

from earth_agent.data.freshness import (
    FreshnessReport,
    Status,
    assess_freshness,
    detect_revisions,
    freshness_path,
    read_freshness,
    write_freshness,
)
from earth_agent.registry import get_registry


@pytest.fixture(scope="module")
def late():
    return get_registry().get("GPM_3IMERGDL")


@pytest.fixture(scope="module")
def final():
    return get_registry().get("GPM_3IMERGDF")


def ledger_for(days: list[dt.date], token: str = "V07C") -> dict:
    """A minimal fake ledger: only .version_token is read by these functions."""

    class _Row:
        def __init__(self, token: str) -> None:
            self.version_token = token

    return {day.isoformat(): _Row(token) for day in days}


def consecutive_days(last: dt.date, count: int) -> list[dt.date]:
    return [last - dt.timedelta(days=offset) for offset in range(count - 1, -1, -1)]


# --- freshness: the live-collection cases -------------------------------------


def test_up_to_date_is_current(late):
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    ledger = ledger_for(consecutive_days(dt.date(2026, 12, 14), 30))
    report = assess_freshness(late, ledger, now)
    assert report.status is Status.CURRENT
    assert not report.alerting


def test_a_day_or_two_behind_is_lagging_not_stale(late):
    """IMERG Late's nominal latency is 14 hours; its alert threshold is 72. A gap
    inside that window is normal operation, not an incident."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    ledger = ledger_for(consecutive_days(dt.date(2026, 12, 13), 30))
    report = assess_freshness(late, ledger, now)
    assert report.status is Status.LAGGING
    assert not report.alerting
    assert report.lag_days == 1


def test_well_past_the_alert_threshold_is_stale(late):
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    ledger = ledger_for(consecutive_days(dt.date(2026, 12, 5), 30))
    report = assess_freshness(late, ledger, now)
    assert report.status is Status.STALE
    assert report.alerting


def test_nothing_ingested_is_unknown_not_current(late):
    """An empty store is not "up to date with nothing to report". It is the
    store having nothing to answer with."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    report = assess_freshness(late, {}, now)
    assert report.status is Status.UNKNOWN
    assert report.alerting
    assert "nothing ingested" in report.message


def test_an_unreachable_cmr_is_unknown_not_a_pass(late):
    """The failure-open bug Phase 0 found in its battery guard, in a different
    module: a probe that cannot measure must not report success."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    ledger = ledger_for(consecutive_days(dt.date(2026, 12, 14), 30))
    report = assess_freshness(late, ledger, now, cmr_reachable=False)
    assert report.status is Status.UNKNOWN
    assert report.alerting
    assert "not a pass" in report.message


def test_gaps_inside_the_record_demote_current_to_lagging(late):
    """A day missing from the middle of the record is not caught by "how far
    behind is the newest day", so it needs its own check."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    days = consecutive_days(dt.date(2026, 12, 14), 30)
    del days[10]  # a hole in the middle
    report = assess_freshness(late, ledger_for(days), now)
    assert report.gaps == 1
    assert report.status is not Status.CURRENT


def test_cmr_availability_overrides_the_latency_estimate(late):
    """A product running ahead of its documented latency should read as current,
    not as suspiciously early."""
    now = dt.datetime(2026, 12, 15, 1, 0, tzinfo=dt.UTC)  # just past midnight UTC
    ledger = ledger_for(consecutive_days(dt.date(2026, 12, 14), 10))
    # The naive latency estimate would expect 2026-12-14 at this hour, but CMR
    # says 2026-12-14 is in fact the newest - so this must read as current.
    report = assess_freshness(late, ledger, now, available_latest=dt.date(2026, 12, 14))
    assert report.status is Status.CURRENT


# --- freshness: the finished-collection case ----------------------------------


def test_a_finished_collection_at_its_end_is_complete_not_stale(final):
    """IMERG Final is permanently 441+ days behind today and permanently fine.
    Without this case it would alert every single night, forever."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    ledger = ledger_for(consecutive_days(final.record.end, 30))
    report = assess_freshness(final, ledger, now)
    assert report.status is Status.COMPLETE
    assert not report.alerting


def test_a_finished_collection_short_of_its_own_end_is_still_stale(final):
    """COMPLETE means we hold what the product finished with. Stopping short of
    that is a real gap, not the product being done."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    short_of_the_end = final.record.end - dt.timedelta(days=5)
    ledger = ledger_for(consecutive_days(short_of_the_end, 30))
    report = assess_freshness(final, ledger, now)
    assert report.status is Status.STALE
    assert report.alerting


def test_a_finished_collection_ignores_cmr_reachability(final):
    """There is nothing left to ask CMR for; whether it answered is irrelevant
    to a collection that has already finished."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    ledger = ledger_for(consecutive_days(final.record.end, 10))
    report = assess_freshness(final, ledger, now, cmr_reachable=False)
    assert report.status is Status.COMPLETE


# --- freshness: alert_after is looser than nominal, by construction ----------


def test_alert_threshold_tolerates_normal_latency_variation(late):
    """The registry's own guard (schema.py) refuses a product whose
    alert_after_hours is not looser than nominal_hours. This test is the
    behavioural consequence: a day or two of normal variation never alerts."""
    assert late.latency.alert_after_hours > late.latency.nominal_hours
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    for days_behind in (0, 1, 2):
        ledger = ledger_for(
            consecutive_days(dt.date(2026, 12, 15) - dt.timedelta(days=days_behind), 10)
        )
        report = assess_freshness(late, ledger, now)
        assert not report.alerting, f"{days_behind} day(s) behind should not alert"


# --- persistence --------------------------------------------------------------


def test_a_report_round_trips_through_disk(tmp_path, monkeypatch):
    import earth_agent.config as config_module

    monkeypatch.setattr(
        config_module, "get_settings", lambda: config_module.Settings(data_dir=tmp_path)
    )
    report = FreshnessReport(
        product="GPM_3IMERGDL",
        checked_at="2026-12-15T10:00:00+00:00",
        status=Status.LAGGING,
        latest_day="2026-12-13",
        expected_latest_day="2026-12-14",
        available_latest_day="2026-12-14",
        lag_days=1,
        alert_after_hours=72.0,
        days_held=1000,
        gaps=0,
        message="1 day behind",
    )
    path = write_freshness(report)
    assert path == freshness_path("GPM_3IMERGDL")
    read_back = read_freshness("GPM_3IMERGDL")
    assert read_back == report


def test_reading_a_freshness_report_that_was_never_written_is_none(tmp_path, monkeypatch):
    import earth_agent.config as config_module

    monkeypatch.setattr(
        config_module, "get_settings", lambda: config_module.Settings(data_dir=tmp_path)
    )
    assert read_freshness("GPM_3IMERGDL") is None


# --- revision detection --------------------------------------------------------


def test_no_change_upstream_is_not_a_revision(late):
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    days = consecutive_days(dt.date(2026, 3, 10), 5)
    ledger = ledger_for(days, token="V07C")
    upstream = {day: "V07C" for day in days}
    report = detect_revisions(late, ledger, upstream, late.version, now)
    assert not report.needs_reingest
    assert report.revised_days == ()


def test_a_changed_granule_token_is_a_revision(late):
    """NASA reprocesses. A day whose upstream token no longer matches what we
    hold is a day whose number may have changed, silently, unless caught here."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    days = consecutive_days(dt.date(2026, 3, 10), 5)
    ledger = ledger_for(days, token="V07B")
    upstream = dict.fromkeys(days, "V07B")
    upstream[days[2]] = "V07C"  # one day reprocessed
    report = detect_revisions(late, ledger, upstream, late.version, now)
    assert report.needs_reingest
    assert report.revised_days == ((days[2].isoformat(), "V07B", "V07C"),)


def test_a_day_never_ingested_is_not_a_revision(late):
    """A day we do not hold has nothing to revise; it is simply absent."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    held_days = consecutive_days(dt.date(2026, 3, 10), 3)
    ledger = ledger_for(held_days, token="V07C")
    upstream = {held_days[0]: "V07C", dt.date(2026, 3, 20): "V07C"}
    report = detect_revisions(late, ledger, upstream, late.version, now)
    assert not report.needs_reingest


def test_a_collection_version_change_means_reingest_everything(late):
    """When V08 lands, DOIs change and the whole record is reprocessed under new
    identifiers. ADR 0005 is explicit: never hard-code the version."""
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    report = detect_revisions(late, {}, {}, "08", now)
    assert report.collection_version_changed
    assert report.needs_reingest
    assert "08" in report.summary()
    assert "reprocessed" in report.summary()


def test_revision_summary_names_an_example_day(late):
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)
    days = consecutive_days(dt.date(2026, 3, 10), 3)
    ledger = ledger_for(days, token="V07B")
    upstream = dict.fromkeys(days, "V07B")
    upstream[days[0]] = "V07C"
    report = detect_revisions(late, ledger, upstream, late.version, now)
    assert days[0].isoformat() in report.summary()


# --- Status.alerting is the single source of truth for "wake somebody up" ----


def test_only_stale_and_unknown_alert():
    for status in Status:
        expected = status in (Status.STALE, Status.UNKNOWN)
        assert status.alerting == expected, status
