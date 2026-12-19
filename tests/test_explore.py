"""The explorer: the district map and district pages (ADR 0043).

What matters here is not that the pages look right but that they cannot say
anything a typed question would not: every figure is a composed answer's,
every refusal is the refusal engine's, and the faster source the map reads
through returns exactly the rows the store would.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from earth_agent.agent.compose import compose
from earth_agent.agent.explore import (
    ExploreError,
    district_profile,
    map_layer,
    options,
    period_for,
)
from earth_agent.agent.refuse import Outcome, decide_spec
from earth_agent.data.boundaries import get_district_index
from earth_agent.engine.source import DailyRow, MemorySource, PreloadedSource, SourceError

D = dt.date
SURAT = "gujarat/surat"
PUNE = "maharashtra/pune"
#: A district the boundary file draws too small since a new district was cut
#: from it: a question about it is refused, so the map must refuse it too.
PRAKASAM = "andhra-pradesh/prakasam"
TODAY = D(2026, 12, 19)
REPO = Path(__file__).resolve().parent.parent


def _days(start: D, end: D):
    day = start
    while day <= end:
        yield day
        day += dt.timedelta(days=1)


def _row(district: str, day: D, value: float) -> DailyRow:
    return DailyRow(
        district,
        day,
        value,
        n_cells=40,
        n_contributing=40,
        weight_fraction=1.0,
        version_token="V07B",
    )


def _august(district: str, year: int, total: float) -> list[DailyRow]:
    per_day = total / 31
    return [_row(district, day, per_day) for day in _days(D(year, 8, 1), D(year, 8, 31))]


def _rain(rows: list[DailyRow]) -> MemorySource:
    return MemorySource("GPM_3IMERGDL", "precipitation", rows=rows, provenance={"method": "test"})


def _temps(rows: list[DailyRow]) -> MemorySource:
    return MemorySource("M2SDNXSLV", "T2MMEAN", rows=rows, provenance={"method": "test"})


def _districts(*ids: str):
    index = get_district_index()
    return [index.get(i) for i in ids]


@pytest.fixture
def august_rain() -> MemorySource:
    """Surat 20% wetter than its 2015-2024 August normal in 2025, Pune 20% drier."""
    rows: list[DailyRow] = []
    for year in range(2015, 2025):
        rows += _august(SURAT, year, 100.0) + _august(PUNE, year, 200.0)
    rows += _august(SURAT, 2025, 120.0) + _august(PUNE, 2025, 160.0)
    return _rain(rows)


# --- the preloaded source ----------------------------------------------------------------


def test_the_preloaded_source_returns_exactly_the_rows_the_store_would(august_rain):
    windows = [(D(2025, 8, 1), D(2025, 8, 31)), (D(2020, 8, 1), D(2020, 8, 31))]
    preloaded = PreloadedSource(august_rain, [SURAT, PUNE], windows)
    for start, end in [(D(2025, 8, 3), D(2025, 8, 9)), (D(2020, 8, 1), D(2020, 8, 31))]:
        assert preloaded.daily([SURAT, PUNE], start, end) == august_rain.daily(
            [SURAT, PUNE], start, end
        )
        assert preloaded.daily([PUNE], start, end) == august_rain.daily([PUNE], start, end)


def test_a_read_outside_what_was_preloaded_is_an_error_not_a_gap(august_rain):
    """An empty answer would read as missing data and be refused for the wrong
    reason, or worse, summed as zero."""
    preloaded = PreloadedSource(august_rain, [SURAT], [(D(2025, 8, 1), D(2025, 8, 31))])
    with pytest.raises(SourceError, match="not preloaded"):
        preloaded.daily([SURAT], D(2024, 8, 1), D(2024, 8, 31))
    with pytest.raises(SourceError, match="not preloaded"):
        preloaded.daily([PUNE], D(2025, 8, 1), D(2025, 8, 31))


# --- decide_spec: no shortcut past the refusal engine ----------------------------------------


def _spec(name: str, state: str, start: str, end: str) -> dict:
    return {
        "variable": "precipitation",
        "region": {"name": name, "type": "district", "state": state},
        "period": {"start": start, "end": end},
        "operation": "total",
    }


def test_decide_spec_runs_the_clock_checks_a_typed_question_gets():
    decision = decide_spec(_spec("Surat", "Gujarat", "2026-12-01", "2026-12-31"), TODAY)
    assert decision.outcome is Outcome.REFUSE
    assert decision.reason_code == "period_not_complete"
    # Built by code, so there is no sentence to offer back.
    assert decision.suggested_question is None


def test_decide_spec_refuses_a_district_a_question_would_refuse():
    district = get_district_index().get(PRAKASAM)
    decision = decide_spec(_spec(district.name, district.state, "2025-08-01", "2025-08-31"), TODAY)
    assert decision.outcome is Outcome.REFUSE
    assert decision.reason_code == "boundary_changed"


def test_decide_spec_refuses_an_invalid_spec_with_its_code():
    decision = decide_spec(_spec("Surat", "Gujarat", "1990-08-01", "1990-08-31"), TODAY)
    assert decision.outcome is Outcome.REFUSE
    assert decision.reason_code


# --- the map ---------------------------------------------------------------------------------


def test_each_district_on_the_map_is_its_composed_answer(august_rain):
    layer = map_layer(
        "precipitation",
        "month",
        2025,
        8,
        today=TODAY,
        source=august_rain,
        districts=_districts(SURAT, PUNE),
    )
    cells = {c.district_id: c for c in layer.cells}
    assert layer.baseline.label == "2015-2024"  # the store does not reach 2001
    assert cells[SURAT].status == "ok"
    assert cells[SURAT].value == 120.0
    assert cells[SURAT].normal == 100.0
    assert cells[SURAT].departure == 20.0
    assert cells[PUNE].departure == -20.0
    assert layer.departure_units == "percent"

    # The same door: the cell's sentence is, word for word, the answer a
    # composed question for the same spec gives.
    district = get_district_index().get(SURAT)
    spec = {
        **_spec(district.name, district.state, "2025-08-01", "2025-08-31"),
        "operation": "anomaly",
        "baseline": {"first_year": 2015, "last_year": 2024, "kind": "trailing"},
    }
    answer = compose(decide_spec(spec, TODAY), source=august_rain)
    assert cells[SURAT].prose == answer.prose
    assert cells[SURAT].value == answer.facts["anomaly.value"]


def test_a_refused_district_is_shown_refused_with_the_engines_own_reason(august_rain):
    layer = map_layer(
        "precipitation",
        "month",
        2025,
        8,
        today=TODAY,
        source=august_rain,
        districts=_districts(SURAT, PRAKASAM),
    )
    cell = next(c for c in layer.cells if c.district_id == PRAKASAM)
    assert cell.status == "refused"
    assert cell.value is None and cell.departure is None
    district = get_district_index().get(PRAKASAM)
    decision = decide_spec(_spec(district.name, district.state, "2025-08-01", "2025-08-31"), TODAY)
    assert cell.code == decision.reason_code
    assert cell.reason == decision.message
    assert layer.counts == {"ok": 1, "refused": 1, "no_number": 0}


def test_a_district_with_missing_days_gets_no_number_rather_than_a_low_one(august_rain):
    august_rain.rows = [
        r for r in august_rain.rows if not (r.district_id == PUNE and r.date == D(2025, 8, 15))
    ]
    layer = map_layer(
        "precipitation",
        "month",
        2025,
        8,
        today=TODAY,
        source=august_rain,
        districts=_districts(PUNE),
    )
    (cell,) = layer.cells
    assert cell.status == "no_number"
    assert cell.value is None
    assert cell.code == "period_incomplete"


def test_a_period_not_over_yet_is_refused_once_for_the_whole_map(august_rain):
    with pytest.raises(ExploreError) as error:
        map_layer(
            "precipitation",
            "month",
            2026,
            12,
            today=TODAY,
            source=august_rain,
            districts=_districts(SURAT),
        )
    assert error.value.code == "period_not_complete"


def test_a_temperature_departure_is_in_degrees_and_signed():
    rows: list[DailyRow] = []
    for year in range(2015, 2025):
        rows += [_row(SURAT, day, 300.15) for day in _days(D(year, 8, 1), D(year, 8, 31))]
    rows += [_row(SURAT, day, 301.65) for day in _days(D(2025, 8, 1), D(2025, 8, 31))]
    layer = map_layer(
        "temperature_mean",
        "month",
        2025,
        8,
        today=TODAY,
        source=_temps(rows),
        districts=_districts(SURAT),
    )
    (cell,) = layer.cells
    assert cell.normal == 27.0 and cell.value == 28.5
    assert cell.departure == 1.5
    assert layer.departure_units == "degC"


def test_the_map_json_carries_its_normal_and_period():
    layer_json = map_layer(
        "precipitation",
        "monsoon",
        2025,
        today=TODAY,
        source=_rain([]),
        districts=_districts(PRAKASAM),
    ).to_json()
    assert layer_json["period"] == {
        "start": "2025-06-01",
        "end": "2025-09-30",
        "label": "2025 monsoon (June to September)",
    }
    assert layer_json["kind"] == "monsoon"
    assert json.loads(json.dumps(layer_json)) == layer_json
    assert set(layer_json["baseline"]) == {"label", "kind", "first_year", "last_year"}


@pytest.mark.parametrize(
    ("kind", "year", "month", "code"),
    [
        ("month", 2025, None, "bad_month"),
        ("month", 2025, 13, "bad_month"),
        ("decade", 2025, None, "bad_period_kind"),
        ("year", 2025, None, "bad_period_kind"),
    ],
)
def test_malformed_periods_are_errors(kind, year, month, code):
    with pytest.raises(ExploreError) as error:
        period_for(kind, year, month)
    assert error.value.code == code


# --- the district page ------------------------------------------------------------------------


def _years(district: str, per_day: dict[int, float], native_offset: float = 0.0) -> list[DailyRow]:
    rows = []
    for year, value in per_day.items():
        rows += [
            _row(district, day, value + native_offset)
            for day in _days(D(year, 1, 1), D(year, 12, 31))
        ]
    return rows


def test_a_district_page_is_made_of_answers():
    rain_per_day = {year: 2.0 for year in range(2015, 2026)}
    rain_per_day[2020] = 3.0  # the wettest year
    rain_per_day[2017] = 1.0  # the driest
    temps_per_day = {year: 300.15 for year in range(2015, 2026)}
    temps_per_day[2024] = 301.15
    sources = {
        "rain": _rain(_years(SURAT, rain_per_day)),
        "temp": _temps(_years(SURAT, temps_per_day)),
    }
    from earth_agent.engine.spec import Variable

    page = district_profile(
        SURAT,
        today=D(2026, 1, 15),
        sources={
            Variable.PRECIPITATION: sources["rain"],
            Variable.TEMPERATURE_MEAN: sources["temp"],
        },
        with_questions=False,
    )
    assert page["district"]["name"] == "Surat"
    assert page["refusal"] is None
    # The page is cached as JSON: it must survive the trip exactly.
    assert json.loads(json.dumps(page)) == page
    rain, temp = page["sections"]
    assert [y["year"] for y in rain["years"]] == list(range(2015, 2026))
    assert rain["highest_year"] == 2020 and rain["lowest_year"] == 2017
    assert next(y for y in rain["years"] if y["year"] == 2020)["value"] == 1098.0  # 366 days x 3 mm
    assert temp["highest_year"] == 2024
    assert next(y for y in temp["years"] if y["year"] == 2024)["value"] == 28.0

    # Twelve months, oldest first, ending with the newest one published.
    assert len(rain["months"]) == 12
    assert rain["months"][-1]["label"] == "Dec 2025"
    assert rain["months"][0]["label"] == "Jan 2025"
    december = rain["months"][-1]
    assert december["status"] == "ok"
    assert december["value"] == 62.0 and december["normal"] == 62.0  # 31 x 2 mm, every year alike
    assert december["baseline_label"] == "2015-2024"


def test_an_unanswerable_district_page_carries_the_refusal_and_no_figures():
    page = district_profile(PRAKASAM, today=TODAY)
    assert page["district"]["answerable"] is False
    assert page["refusal"]["code"] == "boundary_changed"
    assert json.loads(json.dumps(page)) == page
    assert page["sections"] == []


def test_an_unknown_district_is_an_error():
    with pytest.raises(ExploreError) as error:
        district_profile("nowhere/at-all", today=TODAY)
    assert error.value.code == "district_not_found"


# --- the drawing ---------------------------------------------------------------------------------


def test_the_committed_map_drawing_matches_the_committed_district_index():
    """A drawing from a different boundary file than the store was computed on
    would put one district's figure on another's shape. Rebuild with
    tools/build_map_shapes.py."""
    drawing = json.loads(
        (REPO / "frontend" / "src" / "assets" / "india-districts.json").read_text(encoding="utf-8")
    )
    index = get_district_index()
    drawn = {d["id"]: d for d in drawing["districts"]}
    for district_id, shape in drawn.items():
        assert district_id in index, district_id
        assert shape["hash"] == index.get(district_id).geometry_hash, district_id
        assert shape["d"].startswith("M")
    # Every district a question can be answered for is on the map.
    assert {d.district_id for d in index.answerable} <= set(drawn)


def test_the_drawing_holds_no_latitude_or_longitude():
    """ADR 0012/0043: the browser gets a projected drawing, never the polygons."""
    drawing = json.loads(
        (REPO / "frontend" / "src" / "assets" / "india-districts.json").read_text(encoding="utf-8")
    )
    assert "coordinates" not in json.dumps(drawing)
    assert drawing["projection"].startswith("equirectangular")
    first = drawing["districts"][0]["d"]
    assert "." not in first  # whole SVG units, not degrees


# --- the real store --------------------------------------------------------------------------------


@pytest.mark.store
def test_options_reflect_the_real_store():
    data = options(today=TODAY)
    rain = next(v for v in data["variables"] if v["value"] == "precipitation")
    assert rain["first_year"] >= 2012
    assert data["kinds"] == ["month", "monsoon"]
