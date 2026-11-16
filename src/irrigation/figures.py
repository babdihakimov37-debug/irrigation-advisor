"""Figures V1-V7 (matplotlib, headless)."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

PALETTE = ["#1b6ca8", "#d95f02", "#1b9e77", "#7570b3", "#66a61e"]


def _save(fig, path: Path) -> str:
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)
    return path.name


def make_all(dev: pd.DataFrame, oof: pd.DataFrame, result: dict, out: Path) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    names = []
    sites = sorted(dev["site"].unique())
    # V1: target ET0 vs provider forecast over time
    fig, axes = plt.subplots(len(sites), 1, figsize=(8, 2.2 * len(sites)), sharex=True, squeeze=False)
    for ax, s in zip(axes[:, 0], sites):
        g = dev[dev["site"] == s].sort_values("date")
        ax.plot(g["date"], g["y"], color=PALETTE[0], label="later archive")
        ax.plot(g["date"], g["et0_forecast_mm_day"], color=PALETTE[1], ls="--", label="forecast at cutoff")
        ax.set_ylabel("ET0 mm/day"); ax.set_title(s, fontsize=9, loc="left")
    axes[0, 0].legend(frameon=False, fontsize=8); fig.autofmt_xdate()
    names.append(_save(fig, out / "V1_et0_timeseries.png"))
    # V2: temperature vs ET0
    fig, ax = plt.subplots(figsize=(5.5, 4))
    for i, s in enumerate(sites):
        g = dev[dev["site"] == s]; ax.scatter(g["temp_mean_c"], g["y"], s=14, color=PALETTE[i % 5], label=s)
    ax.set_xlabel("daily mean temperature (°C)"); ax.set_ylabel("ET0 (mm/day)"); ax.legend(frameon=False, fontsize=8)
    names.append(_save(fig, out / "V2_temp_vs_et0.png"))
    # V3: Q2 estimate with CIs per block length
    q2 = result["q2_temperature_hypothesis"]
    rows = [q2["primary"], *q2["sensitivity"]]
    fig, ax = plt.subplots(figsize=(5.5, 3))
    for i, r in enumerate(rows):
        ax.plot(r["ci95"], [i, i], color=PALETTE[0], lw=3); ax.plot(q2["T_mm_per_day"], i, "o", color=PALETTE[1])
    ax.set_yticks(range(len(rows))); ax.set_yticklabels([f"block {r['block_days']} d" for r in rows]); ax.axvline(0, color="grey", lw=0.8)
    ax.set_xlabel("T (mm/day), 95 % interval")
    names.append(_save(fig, out / "V3_q2_bootstrap_intervals.png"))
    # V4: predictor MAE with CI
    table = result["models"]["holdout"] or result["models"]["cv"]
    fig, ax = plt.subplots(figsize=(6, 3.5))
    labels = list(table); maes = [table[k]["mae"] for k in labels]
    err = [[table[k]["mae"] - table[k]["mae_ci95"][0] for k in labels], [table[k]["mae_ci95"][1] - table[k]["mae"] for k in labels]]
    ax.bar(labels, maes, yerr=np.clip(err, 0, None), color=PALETTE[0], capsize=3); ax.set_ylabel("MAE (mm/day)")
    plt.setp(ax.get_xticklabels(), rotation=20, ha="right")
    names.append(_save(fig, out / "V4_model_mae.png"))
    # V5: predicted vs observed (best out-of-fold predictor)
    fig, ax = plt.subplots(figsize=(4.5, 4.5))
    if len(oof):
        best = min(table, key=lambda k: table[k]["mae"]) if table else oof["predictor"].iloc[0]
        g = oof[oof["predictor"] == best]
        ax.scatter(g["y"], g["yhat"], s=12, color=PALETTE[0]); lim = [0, max(g["y"].max(), g["yhat"].max()) * 1.05]
        ax.plot(lim, lim, color="grey", lw=0.8); ax.set_title(best, fontsize=9, loc="left")
    ax.set_xlabel("observed later ET0"); ax.set_ylabel("predicted")
    names.append(_save(fig, out / "V5_pred_vs_obs.png"))
    # V6: decision classes forecast vs later
    d = result["decision_output"]
    classes = sorted(set(d["forecast_classes"]) | set(d["later_classes"]))
    fig, ax = plt.subplots(figsize=(6, 3.2)); x = np.arange(len(classes))
    ax.bar(x - 0.2, [d["forecast_classes"].get(c, 0) for c in classes], 0.4, label="forecast basis", color=PALETTE[1])
    ax.bar(x + 0.2, [d["later_classes"].get(c, 0) for c in classes], 0.4, label="later-version basis", color=PALETTE[0])
    ax.set_xticks(x); ax.set_xticklabels(classes, fontsize=8); ax.legend(frameon=False, fontsize=8); ax.set_ylabel("site-days")
    names.append(_save(fig, out / "V6_decision_classes.png"))
    # V7: rule sensitivity
    sens = result["robustness"]["rule_sensitivity"]
    fig, ax = plt.subplots(figsize=(7, 3.5))
    ax.bar(range(len(sens)), [s["share_consider"] for s in sens], color=PALETTE[2])
    ax.set_xticks(range(len(sens))); ax.set_xticklabels([f"{s['parameter']}\n{s['setting']}" for s in sens], fontsize=6, rotation=60, ha="right")
    ax.set_ylabel("share CONSIDER IRRIGATION")
    names.append(_save(fig, out / "V7_rule_sensitivity.png"))
    return names
