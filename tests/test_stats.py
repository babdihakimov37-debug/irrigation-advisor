"""T10: statistical procedures behave correctly on data with known properties (SYNTHETIC)."""
import numpy as np
import pandas as pd
import pytest

from irrigation import stats


def test_block_indices_shape_and_range():
    idx = stats.block_indices(30, 4, np.random.default_rng(1))
    assert len(idx) == 30 and idx.min() >= 0 and idx.max() < 30


def test_bootstrap_is_reproducible_for_a_fixed_seed():
    d = np.arange(40); a = {"x": np.random.default_rng(2).normal(size=40)}
    f = lambda arr: arr["x"].mean()
    assert np.array_equal(stats.date_block_bootstrap(d, a, f, 200, 3, 7), stats.date_block_bootstrap(d, a, f, 200, 3, 7))


def test_block_bootstrap_ci_is_wider_than_iid_for_autocorrelated_data():
    x = stats.ar1(120, 0.8, seed=5); d = np.arange(120); a = {"x": x}
    f = lambda arr: arr["x"].mean()
    w_block = np.diff(stats.percentile_ci(stats.date_block_bootstrap(d, a, f, 1500, 8, 1)))[0]
    w_iid = np.diff(stats.percentile_ci(stats.date_block_bootstrap(d, a, f, 1500, 1, 1)))[0]
    assert w_block > 1.3 * w_iid


def test_autocorrelation_and_effective_sample_size():
    rho = stats.lag1_autocorr(stats.ar1(400, 0.7, seed=3))
    assert 0.55 < rho < 0.85
    assert stats.effective_sample_size(100, 0.5) == pytest.approx(100 / 3)
    assert stats.effective_sample_size(100, -0.2) == 100


def _panel(effect: float, n_dates: int = 40, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed); rows = []
    dates = pd.date_range("2026-11-16", periods=n_dates).date
    common = stats.ar1(n_dates, 0.5, 0.4, seed=seed + 1)
    for s in ("A", "B", "C", "D"):
        temp = 5 + 3 * common + rng.normal(0, 1, n_dates)
        for d, t in zip(dates, temp):
            rows.append({"site": s, "date": d, "temp": t, "et0": 1.2 + effect * (t - 5) + rng.normal(0, 0.15)})
    return pd.DataFrame(rows)


def test_q2_detects_a_real_temperature_effect():
    r = stats.q2_temperature_hypothesis(_panel(0.10), resamples=800)
    assert r["T_mm_per_day"] > 0.2 and r["primary"]["p_value"] < 0.05 and r["practically_relevant"]
    assert r["decision_alpha_0.05"] == "reject H0" and len(r["sensitivity"]) == 3


def test_q2_does_not_reject_when_there_is_no_effect():
    r = stats.q2_temperature_hypothesis(_panel(0.0, seed=4), resamples=800)
    assert r["primary"]["p_value"] > 0.05 and r["decision_alpha_0.05"] == "do not reject H0"


def test_q2_p_value_is_never_zero():
    r = stats.q2_temperature_hypothesis(_panel(0.5), resamples=200)
    assert r["primary"]["p_value"] >= 1 / 201


def test_spearman_with_ci_and_ols_hac():
    df = _panel(0.1)
    c = stats.spearman_with_ci(df["temp"], df["et0"], df["date"], resamples=300)
    assert c["rho"] > 0.6 and c["ci95"][0] < c["rho"] < c["ci95"][1]
    o = stats.ols_hac(df, "et0", ["temp"])
    assert o["coef"]["temp"]["b"] == pytest.approx(0.10, abs=0.02) and o["coef"]["temp"]["p"] < 0.001
