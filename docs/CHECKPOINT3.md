# Checkpoint 3 – Analysis and Decision Support (LO5)

Builds on [Checkpoint 2](CHECKPOINT2.md). `git checkout cp2` still works independently.
**Corrected tag:** `cp3.1` = `94e39a8de5aa39ae018a81107d89ddbe0079f724` (29 Nov) supersedes `cp3` for real data: sufficiency gate per partition (ADR-009), study window +14 days (ADR-007), ERA5 for RC2 (ADR-008), DB session pinned to UTC. `cp3` is kept unchanged as the original record.
**Data rule:** every result comes from this project's own collector (tables written by `collect`, `collect-archive`).
`tests/synth.py` builds a clearly labelled **synthetic** database that is used only to test the code, never for any result.

## 1. Value statement

This component enables **a farm advisor or farmer managing irrigated winter wheat in Uzbekistan** to **see whether a
day-ahead irrigation decision can be trusted and what drives it** by **leakage-safe daily features, a versioned rule engine
(R0–R5), a testable hypothesis about air temperature and ET0 evaluated with a moving-block bootstrap over dates, a naive
baseline plus two models, and robustness checks**, resulting in **a reproducible report (`reports/results.json`,
`summary.md`, figures V1–V7) with intervals, an honest data-sufficiency gate, and a stored CONSIDER / POSTPONE / REVIEW
recommendation (with the numbers behind it) for every site-day**.

## 2. What changed since Checkpoint 2

| Area | Change |
|---|---|
| Schema (`migrations/003`) | `ruleset_parameters` (v1 seeded), `daily_features` (DB CHECK: snapshot received ≤ cutoff), `recommendations` (immutable), `predictions`, `evaluation_log` |
| Features | `features.py`: latest stored snapshot received ≤ 18:00 Tashkent (13:00 UTC) on D-1 (H1) or D-2 (H2); built only after the cutoff has passed |
| Rules | `rules.py`: R0 MISSING → STALE → IMPLAUSIBLE, R1 root-zone moisture, R2 depletion Dr1, R3–R5 classes (RAW 35.75 mm, borderline 0.70·RAW) |
| Analysis | `dataset.py`, `stats.py`, `models.py`, `robustness.py`, `analysis.py`, `figures.py`, `export.py`; CLI `build-features`, `advise`, `analyze`, `export-snapshot` |
| Queries | S3 forecast error, S4 recommendation distribution, S5 rain-term effect, S7 rolling ET0 |
| Defect fixed | `cutoff_hour_utc` added 13 h to local midnight (= 08:00 UTC) instead of 18 h (= 13:00 UTC). Found while writing the leakage test (T6): the snapshot received at 12:05 UTC was treated as "after the cutoff". See issue #14 |

## 3. Acceptance criteria and verification

| # | Criterion | Verified by |
|---|---|---|
| AC1 | No feature row uses a snapshot received after its cutoff; the database refuses such a row; rows are not built before the cutoff passes | `tests/test_features.py` (T6) |
| AC2 | Chronological split (approved structure; dates from `config/study.json`, shifted +14 days by ADR-007: train 30 Nov–14 Dec, embargo 15 & 20 Dec, validation 16–19 Dec, test 21–26 Dec; the tests use the original window 16 Nov–12 Dec); overlaps/missing embargo rejected; the test partition is not even loaded in development mode | `tests/test_split.py` (T7) |
| AC3 | Rules give the specified class at every boundary (Dr1 = RAW, = 0.70·RAW, rain 4.99 vs 5.0 mm, cap at TAW); unreliable inputs always go to REVIEW with the right reason | `tests/test_rules.py` (T8, T9) |
| AC4 | The hypothesis test uses a date-block bootstrap, is one-sided, never gives p = 0, rejects a true effect and does not reject a null effect; block CI is wider than i.i.d. CI under autocorrelation | `tests/test_stats.py` (T10) |
| AC5 | Baseline (persistence) + Linear Regression + Random Forest + provider forecast; forward-chaining CV with embargo; RF tuned only on CV folds | `tests/test_analysis.py` |
| AC6 | Robustness RC1 (H2), RC2 (ERA5 target, ADR-008), RC3 (5/10/20 % masking, 200 reps), rule-parameter sensitivity, high-temperature error analysis | `test_analysis_runs_and_writes_reports` |
| AC7 | Analysis refuses to run on less than the approved coverage (24/27 dates per site, 96/108 site-days), scaled to the analysed partitions: development ≥ 17 dates/site and ≥ 68 site-days, final ≥ 23 and ≥ 89 (ADR-009 fixed a gate that could never pass) | `test_insufficient_data_is_refused_with_the_real_thresholds`, `test_real_thresholds_are_reachable_in_development_mode`, `test_required_counts_translate_the_approved_target_to_each_mode` |
| AC8 | Test partition evaluated once and logged; repeating needs `--force-final` and is logged as forced; development mode stores no test predictions | `test_final_test_is_evaluated_once_and_logged` |
| AC9 | Same data → same hash and identical numbers | `test_the_analysis_is_reproducible` |
| AC10 | Recommendations stored once per (site, date, horizon, ruleset, basis), immutable, with their inputs | `test_recommendations_are_stored_once_and_immutable` |

## 4. Independent test specification

* **Code:** `docker compose up -d db` · `python -m pytest -v` (~80 s; uses a synthetic database, no internet).
* **On your real data (after collecting ≥ 4 weeks):**
  ```bash
  python -m irrigation collect-archive          # later versions (also: --model era5 for RC2)
  python -m irrigation build-features
  python -m irrigation advise                   # stores recommendations (forecast basis + later-version basis)
  python -m irrigation analyze --out reports    # development mode: train + validation only
  python -m irrigation analyze --out reports --final   # ONCE, after 12 Dec: test partition
  python -m irrigation export-snapshot --out exports/snapshot
  ```
  `analyze` stops with exit code 3 and a message if the data are insufficient — it never reports numbers from a too-small sample.

## 5. Research questions as analysed

| Label | Question | Method |
|---|---|---|
| Q2 (hypothesis) | Is mean ET0 higher on high-temperature days than on low-temperature days (within site, split at the site median)? H0: T = 0, H1: T > 0, α = 0.05, one-sided | Moving-block bootstrap over dates (block 3 days, 5000 resamples, fixed seed); sensitivity blocks 2/5/7; naive Welch / Mann–Whitney shown for reference only |
| Drivers | Which weather variables move with ET0? | Spearman with block-bootstrap CI; OLS with HAC (Newey–West, 3 lags) |
| Prediction | Can day-ahead ET0 be predicted better than persistence and than the provider forecast? | Persistence, Linear Regression, Random Forest, provider forecast; MAE/RMSE/R²/relative MAE with date-block CI |
| Decision | How often would the advice differ if the later-corrected data were used? | Rule agreement forecast-basis vs later-version-basis with CI |

`<< check that the Q-numbers/wording match your approved proposal Section 9 and adjust this table and summary.md headings >>`

## 6. Evidence register row

| Checkpoint | Deadline and full commit hash | Operational component and substantive change | Tests and verifiable results |
|---|---|---|---|
| 3 | `<< deadline >>` · `<< git rev-parse cp3 (40 chars) >>` | Leakage-safe features, rule engine v1, hypothesis test, baseline + 2 models, robustness, decision output, migration 003 | `pytest` all green; `reports/results.json` + `summary.md` generated from collected data |

## 7. Known limitations

* The approved window is small (≈ 27 days × 4 sites). Effective sample size is smaller than the number of rows because days are autocorrelated; this is reported (`effective_sample_size_dates`) and intervals are wide. Conclusions are about this period only.
* Kc, root depth, soil texture and depletion fraction are **assumptions**, not calibrations; the sensitivity table shows their effect.
* ET0 "truth" is the provider's later archive value, not a lysimeter or field measurement; RC2 repeats the analysis against ERA5 (ADR-008; ERA5-Land returns no ET0 in the archive API).
* If the live API returns no soil moisture for `best_match`, days are not usable (R0 MISSING). Run `python -m irrigation probe` first.
