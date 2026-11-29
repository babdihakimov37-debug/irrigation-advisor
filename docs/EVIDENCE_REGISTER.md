# Checkpoint evidence register

Required by the assessment brief ("How to Build and Submit Your GitHub Checkpoints"). Keep this file up to date at
every checkpoint. Fill the deadline from the LMS and the hash that was **actually submitted in the checkpoint form**.
Do not move or recreate tags.

| Checkpoint | Deadline and full commit hash | Operational component and substantive change | Tests and verifiable results |
|---|---|---|---|
| 1 | `<< Week-7 deadline (LMS) >>` · submitted: `<< hash from the CP1 form >>` · stage tag `cp1` = `9badc3bd2fc05b14a5791d1cccb383bef87e70f5` | Collection MVP: Open-Meteo client with retries, validation, PostgreSQL schema (append-only, CHECKs), provenance (hash, raw gzip, manifest, git hash), retrieval CLI + SQL | 53 tests (valid / invalid / duplicate / failure / provenance); `scripts/checkpoint1_check.sh` live transcript → `docs/evidence/` |
| 2 | `<< Week-8 deadline >>` · submitted: `<< hash >>` · tag `cp2` = `b41d239fd2dbac02a502a614a2873657739773e8` | Recovery job, archive → `later_estimates`, S1/S2/S6 monitoring, offline rebuild + checksums | > 90 cumulative tests; `irrigation report` + `checksum` on collected data → `docs/evidence/` |
| 3 | `<< Week-9 deadline >>` · submitted: `<< hash >>` · tag `cp3` = `663406e8a81d1396e1438ce6afbe194205596f47` | Leakage-safe features, rules R0–R5, Q2 block-bootstrap test, persistence + LR + RF + provider, RC1–RC3; later fix ADR-009 (sufficiency gate) | `pytest` green (164 passed on 2026-11-29 incl. ADR-009 tests); `reports/results.json` + `summary.md` from collected data when ≥ 17 dates/site |
| 4 | `<< Week-10 deadline >>` · submitted: `<< hash >>` · tag `cp4` = `e905ba3a8a26a48d8c9578cada21212248f2b7af` | FastAPI + dashboard, live preview, advise jobs, agreement metric, compose service | End-to-end new-record test T11; dashboard screenshot `docs/evidence/dashboard.png` |

## Changes after the stage tags (dated, in order; see `git log`)

| Date (UTC+5) | Commit / ADR | Change | Verification |
|---|---|---|---|
| 2026-11-29 | `6d78fce`, ADR-007 | Study window shifted +14 days; hourly collection on GitHub Actions | Actions commits from 2026-11-28 22:02Z |
| 2026-11-29 | `241c015`, ADR-008 | RC2 target ERA5 instead of ERA5-Land (archive returns no ET₀ for `era5_land`) | live API counts in ADR-008; 162 tests passed |
| 2026-11-29 | `591b822` | DB session pinned to UTC (Windows server in Asia/Tashkent displayed wrong times) | 162 tests passed |
| 2026-11-29 | this commit, ADR-009 | Data-sufficiency gate scaled to analysed partitions (old gate could never pass with real data); CP3/CP4 LO labels corrected | 3 new tests in `tests/test_analysis.py`; full suite |
| 2026-11-29 | this commit, ADR-010 | Collection triggered 3×/hour with a duplicate guard (`irrigation.ciplan`), because GitHub started only 2 of ~17 hourly runs | 8 tests in `tests/test_ciplan.py`; full suite; Actions runs after the push |

## Evidence chains (requirement → issue → commit → verification → closure)

At least four are required. Open the GitHub issues when the work starts and link commits with `#n`.

| # | Requirement / defect / decision | Issue | Implementation | Verification | Closure |
|---|---|---|---|---|---|
| 1 | Defect: sufficiency gate unreachable (ADR-009) | `<< #n >>` | ADR-009 commit | `test_real_thresholds_are_reachable_in_development_mode` | `<< closed date >>` |
| 2 | RC2 target change (ADR-008) | `<< #n >>` | `241c015` | `tests/test_archive.py`, `test_rebuild.py` | `<< >>` |
| 3 | CP3 analysis on collected data | `<< #n >>` | `<< commit adding reports/ >>` | `reports/results.json` hash | `<< >>` |
| 4 | Final test evaluated once | `<< #n >>` | `<< commit >>` | `evaluation_log` row | `<< >>` |
