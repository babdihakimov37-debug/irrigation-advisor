"""The real HTTP client (requests) against a local mock server: retries, back-off, network failure."""
import pytest

from helpers import MockServer, build_response, to_bytes
from irrigation import openmeteo
from irrigation.config import Settings


def settings_for(url, **kw):
    return Settings(forecast_url=url, backoff_base_s=0.5, max_retries=3, http_timeout_s=2, **kw)


def test_params_request_required_variables_in_utc():
    p = openmeteo.build_params(40.38, 71.78, Settings())
    assert p["timezone"] == "UTC" and p["wind_speed_unit"] == "ms"
    for var in ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "precipitation", "shortwave_radiation",
                "et0_fao_evapotranspiration", "soil_moisture_0_to_7cm", "soil_moisture_7_to_28cm",
                "soil_moisture_28_to_100cm"):
        assert var in p["hourly"].split(",")
    assert "models" not in p and openmeteo.build_params(1, 2, Settings(model="ecmwf_ifs025"))["models"] == "ecmwf_ifs025"


def test_success_on_first_try_sends_user_agent_and_records_receipt():
    with MockServer(lambda n, q: (200, to_bytes(build_response()))) as srv:
        out = openmeteo.fetch(srv.url, openmeteo.build_params(40.38, 71.78, Settings()), settings_for(srv.url))
    assert out.status_code == 200 and out.attempts == 1 and out.received_at is not None and out.error is None
    assert srv.requests[0]["latitude"] == "40.38"


def test_transient_500_is_retried_with_backoff_then_succeeds():
    sleeps = []
    def responder(n, q):
        return (500, b"{}") if n < 3 else (200, to_bytes(build_response()))
    with MockServer(responder) as srv:
        out = openmeteo.fetch(srv.url, {"latitude": 1, "longitude": 2}, settings_for(srv.url), sleep=sleeps.append)
    assert out.status_code == 200 and out.attempts == 3 and sleeps == [0.5, 1.0]


def test_persistent_500_gives_up_after_max_attempts():
    with MockServer(lambda n, q: (500, b'{"error":true}')) as srv:
        out = openmeteo.fetch(srv.url, {"latitude": 1, "longitude": 2}, settings_for(srv.url), sleep=lambda s: None)
    assert out.status_code == 500 and out.attempts == 3 and len(srv.requests) == 3


def test_client_error_400_is_not_retried():
    with MockServer(lambda n, q: (400, b'{"error":true,"reason":"bad"}')) as srv:
        out = openmeteo.fetch(srv.url, {"latitude": 1, "longitude": 2}, settings_for(srv.url), sleep=lambda s: None)
    assert out.status_code == 400 and out.attempts == 1


def test_connection_refused_reports_error_without_response():
    out = openmeteo.fetch("http://127.0.0.1:9/v1/forecast", {"latitude": 1, "longitude": 2},
                          settings_for("http://127.0.0.1:9/v1/forecast"), sleep=lambda s: None)
    # Linux refuses the closed port (ConnectionError); some Windows firewalls drop it instead (ConnectTimeout,
    # a ConnectionError subclass in requests). Both mean "no HTTP response", which is what is being tested.
    assert out.body is None and out.status_code is None and out.attempts == 3
    assert out.error.split(":")[0] in {"ConnectionError", "ConnectTimeout"}
