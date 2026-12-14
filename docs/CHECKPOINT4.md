# Checkpoint 4 – Integrated End-to-End System (LO1, LO2, LO5)

Builds on [Checkpoint 3](CHECKPOINT3.md). `git checkout cp3` (or the corrected `cp3.1`) still works independently.
**Corrected tag:** `cp4.1` = `daf4fffa9d0b5c2a8daddd29b9ec8c19b795cdfe` (10 Dec) is the system as demonstrated: everything in `cp3.1`, plus the redesigned dashboard, /api/forecast and /api/study, AC10/AC11, and the collection fixes (ADR-010, ADR-011). `cp4` is kept unchanged as the original record.

## 1. Value statement

This component enables **a farm advisor or farmer managing irrigated winter wheat in Uzbekistan** to **open one local page
each afternoon and see, per site, whether to consider or postpone irrigation tomorrow, why, and how fresh the data are** by
**an automatic pipeline (hourly collection → recovery → daily archive → features → rules → stored recommendations) served
through a validated local API and dashboard**, resulting in **a recommendation that always shows its numbers (projected
depletion vs RAW), its data source (snapshot hash, receipt time, code version) and an honest REVIEW state when data are
missing, stale or implausible – with a measured agreement between forecast-based and later-corrected advice**.

## 2. What changed since Checkpoint 3

| Area | Change |
|---|---|
| API | `api.py` (FastAPI): `/api/health`, `/sites`, `/ruleset`, `/recommendations`, `/recommendations/{site}/{date}` (with provenance), `/live/{site}`, `POST /preview`, `POST /collect`, `POST /advise`, `/quality`, `/agreement`, `/model-comparison`; added 2026-12-01: `/study`, `/forecast/{site}` (newest snapshot + provenance), `/runs`, `/runs/summary`, `/runs/{id}` (data log) |
| Dashboard | `web/index.html` – no external scripts or fonts; light/dark; shows tomorrow's advice per site, stored recommendations, what-if preview, data quality, rule parameters |
| Dashboard update (2026-12-01) | **Overview:** interactive map of the 14 regions (geoBoundaries/OSM, ODbL, embedded) with the four study regions tinted by tomorrow's advice and zoom-in per site; one-sentence finding; water balance as an equation; 72-h ET0/rain and soil-water charts; provenance panel (snapshot, SHA-256, code version); study timeline and usable days per site; pipeline diagram; slider what-if. **Data log (`#data`):** every collected/committed/stored response with hourly collection record, filterable table, per-run hourly values, quality issues and CSV download. WCAG 2.2 AA basics (skip link, focus, landmarks, reduced motion) |
| Automation | scheduler adds `advise` at 07:10 and 13:10 UTC (just after the 18:00 Tashkent cutoff); `docker compose up` starts db + collector + api |
| Live preview | `advise.live_decision`: same rules and the same R0 checks on the newest snapshot; staleness measured against *now*; never stored, never used for evaluation |
| Agreement metric | share of site-days where forecast-basis advice equals later-version advice, with a date-block bootstrap interval |
| Security | binds to 127.0.0.1; inputs validated (422), unknown site/date (404); no key, token or user data; HTML output escapes all text |

## 3. Acceptance criteria and verification

| # | Criterion | Verified by (`tests/test_api.py`) |
|---|---|---|
| AC1 | Dashboard and health respond; sites and rule parameters are served | `test_dashboard_and_health`, `test_sites_and_ruleset` |
| AC2 | What-if preview returns the rule decision with its numbers | `test_preview_returns_decision_with_numbers` |
| AC3 | Malformed input → 422; well-formed but implausible input → REVIEW (not a crash) | `test_preview_rejects_invalid_input` (5 cases), `test_implausible_but_well_formed_input_goes_to_review_not_error` |
| AC4 | A stored recommendation is served with inputs and provenance (hash, receipt ≤ cutoff, attribution) | `test_stored_recommendations_and_detail_with_provenance` |
| AC5 | Unknown site/date/format → 404/422, never a 500 | `test_not_found_and_bad_input_errors` |
| AC6 | Live advice uses the newest snapshot, flags STALE > 6 h and MISSING | `test_live_advice_uses_newest_snapshot_and_flags_staleness` |
| AC7 | Quality, agreement (with CI) and model-comparison endpoints | `test_quality_agreement_and_model_comparison` |
| AC8 | **End to end (T11):** a *new* record is collected through the API, stored idempotently with provenance, becomes a feature after the cutoff, becomes a stored recommendation, and is retrieved with the same run hash | `test_end_to_end_new_record_to_recommendation` |
| AC9 | Scheduler contains the advise jobs at the right times | `tests/test_scheduler.py` |
| AC10 | Study window and newest forecast series are served with provenance; unknown site → 404, bad `hours` → 422 | `test_study_and_forecast_series_with_provenance` |
| AC11 | Data log: every run listed newest first with provenance and filters; one run returns all its hourly values and issues; bad filter → 422, unknown run/site → 404 | `test_data_log_lists_every_run_with_values_and_issues` |

Cumulative tests: > 160 (≥ 8 required for this checkpoint).

## 4. Independent test specification

* **Code:** `docker compose up -d db` · `python -m pytest -v` (~90 s, no internet).
* **System (needs internet):**
  ```bash
  docker compose up -d --build            # db + collector + api
  open http://127.0.0.1:8000/             # Windows: start http://127.0.0.1:8000/
  curl -s http://127.0.0.1:8000/api/live/Fergana | python -m json.tool
  curl -s -X POST http://127.0.0.1:8000/api/collect      # a new record, end to end
  curl -s http://127.0.0.1:8000/api/quality
  ```
  Without Docker: `python -m irrigation serve` (and `python -m irrigation run` in a second terminal).
* **Interactive API docs:** `http://127.0.0.1:8000/docs`. **Data log:** `http://127.0.0.1:8000/#data`.

## 5. Evidence register row

| Checkpoint | Deadline and full commit hash | Operational component and substantive change | Tests and verifiable results |
|---|---|---|---|
| 4 | `<< deadline >>` · `<< git rev-parse cp4 (40 chars) >>` | API + dashboard, live preview, advise jobs, agreement metric, compose service | `pytest` all green incl. end-to-end T11; screenshot of the dashboard `<< docs/evidence/dashboard.png >>` |

## 6. Known limitations

* Single-user local tool: no authentication, not hardened for the internet. Do not expose port 8000 publicly.
* The live preview uses the newest snapshot and is *not* the evaluated forecast-basis advice (that is stored only after the 18:00 cutoff).
* Rule parameters are assumptions for early-stage winter wheat on loam; replace them with field information before any real use.
* Recommendation is advice about the **next day** only; it does not plan irrigation amounts or schedules.
