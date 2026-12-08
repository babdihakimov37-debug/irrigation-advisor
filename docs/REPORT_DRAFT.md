# Final report – working draft (UDE5014CM CW2)

> Draft structure prepared on 2026-11-29. Everything in `<< >>` must come from **your own collected data, your
> checkpoint forms or your approval record**. Do not copy numbers from tests (synthetic) into this report.
> Mandatory section titles below are taken verbatim from the brief. Target ≈ 3,500 words (excl. references/appendices).
> Write it in your own words; record AI help in Section 6 and in `docs/AI_USE_LOG.md`.

---

## Cover page (every field is mandatory – a missing field caps the report at 10/20)

| Field | Value |
|---|---|
| University | University of Digital Economics and Agriculture (UDEA) |
| Module name | Data Science for Developers |
| Module code | UDE5014CM |
| Coursework type | Individual Coursework |
| Assessment | Assessment 2 - Individual Data Science and Database Development Project |
| Name of the work | Weather-Based Irrigation Advisory and Decision Support System Using the Open-Meteo API (educational prototype) |
| Student ID | `<< student ID >>` |
| Module Leader | Sanjar Bekov |
| Academic year and semester | `<< 2026/27 – Semester … >>` |
| Submission date and time | `<< DD Month YYYY, HH:MM, Asia/Tashkent >>` |
| Main report word count | `<< n >>` |
| Coursework approval | `<< approval date and reference/route; plus material-change approvals for ADR-007 and ADR-008 >>` |
| GitHub repository URL | https://github.com/babdihakimov37-debug/irrigation-advisor |
| Assessed branch | main |
| Full final commit hash | `<< 40 characters: git rev-parse HEAD on the final pushed commit >>` |
| AI Use Declaration | Yes – full declaration in Report Section 6 |

Contents page follows.

---

## Report Section 1: Introduction, Stakeholder Problem, Personalised Objectives and Rationale (≈ 400 words, 3 marks)

* Problem and decision: each evening (18:00 Asia/Tashkent) a farm advisor managing irrigated winter wheat decides for
  the next local day: CONSIDER / POSTPONE irrigation or REVIEW FIELD CONDITIONS (proposal §2).
* Scope and boundaries: 4 sites, model data only (not measurements), low-ET₀ season, educational prototype; study
  window 30 Nov – 26 Dec 2026 after the approved +14-day shift (ADR-007, approval `<< ref >>`).
* Objectives O1–O5 with success criteria (proposal §4) – state each with its threshold.
* Questions Q1–Q5 (Q2 is the testable hypothesis) and why they matter to the decision.

## Report Section 2: Data Collection System, Database, Pipeline and Feature Engineering (≈ 750 words, 4 marks)

* Collection: hourly slot HH:05 UTC by GitHub Actions (`.github/workflows/collect.yml`, three triggers per hour with a
  manifest-based duplicate guard because GitHub drops scheduled runs, ADR-010) and locally (`scheduler.py`);
  Open-Meteo Forecast API, no key, CC BY 4.0, fair use (≈ 100 calls/day). Evidence that data are your own:
  `data/raw/manifest.jsonl` (receipt time, URL, SHA-256, code version) and bot commits timestamped at collection.
  Minimum target O1: ≥ 96 usable site-days. Result: `<< from irrigation report >>`.
  Interim (8 Dec, ADR-011): 24/36 usable. 12 site-days on 1–4 Dec are `STALE` because GitHub dropped scheduled runs,
  so Fergana can reach at most 23/27. Report O1 per site honestly, and give the before/after usable share of the
  external-trigger correction.
* Database: tables, keys, CHECKs, append-only trigger, UNIQUE slot (idempotency), provenance fields
  (`migrations/001–003`). Seven queries S1–S7.
* Pipeline: validation (reject + log, never impute), local-day aggregation, leakage-safe features (latest snapshot
  received ≤ cutoff; DB CHECK), later-version target from the archive endpoint.
* Engineering choices, failures and corrections (cite evidence): ERA5-Land has no ET₀ → ERA5 (ADR-008); Windows
  time-zone display bug (`591b822`); cutoff offset defect found by T6 (CP3); sufficiency gate defect (ADR-009);
  duplicate slot handled by UNIQUE constraint (16 raw files, 12 stored snapshots on 28 Nov).
  Collection gaps: `<< S1 completeness, failed runs >>` (interim: S1 12–14 % of hourly slots, 0 failed runs; every
  run that started succeeded, so the trigger was the failure point). State why the gaps were **not** backfilled: brief
  rules, receipt-time leakage control, and no soil moisture in Previous Runs (ADR-011). This is the documented
  failure-correction sequence asked for in the Exceptional band.

## Report Section 3: Statistical Analysis, Modelling, Evaluation, Results and Interpretation (≈ 900 words, 5 marks)

* EDA with V1–V7 (`reports/figures/`), variable types.
* Q2: T = mean over sites of (ET₀ high − ET₀ low), moving-block bootstrap (block 3, 5,000, seed); result
  `<< T, 95 % CI, p >>`; sensitivity block 2/5/7; naive Welch/Mann–Whitney only as reference.
* Q1/Q5: Spearman with block CI; OLS with HAC (3 lags): `<< >>`.
* Models: persistence (baseline), Linear Regression, Random Forest (tuned by forward-chaining CV), provider ET₀;
  MAE/RMSE/R²/relative MAE with block-bootstrap CIs: `<< table >>`. Test partition evaluated once on `<< date >>`.
* Robustness: RC1 (H2), RC2 (ERA5 target), RC3 (masking 5/10/20 %), rule-parameter sensitivity, high-temperature
  error analysis: `<< what changed and what it means >>`.
* Interpretation: ET₀ is a deterministic provider formula (models re-learn it); no causal claims; effective sample
  size `<< >>` far below the site-day count; practical relevance threshold 0.10 mm/day.

## Report Section 4: Integrated Application, Automated Testing and Reproducibility (≈ 500 words, 3 marks)

* Architecture: collection → raw store → PostgreSQL → features → rules → recommendations → analysis → API/dashboard
  (`docs/YORIQNOMA_UZ.md` §7 diagram can be redrawn in English).
* Input-to-output workflow: `POST /api/collect` → new record → `/api/live/{site}`; stored recommendation with
  provenance at `/api/recommendations/{site}/{date}`.
* Tests: `<< n >>` automated tests; valid / invalid / boundary / duplicate / failure / leakage / end-to-end (T1–T11).
  Result `<< n passed >>` on commit `<< hash >>`.
* Clean checkout reproduction: commands and the date you ran them (`<< docs/evidence/clean_checkout_*.txt >>`).

## Report Section 5: Critical Evaluation, Ethics, Security and Scalability (≈ 550 words, 3 marks)

* Limits: model data not field data, 4 city points, one season, ~27 dates, low ET₀, loam assumption, ERA5 coarse grid.
* Ethics/legal: CC BY 4.0 attribution, non-commercial fair use, no personal data, no secrets, local-only API.
* Operations: GitHub Actions schedule delays, API outage, format change; mitigations implemented; prioritised improvements.

## Report Section 6: Conclusion, Professional Communication, Referencing and AI Use (≈ 400 words, 2 marks)

* Which objectives O1–O5 were met (with numbers), stakeholder value, limitations, recommendations.
* References (proposal §14 + ERA5 citation).
* **AI Use Declaration:** tools (Claude / Claude Code – Anthropic), purposes, what entered which revision, how each
  was checked, what was rejected/corrected → `docs/AI_USE_LOG.md`.

## Appendices

* A. Checkpoint evidence register (`docs/EVIDENCE_REGISTER.md`)
* B. LO1 / LO2 / LO5 evidence map (proposal §12, updated)
* C. Selected test results
* D. AI-use log references
