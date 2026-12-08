# ADR-011 – Collection gaps (1–4 Dec): no backfill of primary data; protect the 6-hour cutoff window

**Status:** accepted (review and no-backfill rule) · corrective trigger **pending** until the student sets up the external
scheduler · **Date:** 2026-12-08 · **Type:** failure review and correction (no change to rules, thresholds, targets or study window)

**Evidence.** `docs/evidence/collection_report_2026-12-08.txt` (S1, S2, S4, S6 and snapshot age per site-day, from
commit `96d7b93`).

## What happened

On 8 Dec 10:30Z, 9 of the 27 target dates had reached their cutoff (30 Nov – 8 Dec).

| Measure | Value |
|---|---|
| Forecast snapshots / failed runs | 141 / 0 (every run that started succeeded) |
| Hourly slots collected (S1) | 12.0–13.9 % per site |
| Usable site-days (S2) | **24 of 36** (Fergana 5, Gulistan 6, Samarkand 6, Urgench 7) |
| Unusable site-days | 12, all `STALE`: 1 Dec (×4, newest snapshot 9.4 h before cutoff), 2 Dec (×4, 7.8 h), 3 Dec (Fergana, Gulistan, Samarkand: 6.1 h), 4 Dec (Fergana: 15.2 h) |
| Since 5 Dec | 16 of 16 usable |

**Cause.** The same as in ADR-010: GitHub dropped most scheduled runs. The Windows dispatch task (ADR-010 update,
1 Dec) fires only while the PC is on, so it did not close the gap on 1–4 Dec. Archive targets have no gap:
`best_match` covers 30 Nov – 7 Dec for all sites, and `era5` covers 30 Nov – 2 Dec, consistent with its ≈ 5-day delay.

**Consequence for O1.** O1 requires ≥ 24 of 27 usable dates per site and ≥ 96 of 108 in total. Fergana has already lost
4 dates, so it can reach at most 23/27. **O1 cannot be met for Fergana.** Gulistan and Samarkand can lose no more
dates. The total can still reach exactly 96/108 only if every remaining site-day is usable.

## Options examined for the missed days

| Option | Verdict |
|---|---|
| A. Download the missed forecasts now from the Open-Meteo Previous Runs API and store them as normal snapshots | **Rejected.** The brief excludes it: "ready-made data cannot fill a collection shortfall"; "a one-off bulk download does not count"; "do not backdate … or retrospectively manufacture". The receipt time would also be after the cutoff, so the leakage control (receipt ≤ cutoff, CHECK constraint and test T6) would rightly exclude the rows. In addition, a live check on 2026-12-08 (Fergana, 1–2 Dec, `*_previous_day1`) returned ET₀, temperature and precipitation for 48/48 hours but **soil moisture for 0/48**, so rule R0 would still return `MISSING`. |
| B. Raise the 6 h `stale_hours` limit so that the 6.1 h days count | **Rejected.** The limit was fixed in the approved proposal (§8) before any data were seen. Changing it after seeing the result would be outcome-driven tuning. The 6 h limit stays in `ruleset_parameters` v1. |
| C. Separate, clearly labelled robustness check (RC4): Previous Runs values for the missed dates, stored apart from the primary data and used only to ask whether the Q4 model comparison changes | **Deferred.** This needs Module Leader approval because it adds a data source. It must never enter the primary EDA, training, test or O1 counts. |
| D. Report the gap honestly and make the remaining dates safe | **Chosen.** |

## Decision

1. **No backfill.** The 12 site-days stay `REVIEW FIELD CONDITIONS / STALE`, which is exactly what rule R0 is designed to
   do. The report states O1 for each site with the real numbers and explains the cause.
2. **Protect the cutoff window.** A target day is usable if at least one snapshot is received in the 6 h before the
   cutoff, i.e. **07:00–13:00 UTC** (12:00–18:00 Asia/Tashkent). Hourly completeness (S1) is a secondary quality
   measure. External triggers at cron-job.org (no PC needed) call the `workflow_dispatch` API, which is option A of
   ADR-010:
   * job 1: `5 * * * *` UTC (every hour);
   * job 2: `0 8,10,12 * * *` UTC (three tries inside the cutoff window).

   The `ciplan` guard (ADR-010) makes extra triggers harmless: a slot already in the manifest is skipped in a few
   seconds. GitHub Actions stays the only writer of `data/raw`.
3. **Measure the correction.** On 27 Dec, compare the usable share before (30 Nov – 4 Dec) with the share after the
   external trigger went live. Record the date when the trigger went live in this ADR.

## Verification

* Token and endpoint tested on 2026-11-29: `POST …/actions/workflows/collect.yml/dispatches` → HTTP 204; run
  46281475553 succeeded and skipped the already-collected slot.
* After setup: cron-job.org history shows 204 responses, and GitHub shows `workflow_dispatch` runs at :05 and at
  08/10/12Z.
* Daily: `irrigation report` S2 shows every new date as usable.

**Live date of the external trigger:** `<< fill in when the cron-job.org jobs are created >>`
