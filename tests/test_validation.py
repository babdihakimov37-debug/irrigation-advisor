"""Unit tests: response validation (valid input, invalid input, structural failures)."""
import math

import pytest

from helpers import build_response, deep, load_fixture
from irrigation.validation import HOURLY_VARIABLES, ResponseValidationError, validate_response


def test_valid_fixture_passes_with_no_issues():  # CP1 check: valid input
    v = validate_response(load_fixture(), HOURLY_VARIABLES, 40.38, 71.78)
    assert v.status == "ok" and v.issues == [] and len(v.rows) == 96
    assert v.grid_latitude == pytest.approx(40.38) and v.elevation_m == 483.0
    assert v.rows[0]["valid_time_utc"].tzinfo is not None


@pytest.mark.parametrize("variable,bad,kind", [
    ("relative_humidity_2m", 101.0, "out_of_range"),       # RH > 100
    ("precipitation", -0.5, "out_of_range"),                # negative precipitation
    ("temperature_2m", "warm", "non_numeric"),              # text instead of number
    ("wind_speed_10m", True, "non_numeric"),                # bool is not a measurement
    ("soil_moisture_0_to_7cm", 1.5, "out_of_range"),        # impossible soil moisture
    ("et0_fao_evapotranspiration", float("nan"), "non_numeric"),
])
def test_invalid_values_are_rejected_and_logged(variable, bad, kind):  # CP1 check: invalid input
    p = deep(load_fixture())
    p["hourly"][variable][10] = bad
    v = validate_response(p, HOURLY_VARIABLES)
    assert v.status == "partial" and v.n_rejected == 1
    assert v.rows[10][variable] is None                     # never imputed
    issue = [i for i in v.issues if i.variable == variable][0]
    assert issue.issue_type == kind and issue.rejected is True


def test_null_is_missing_not_error():
    p = deep(load_fixture())
    p["hourly"]["temperature_2m"][3] = None
    v = validate_response(p, HOURLY_VARIABLES)
    assert v.n_missing == 1 and v.n_rejected == 0 and v.status == "ok"


def test_variable_that_is_entirely_null_is_flagged():
    p = deep(load_fixture())
    p["hourly"]["soil_moisture_28_to_100cm"] = [None] * 96
    v = validate_response(p, HOURLY_VARIABLES)
    assert any(i.issue_type == "all_null_variable" and i.variable == "soil_moisture_28_to_100cm" for i in v.issues)


@pytest.mark.parametrize("mutation,message", [
    (lambda p: p.pop("hourly"), "hourly"),
    (lambda p: p["hourly"].pop("et0_fao_evapotranspiration"), "missing from response"),
    (lambda p: p["hourly"]["precipitation"].pop(), "length"),
    (lambda p: p["hourly"]["time"].__setitem__(5, p["hourly"]["time"][4]), "strictly increasing"),
    (lambda p: p["hourly"]["time"].__setitem__(0, "not-a-date"), "unparsable"),
    (lambda p: p["hourly"]["time"].__setitem__(0, "2026-11-15T00:30"), "non-hourly"),
    (lambda p: p.update(utc_offset_seconds=18000), "UTC"),
    (lambda p: p.update(latitude=55.0), "too far"),
    (lambda p: p.update(error=True, reason="Cannot initialize WeatherVariable"), "API reported an error"),
])
def test_structural_problems_reject_the_whole_response(mutation, message):
    p = deep(load_fixture())
    mutation(p)
    with pytest.raises(ResponseValidationError, match=message):
        validate_response(p, HOURLY_VARIABLES, 40.38, 71.78)


def test_non_object_payload_is_rejected():
    with pytest.raises(ResponseValidationError):
        validate_response([1, 2, 3])
