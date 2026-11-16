"""T8 boundary behaviour and T9 failure cases of the decision rules (pure functions, no database)."""
import pytest

from irrigation.rules import (CONSIDER, POSTPONE, REVIEW, RuleInputs, RuleParams, class_without_rain, classify, decide,
                              layer_weights, root_zone_theta)

P = RuleParams()


def inp(et0=1.3, rain=0.0, sm=(0.27, 0.26, 0.25), **kw):
    return RuleInputs(et0, rain, sm, **kw)


def test_parameters_match_the_proposal():
    assert P.taw_mm == pytest.approx(65.0) and P.raw_mm == pytest.approx(35.75) and P.borderline_mm == pytest.approx(25.025)
    assert layer_weights(0.5) == pytest.approx((0.14, 0.42, 0.44))
    assert root_zone_theta((0.27, 0.26, 0.25), 0.5) == pytest.approx(0.257)


def test_wet_soil_postpones_with_numbers():
    d = decide(inp())
    assert (d.recommendation, d.reason_code) == (POSTPONE, "ADEQUATE_MOISTURE")
    assert d.dr1_mm == pytest.approx(0.52 + 0.0, abs=0.05) and d.raw_mm == pytest.approx(35.75)


def test_dry_soil_considers_irrigation():
    d = decide(inp(sm=(0.10, 0.10, 0.10)))
    assert (d.recommendation, d.reason_code) == (CONSIDER, "DEPLETION_AT_OR_ABOVE_RAW") and d.dr1_mm == pytest.approx(65.0)


@pytest.mark.parametrize("et0,expected", [(1.875, CONSIDER),       # Dr1 == RAW exactly -> irrigate (>=)
                                          (1.8, REVIEW),            # just below RAW, above the 0.70*RAW band
                                          ])
def test_raw_boundary(et0, expected):
    assert decide(inp(et0=et0, sm=(0.18, 0.18, 0.18))).recommendation == expected


def test_borderline_boundary_is_inclusive():
    # Dr0 = 25.0 (theta 0.20), ETc must add 0.025 -> Dr1 = 25.025 == 0.70*RAW -> REVIEW(BORDERLINE); just below -> POSTPONE
    assert decide(inp(et0=0.0625, sm=(0.2, 0.2, 0.2))).reason_code == "BORDERLINE"
    assert decide(inp(et0=0.06, sm=(0.2, 0.2, 0.2))).recommendation == POSTPONE


def test_rain_at_threshold_reduces_depletion_and_is_named():
    dry = decide(inp(et0=1.875, sm=(0.18, 0.18, 0.18), rain=4.99))
    wet = decide(inp(et0=1.875, sm=(0.18, 0.18, 0.18), rain=5.0))
    assert dry.recommendation == CONSIDER and dry.pe_mm == 0.0
    assert wet.pe_mm == pytest.approx(4.0) and wet.recommendation == REVIEW
    heavy = decide(inp(et0=1.875, sm=(0.18, 0.18, 0.18), rain=30.0))
    assert (heavy.recommendation, heavy.reason_code) == (POSTPONE, "RAIN_FORECAST")
    assert class_without_rain(inp(et0=1.875, sm=(0.18, 0.18, 0.18), rain=30.0)) == CONSIDER


def test_depletion_is_capped_at_taw():
    assert decide(inp(et0=14.0, sm=(0.12, 0.12, 0.12))).dr1_mm == pytest.approx(65.0)


def test_classify_uses_rounded_depletion():
    assert classify(round(35.75 - 1e-9, 6), P) == CONSIDER and classify(35.7499, P) == REVIEW


@pytest.mark.parametrize("kwargs,reason", [
    (dict(et0=None), "MISSING"), (dict(rain=None), "MISSING"), (dict(sm=(0.2, None, 0.2)), "MISSING"),
    (dict(n_valid_et0=21), "MISSING"), (dict(n_valid_soil=10), "MISSING"), (dict(age_hours=None), "MISSING"),
    (dict(age_hours=6.01), "STALE"), (dict(et0=-0.1), "IMPLAUSIBLE"), (dict(et0=15.5), "IMPLAUSIBLE"),
    (dict(sm=(0.7, 0.2, 0.2)), "IMPLAUSIBLE"), (dict(rain=-1.0), "IMPLAUSIBLE"),
])
def test_unreliable_inputs_always_go_to_review(kwargs, reason):
    d = decide(inp(**kwargs))
    assert (d.recommendation, d.reason_code) == (REVIEW, reason) and d.dr1_mm is None


def test_missing_beats_stale_beats_implausible():
    assert decide(inp(et0=None, age_hours=9)).reason_code == "MISSING"
    assert decide(inp(et0=99, age_hours=9)).reason_code == "STALE"


def test_exactly_six_hours_is_not_stale():
    assert decide(inp(age_hours=6.0)).reason_code == "ADEQUATE_MOISTURE"
