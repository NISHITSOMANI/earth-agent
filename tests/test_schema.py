"""The planner's query schema, and the semantic rules a JSON Schema cannot express.

Ollama's ``format`` parameter guarantees shape. It says nothing about meaning, and
Phase 0 research found a model that produced perfectly-shaped JSON with a baseline
window overlapping the period it was supposed to be compared against. These tests
pin the rules that catch that class of error.
"""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from earth_agent.agent.schema import (
    GRADED_FIELDS,
    QUERY_JSON_SCHEMA,
    Operation,
    Query,
    RegionType,
    Variable,
)


def make(**overrides):
    base = {
        "variable": "precipitation",
        "region": "Latur",
        "region_type": "district",
        "start_date": "2024-06-01",
        "end_date": "2024-09-30",
        "operation": "total",
        "baseline": "none",
    }
    return Query.model_validate(base | overrides)


class TestWellFormed:
    def test_a_plain_total_validates(self):
        q = make()
        assert q.variable is Variable.PRECIPITATION
        assert q.region_type is RegionType.DISTRICT
        assert q.operation is Operation.TOTAL
        assert q.baseline_years is None

    def test_a_correct_anomaly_validates(self):
        q = make(operation="anomaly", baseline="2014-2023")
        assert q.baseline_years == (2014, 2023)

    def test_unknown_fields_are_rejected(self):
        with pytest.raises(ValidationError):
            Query.model_validate({**make().model_dump(mode="json"), "sneaky": 1})

    def test_unknown_variable_is_rejected(self):
        """Air quality and soil moisture are out of scope and must not slip through."""
        with pytest.raises(ValidationError):
            make(variable="air_quality")


class TestDateRules:
    def test_end_before_start_is_rejected(self):
        with pytest.raises(ValidationError, match="precedes start_date"):
            make(start_date="2024-09-30", end_date="2024-06-01")

    def test_rainfall_before_1998_is_rejected(self):
        """IMERG Late begins 1998-01-01."""
        with pytest.raises(ValidationError, match="record start"):
            make(start_date="1995-06-01", end_date="1995-09-30")

    def test_temperature_reaches_back_further_than_rainfall(self):
        """MERRA-2 starts in 1980, eighteen years before IMERG.

        A single record-start constant would wrongly refuse this, and wrongly
        accept a 30-year rainfall climatology that does not exist.
        """
        q = make(
            variable="temperature_mean",
            start_date="1985-01-01",
            end_date="1985-12-31",
            operation="mean",
        )
        assert q.start_date == dt.date(1985, 1, 1)

        with pytest.raises(ValidationError, match="record start"):
            make(
                variable="temperature_mean",
                start_date="1979-01-01",
                end_date="1979-12-31",
                operation="mean",
            )

    def test_thirty_year_baseline_valid_for_temperature_not_rainfall(self):
        """The asymmetry that matters to users asking for 'the 30-year normal'."""
        make(
            variable="temperature_mean",
            start_date="2024-05-01",
            end_date="2024-05-31",
            operation="anomaly",
            baseline="1994-2023",
        )

        with pytest.raises(ValidationError, match="before the precipitation record"):
            make(operation="anomaly", baseline="1994-2023")

    def test_a_single_day_is_allowed(self):
        q = make(start_date="2024-06-01", end_date="2024-06-01")
        assert q.start_date == q.end_date == dt.date(2024, 6, 1)


class TestBaselineRules:
    """The field an earlier benchmark forgot to grade, and the model got wrong."""

    def test_anomaly_without_a_baseline_is_rejected(self):
        with pytest.raises(ValidationError, match="requires a baseline"):
            make(operation="anomaly", baseline="none")

    def test_non_anomaly_with_a_baseline_is_rejected(self):
        with pytest.raises(ValidationError, match="must not carry a baseline"):
            make(operation="total", baseline="2014-2023")

    def test_baseline_overlapping_the_query_year_is_rejected(self):
        """The real-world error: a 2024 query given the baseline 2015-2024.

        That compares the period against a climatology containing itself, which
        systematically understates the anomaly.
        """
        with pytest.raises(ValidationError, match="must end before"):
            make(operation="anomaly", baseline="2015-2024")

    def test_baseline_ending_exactly_at_the_query_year_is_rejected(self):
        with pytest.raises(ValidationError, match="must end before"):
            make(start_date="2024-06-01", operation="anomaly", baseline="2014-2024")

    def test_baseline_ending_the_year_before_is_accepted(self):
        assert make(operation="anomaly", baseline="2014-2023").baseline_years == (2014, 2023)

    def test_backwards_baseline_is_rejected(self):
        with pytest.raises(ValidationError, match="runs backwards"):
            make(operation="anomaly", baseline="2023-2014")

    def test_malformed_baseline_is_rejected(self):
        with pytest.raises(ValidationError, match="not 'YYYY-YYYY'"):
            make(operation="anomaly", baseline="last 10 years")

    def test_baseline_starting_before_the_record_is_rejected(self):
        with pytest.raises(ValidationError, match="before the precipitation record"):
            make(operation="anomaly", baseline="1990-2023")


class TestJsonSchema:
    """What is handed to Ollama's ``format`` parameter."""

    def test_every_graded_field_is_required(self):
        assert set(QUERY_JSON_SCHEMA["required"]) == set(GRADED_FIELDS)

    def test_graded_fields_match_the_model(self):
        """If a field is added to Query but not graded, a benchmark silently
        stops measuring it. That is exactly how the earlier harness lost
        ``baseline``."""
        assert set(GRADED_FIELDS) == set(Query.model_fields)

    def test_enums_are_constrained_not_free_text(self):
        for name, expected in [
            ("variable", Variable),
            ("region_type", RegionType),
            ("operation", Operation),
        ]:
            assert set(QUERY_JSON_SCHEMA["properties"][name]["enum"]) == {m.value for m in expected}
