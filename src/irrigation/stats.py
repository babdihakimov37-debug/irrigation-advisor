"""Statistical methods (proposal Section 9). Successive days at a site are dependent and the four sites share weather
systems, so inference uses a moving-block bootstrap over DATES (whole date blocks resampled jointly across sites).
Welch / Mann-Whitney are reported only as a naive reference.
"""
from __future__ import annotations

import math
from typing import Callable, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy import stats as sps

Arrays = Mapping[str, np.ndarray]


def block_indices(n: int, block_len: int, rng: np.random.Generator) -> np.ndarray:
    """Moving-block bootstrap: indices (length n) into 0..n-1 made of overlapping blocks of `block_len`."""
    block_len = max(1, min(block_len, n))
    n_blocks = math.ceil(n / block_len)
    starts = rng.integers(0, n - block_len + 1, size=n_blocks)
    return (starts[:, None] + np.arange(block_len)[None, :]).ravel()[:n]


def date_block_bootstrap(dates: Sequence, arrays: Arrays, stat: Callable[[Arrays], float], resamples: int,
                         block_len: int, seed: int) -> np.ndarray:
    """Resample whole date blocks (all sites of a date move together). Returns `resamples` bootstrap statistics.

    Why blocks of dates: neighbouring days are similar (autocorrelation) and the four sites share weather, so
    resampling single rows would pretend we have more independent information than we do and give too-narrow CIs.
    """
    dates = np.asarray(dates)
    uniq, inverse = np.unique(dates, return_inverse=True)            # sorted unique dates; row -> date index
    positions = [np.flatnonzero(inverse == i) for i in range(len(uniq))]  # rows (all sites) belonging to each date
    rng = np.random.default_rng(seed)                               # fixed seed -> identical results on every run
    out = np.empty(resamples)
    for b in range(resamples):
        pick = block_indices(len(uniq), block_len, rng)             # e.g. dates 4,5,6, 11,12,13, ... (blocks of 3)
        rows = np.concatenate([positions[i] for i in pick])         # take every site's row for each picked date
        out[b] = stat({k: v[rows] for k, v in arrays.items()})
    return out


def percentile_ci(values: np.ndarray, level: float = 0.95) -> tuple[float, float]:
    a = (1 - level) / 2
    lo, hi = np.nanpercentile(values, [100 * a, 100 * (1 - a)])
    return float(lo), float(hi)


def lag1_autocorr(x: Sequence[float]) -> float:
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    if len(x) < 3 or np.allclose(x, x[0]):
        return float("nan")
    x = x - x.mean()
    return float((x[:-1] * x[1:]).sum() / (x * x).sum())


def effective_sample_size(n: int, rho: float) -> float:
    """Approximate n_eff = n (1 - rho) / (1 + rho) for positively autocorrelated series (never above n)."""
    if rho is None or math.isnan(rho) or rho <= 0:
        return float(n)
    return float(n * (1 - rho) / (1 + rho))


def ar1(n: int, rho: float, sigma: float = 1.0, seed: int = 0, mean: float = 0.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    x = np.empty(n)
    x[0] = rng.normal(0, sigma / math.sqrt(1 - rho ** 2))
    for i in range(1, n):
        x[i] = rho * x[i - 1] + rng.normal(0, sigma)
    return x + mean


# ------------------------------------------------------------------------------------------------ Q2 hypothesis
def _t_stat(a: Arrays) -> float:
    """T = average over sites of (mean ET0 on high-temperature days - mean ET0 on low-temperature days)."""
    site, high, y = a["site"], a["high"], a["y"]
    n_sites = int(site.max()) + 1
    key = site * 2 + high.astype(int)
    s = np.bincount(key, weights=y, minlength=2 * n_sites)
    c = np.bincount(key, minlength=2 * n_sites)
    with np.errstate(invalid="ignore", divide="ignore"):
        means = s / c
    diff = means[1::2] - means[0::2]
    return float(np.nanmean(diff)) if not np.all(np.isnan(diff)) else float("nan")


def q2_temperature_hypothesis(df: pd.DataFrame, block_len: int = 3, resamples: int = 5000, seed: int = 1,
                              sensitivity_blocks: Sequence[int] = (2, 5, 7), practical_mm: float = 0.10) -> dict:
    """H0: T = 0 vs H1: T > 0 (one-sided, fixed in advance). df columns: site, date, temp (daily mean), et0 (mm/day)."""
    d = df.dropna(subset=["temp", "et0"]).copy()
    d["site_code"] = pd.factorize(d["site"])[0]
    # groups are split at EACH SITE'S OWN median temperature, so climate differences between sites cancel out
    med = d.groupby("site")["temp"].transform("median")
    d["high"] = d["temp"] >= med
    arrays = {"site": d["site_code"].to_numpy(), "high": d["high"].to_numpy(), "y": d["et0"].to_numpy()}
    t_obs = _t_stat(arrays)                                          # observed effect in mm/day

    def run(L: int) -> dict:
        boot = date_block_bootstrap(d["date"].to_numpy(), arrays, _t_stat, resamples, L, seed)
        # p-value: centre the bootstrap distribution on 0 (= what H0 says) and ask how often it reaches t_obs.
        # The +1 in numerator and denominator means p is never exactly 0 (tested in T10).
        centred = boot - np.nanmean(boot)
        p = (1 + np.sum(centred >= t_obs)) / (resamples + 1)
        lo, hi = percentile_ci(boot)
        return {"block_days": L, "ci95": [lo, hi], "p_value": float(p)}

    low_mean = float(d.loc[~d["high"], "et0"].mean())
    primary = run(block_len)                                         # the pre-registered result (3-day blocks)
    # dependence diagnostics: lag-1 autocorrelation of the daily mean ET0 and the resulting effective sample size
    daily = d.groupby("date")["et0"].mean()
    rho = lag1_autocorr(daily.sort_index().to_numpy())
    n_dates = int(d["date"].nunique())
    # Welch and Mann-Whitney assume independent days, which is false here: reported for comparison only
    welch = sps.ttest_ind(d.loc[d["high"], "et0"], d.loc[~d["high"], "et0"], equal_var=False, alternative="greater")
    mwu = sps.mannwhitneyu(d.loc[d["high"], "et0"], d.loc[~d["high"], "et0"], alternative="greater")
    return {
        "n_site_days": int(len(d)), "n_dates": n_dates, "T_mm_per_day": t_obs,
        "effect_pct_of_low_day_mean": float(100 * t_obs / low_mean) if low_mean else float("nan"),
        "practically_relevant": bool(t_obs >= practical_mm), "practical_threshold_mm": practical_mm,
        "primary": primary, "sensitivity": [run(L) for L in sensitivity_blocks if L <= max(1, n_dates)],
        "decision_alpha_0.05": "reject H0" if primary["p_value"] < 0.05 else "do not reject H0",
        "lag1_autocorr_daily_mean_et0": rho, "effective_sample_size_dates": effective_sample_size(n_dates, rho),
        "naive_reference_not_used_for_inference": {
            "welch_p": float(welch.pvalue), "mann_whitney_p": float(mwu.pvalue)},
        "resamples": resamples, "seed": seed,
    }


# ------------------------------------------------------------------------------------------------ correlations
def spearman_with_ci(x: Sequence[float], y: Sequence[float], dates: Sequence, block_len: int = 3,
                     resamples: int = 2000, seed: int = 1) -> dict:
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = ~(np.isnan(x) | np.isnan(y))
    x, y, dates = x[ok], y[ok], np.asarray(dates)[ok]
    if len(x) < 5 or np.ptp(x) == 0 or np.ptp(y) == 0:
        return {"n": int(len(x)), "rho": float("nan"), "ci95": [float("nan")] * 2, "pearson": float("nan")}
    rho = float(sps.spearmanr(x, y).statistic)
    boot = date_block_bootstrap(dates, {"x": x, "y": y},
                                lambda a: sps.spearmanr(a["x"], a["y"]).statistic if np.ptp(a["x"]) and np.ptp(a["y"]) else np.nan,
                                resamples, block_len, seed)
    lo, hi = percentile_ci(boot)
    return {"n": int(len(x)), "rho": rho, "ci95": [lo, hi], "pearson": float(np.corrcoef(x, y)[0, 1])}


def ols_hac(df: pd.DataFrame, y: str, xs: Sequence[str], group: str = "site", time: str = "date", lags: int = 3) -> dict:
    """OLS with Newey-West (HAC) standard errors computed within each site (panel HAC), `lags` = 3."""
    import statsmodels.api as sm
    d = df.dropna(subset=[y, *xs]).sort_values([group, time])
    X = sm.add_constant(d[list(xs)].astype(float))
    model = sm.OLS(d[y].astype(float), X)
    groups = pd.factorize(d[group])[0]
    try:
        fit = model.fit(cov_type="hac-panel", cov_kwds={"groups": groups, "maxlags": lags})
        cov = "hac-panel (Newey-West within site)"
    except Exception:  # noqa: BLE001  small samples can make the panel estimator singular
        fit = model.fit(cov_type="HAC", cov_kwds={"maxlags": lags})
        cov = "HAC (Newey-West, pooled)"
    return {"n": int(fit.nobs), "r2": float(fit.rsquared), "covariance": cov, "lags": lags,
            "coef": {k: {"b": float(fit.params[k]), "se": float(fit.bse[k]), "p": float(fit.pvalues[k])} for k in fit.params.index}}
