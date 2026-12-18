"""Is the store current, and if not, how late is it? (tasks P1-09, P1-10)

Two different questions, kept apart because they fail differently.

**Freshness** asks whether new data has arrived. A product that stops producing
looks exactly like a product nobody is asking about, which is how IMERG Final
could stop on 2025-09-30 and go unnoticed for 440 days. So "late" is measured
against the latency the registry declares, not against a feeling, and a product
that has *finished* is never late - IMERG Final is permanently 441 days behind
and permanently fine.

**Revision** asks whether data we already hold has changed underneath us. NASA
reprocesses: IMERG Late switched V07B to V07C at the 2026-03-03 data day, and
when V08 Final ships the whole 1998-present record is regenerated under new
DOIs. A day whose granule now carries a different version token than the one we
ingested is a day whose number may have changed - and every answer computed from
it is stale, not wrong-looking.

Neither check may pass by default. A freshness check that cannot reach CMR
reports that it could not reach CMR; it does not report that everything is fine.
Phase 0 shipped a battery guard that returned "unknown" on probe failure and
read that as permission to proceed, and this is the same mistake with a worse
blast radius.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path

__all__ = [
    "FreshnessError",
    "FreshnessReport",
    "RevisionReport",
    "Status",
    "assess_freshness",
    "detect_revisions",
    "freshness_path",
    "read_freshness",
    "write_freshness",
]


class FreshnessError(RuntimeError):
    """Raised when freshness cannot be assessed. Never raised to mean "fine"."""


class Status(StrEnum):
    """How the store stands against what the product promises."""

    #: New data has arrived within the expected latency.
    CURRENT = "current"
    #: The collection has finished producing. Permanently behind, permanently fine.
    COMPLETE = "complete"
    #: Behind the declared latency, but inside the alert threshold. Worth watching.
    LAGGING = "lagging"
    #: Past the alert threshold. Something has stopped.
    STALE = "stale"
    #: We could not find out. NOT a synonym for current.
    UNKNOWN = "unknown"

    @property
    def alerting(self) -> bool:
        """Does this status warrant waking somebody up?

        UNKNOWN alerts. A check that cannot measure has not passed.
        """
        return self in (Status.STALE, Status.UNKNOWN)


@dataclass(frozen=True, slots=True)
class FreshnessReport:
    """What the store holds for one product, against what it should."""

    product: str
    checked_at: str
    status: Status
    #: Newest day in our store.
    latest_day: str | None
    #: Newest day the product should have published by now.
    expected_latest_day: str | None
    #: Newest day CMR actually offers, when we could ask.
    available_latest_day: str | None
    lag_days: int | None
    alert_after_hours: float
    days_held: int
    gaps: int
    message: str
    #: Days missing from inside the record, not merely at its end.
    missing_days: tuple[str, ...] = field(default=())

    @property
    def alerting(self) -> bool:
        return self.status.alerting

    def as_dict(self) -> dict:
        payload = asdict(self)
        payload["status"] = self.status.value
        payload["missing_days"] = list(self.missing_days)
        return payload

    def summary(self) -> str:
        return f"[{self.status.value.upper()}] {self.product}: {self.message}"


@dataclass(frozen=True, slots=True)
class RevisionReport:
    """Days whose upstream granule no longer matches what we ingested."""

    product: str
    checked_at: str
    #: Days where CMR now offers a different version token than we hold.
    revised_days: tuple[tuple[str, str, str], ...]  # (date, held_token, upstream_token)
    #: True when the CMR collection version itself has moved, which means new
    #: DOIs and a full reprocessing rather than a handful of changed days.
    collection_version_changed: bool
    held_collection_version: str
    upstream_collection_version: str
    days_checked: int

    @property
    def needs_reingest(self) -> bool:
        return bool(self.revised_days) or self.collection_version_changed

    def as_dict(self) -> dict:
        payload = asdict(self)
        payload["revised_days"] = [list(row) for row in self.revised_days]
        return payload

    def summary(self) -> str:
        if self.collection_version_changed:
            return (
                f"{self.product}: the CMR collection version moved from "
                f"{self.held_collection_version} to {self.upstream_collection_version}. "
                "DOIs change and the whole record is reprocessed: every stored number "
                "and every stored citation needs regenerating."
            )
        if self.revised_days:
            first, held, upstream = self.revised_days[0]
            return (
                f"{self.product}: {len(self.revised_days)} day(s) reprocessed upstream, "
                f"e.g. {first} was {held} and is now {upstream}. Re-ingest them and mark "
                "any answer computed from them as revised."
            )
        return f"{self.product}: no revisions across {self.days_checked} day(s) checked."


def freshness_path(product: str) -> Path:
    """Where the freshness report is written for monitoring to read."""
    from earth_agent.config import get_settings

    return get_settings().derived_dir / "freshness" / f"{product}.json"


def write_freshness(report: FreshnessReport) -> Path:
    path = freshness_path(report.product)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.as_dict(), indent=2, sort_keys=True), encoding="utf-8")
    return path


def read_freshness(product: str) -> FreshnessReport | None:
    from earth_agent.data.mirror import ensure_local

    path = freshness_path(product)
    if not ensure_local(path):
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["status"] = Status(payload["status"])
    payload["missing_days"] = tuple(payload.get("missing_days", ()))
    return FreshnessReport(**payload)


def _held_days(ledger: dict) -> list[dt.date]:
    return sorted(dt.date.fromisoformat(key) for key in ledger)


def assess_freshness(
    product,
    ledger: dict,
    now: dt.datetime,
    available_latest: dt.date | None = None,
    *,
    cmr_reachable: bool = True,
) -> FreshnessReport:
    """Compare what the store holds against what the product promises.

    ``available_latest`` is the newest day CMR offers, when we could ask. Passing
    ``cmr_reachable=False`` yields UNKNOWN rather than a verdict: a check that
    could not measure has not passed.
    """
    stamp = now.isoformat(timespec="seconds")
    alert_after = product.latency.alert_after_hours
    days = _held_days(ledger)

    gaps: list[str] = []
    if days:
        expected_span = {
            days[0] + dt.timedelta(days=offset) for offset in range((days[-1] - days[0]).days + 1)
        }
        gaps = sorted(day.isoformat() for day in expected_span - set(days))

    latest = days[-1] if days else None

    if not days:
        return FreshnessReport(
            product=product.short_name,
            checked_at=stamp,
            status=Status.UNKNOWN,
            latest_day=None,
            expected_latest_day=None,
            available_latest_day=available_latest.isoformat() if available_latest else None,
            lag_days=None,
            alert_after_hours=alert_after,
            days_held=0,
            gaps=0,
            message="nothing ingested; the store cannot answer anything",
        )

    # A finished collection is permanently behind and permanently fine. Without
    # this, IMERG Final would alert every single night, forever, and an alert
    # that always fires is an alert nobody reads.
    if product.record.end is not None:
        complete = latest >= product.record.end
        return FreshnessReport(
            product=product.short_name,
            checked_at=stamp,
            status=Status.COMPLETE if complete else Status.STALE,
            latest_day=latest.isoformat(),
            expected_latest_day=product.record.end.isoformat(),
            available_latest_day=available_latest.isoformat() if available_latest else None,
            lag_days=(product.record.end - latest).days,
            alert_after_hours=alert_after,
            days_held=len(days),
            gaps=len(gaps),
            missing_days=tuple(gaps[:50]),
            message=(
                f"collection finished at {product.record.end}; the store holds it in full"
                if complete
                else f"collection finished at {product.record.end} but the store stops at {latest}"
            ),
        )

    if not cmr_reachable:
        return FreshnessReport(
            product=product.short_name,
            checked_at=stamp,
            status=Status.UNKNOWN,
            latest_day=latest.isoformat(),
            expected_latest_day=None,
            available_latest_day=None,
            lag_days=None,
            alert_after_hours=alert_after,
            days_held=len(days),
            gaps=len(gaps),
            missing_days=tuple(gaps[:50]),
            message=(
                "could not reach CMR, so freshness is unknown. This is not a pass: "
                "a check that cannot measure has not measured."
            ),
        )

    nominal = product.latency.nominal_hours or alert_after
    expected = (now - dt.timedelta(hours=nominal)).date()
    # What CMR actually offers beats what the latency predicts: a product running
    # ahead of its documented latency should not read as early-and-therefore-odd.
    target = available_latest or expected
    lag = (target - latest).days

    hours_behind = max(
        0.0, (now - dt.datetime.combine(latest, dt.time.max, dt.UTC)).total_seconds() / 3600
    )
    if lag <= 0:
        status, message = Status.CURRENT, f"up to date at {latest}"
    elif hours_behind > alert_after:
        status = Status.STALE
        message = (
            f"{lag} day(s) behind: the store stops at {latest} and {target} is available. "
            f"That is past the {alert_after:.0f} h alert threshold."
        )
    else:
        status = Status.LAGGING
        message = f"{lag} day(s) behind {target}, inside the {alert_after:.0f} h threshold"

    if gaps:
        message += f"; {len(gaps)} day(s) missing from inside the record"
        if status is Status.CURRENT:
            status = Status.LAGGING

    return FreshnessReport(
        product=product.short_name,
        checked_at=stamp,
        status=status,
        latest_day=latest.isoformat(),
        expected_latest_day=expected.isoformat(),
        available_latest_day=available_latest.isoformat() if available_latest else None,
        lag_days=lag,
        alert_after_hours=alert_after,
        days_held=len(days),
        gaps=len(gaps),
        missing_days=tuple(gaps[:50]),
        message=message,
    )


def detect_revisions(
    product,
    ledger: dict,
    upstream: dict[dt.date, str],
    upstream_collection_version: str,
    now: dt.datetime,
) -> RevisionReport:
    """Find days whose upstream granule no longer matches what we ingested.

    ``upstream`` maps a data day to the version token CMR offers for it today.
    A day we never ingested is not a revision; a day whose token has changed is.
    """
    revised: list[tuple[str, str, str]] = []
    for day, upstream_token in sorted(upstream.items()):
        record = ledger.get(day.isoformat())
        if record is None:
            continue
        held = record.version_token
        if held and upstream_token and held != upstream_token:
            revised.append((day.isoformat(), held, upstream_token))

    return RevisionReport(
        product=product.short_name,
        checked_at=now.isoformat(timespec="seconds"),
        revised_days=tuple(revised),
        collection_version_changed=upstream_collection_version != product.version,
        held_collection_version=product.version,
        upstream_collection_version=upstream_collection_version,
        days_checked=len(upstream),
    )
