# Checkpoint 1 – Data-Mining Lifecycle and Data Collection MVP (LO1, LO2)

**Approved scope:** `Project_proposal.docx` – *Weather-Based Irrigation Advisory and Decision Support System Using the
Open-Meteo API (educational prototype)*.
**Module Leader approval record (required by the brief):** `<< date and reference/route – fill in before submitting >>`

## 1. Value statement

This component enables **a farm advisor or farmer managing irrigated winter wheat in Uzbekistan** to **decide, each
evening, whether the weather forecast data behind an irrigation advisory are complete, fresh and trustworthy** by
**automatically collecting hourly Open-Meteo forecast snapshots for four sites into a validated PostgreSQL database in
which every value is traceable to a request URL, receipt time, response SHA-256 and code version**, resulting in
**96 hourly forecast rows per site per snapshot (4 sites × 24 snapshots/day ≈ 9,216 rows/day, ≈ 249,000 rows over the
27-day plan) where every rejected value is logged instead of silently used.**

Lifecycle position (LO1): business/stakeholder understanding and data understanding are fixed in the proposal;
**data collection and the first data preparation (validation)** are implemented here; modelling, evaluation and
deployment follow in Checkpoints 2–4.

## 2. Acceptance criteria

| # | Criterion | Verified by |
|---|---|---|
| AC1 | From a clean checkout, `pip install -r requirements-dev.txt` + a PostgreSQL 16 + `init-db` create the schema and the 4 sites | `test_four_sites_seeded...`, `test_cli_collect_show_verify_flow`, README quick start |
| AC2 | `collect` stores one **new** snapshot per site from the live API (96 hourly rows with default 1 past + 3 forecast days) | live demonstration; `test_collect_all_covers_all_four_sites` |
| AC3 | The new record is retrievable (`show`, `runs`, SQL) with receipt time, URL/params, HTTP status, SHA-256, raw path, code version, attribution | `test_new_record_is_saved_and_retrievable_with_provenance` |
| AC4 | Invalid values (RH > 100, negative precipitation, non-numeric, impossible soil moisture) are rejected, logged in `data_quality_issues`, never imputed; valid neighbours are kept | `test_invalid_values_rejected_logged...`, `test_invalid_values_are_rejected_and_logged` |
| AC5 | Re-collecting the same slot creates no duplicates and makes no API call | `test_same_slot_twice_does_not_duplicate...` |
| AC6 | HTTP 5xx / timeouts / bad bodies are retried, logged in `collection_runs`; earlier data remain; a DB error rolls back the whole snapshot | `test_http_500_is_logged...`, `test_network_error...`, `test_database_error_rolls_back...` |
| AC7 | Forecast rows are append-only; CHECK constraints hold even for direct SQL; provenance is mandatory for stored runs | `test_forecast_rows_are_append_only`, `test_database_check_constraints...`, `test_stored_run_without_provenance...` |
| AC8 | `verify` proves hash/raw file/manifest/row-count agreement and detects tampering | `test_verify_detects_modified_raw_file` |
| AC9 | `run` collects automatically at minute 05 every hour, catches up once on start, survives failed rounds | `test_scheduler.py`, `docker compose up` |
| AC10 | No API key, token, paid account or private service is needed | `.env.example`, Open-Meteo free tier |

## 3. Independent test specification

* **Purpose:** show that a new genuine record can be acquired, validated, saved with provenance and retrieved.
* **Inputs:** live responses of `https://api.open-meteo.com/v1/forecast` for the four site coordinates (variables:
  temperature_2m, relative_humidity_2m, wind_speed_10m, precipitation, shortwave_radiation,
  et0_fao_evapotranspiration, soil_moisture_0_to_7cm / 7_to_28cm / 28_to_100cm; `timezone=UTC`, `past_days=1`,
  `forecast_days=3`). For automated tests: synthetic fixtures + local mock HTTP server (flagged, test-only).
* **Expected outputs:** 4 rows in `collection_runs` (status `ok`/`partial`), 4 × 96 rows in `hourly_forecasts`, one raw
  `.json.gz` per run + `manifest.jsonl` lines, `verify` prints `PROVENANCE OK`.
* **Start commands:** `docker compose up -d db` · `python -m irrigation init-db`
* **Test commands:** `python -m pytest -v` · live: `bash scripts/checkpoint1_check.sh`
* **Three mandatory checks (brief):**
  valid input → `tests/test_validation.py::test_valid_fixture_passes_with_no_issues`;
  invalid input → `tests/test_validation.py::test_invalid_values_are_rejected_and_logged` and
  `tests/test_collection.py::test_invalid_values_rejected_logged_and_valid_rows_still_saved`;
  persistence/provenance → `tests/test_collection.py::test_new_record_is_saved_and_retrievable_with_provenance`.
* **Actual result (build environment, 2026-11-12):** `53 passed` on PostgreSQL 16.15, Python 3.12.
* **Actual result – live API run:** `<< paste the output of scripts/checkpoint1_check.sh here after running it on your computer >>`

## 4. Live demonstration script (marker view)

```bash
python -m irrigation collect                    # 4 lines: Fergana/Gulistan/Samarkand/Urgench  ok  run N, 96 hourly rows
python -m irrigation show --site Gulistan       # provenance block + next hours in Tashkent time
python -m irrigation verify --site Gulistan     # all PASS -> PROVENANCE OK
psql "$DATABASE_URL" -f sql/checkpoint1_queries.sql
```

## 5. Evidence register row (copy into the report/repository register)

| Checkpoint | Deadline and full commit hash | Operational component and substantive change | Tests and verifiable results |
|---|---|---|---|
| 1 | `<< Week-7 deadline >>` · `<< git rev-parse HEAD (40 chars), tag cp1 >>` | Collection MVP: Open-Meteo client with retries, validation, PostgreSQL schema (append-only, CHECKs), provenance (hash, raw gzip, manifest, git hash), retrieval CLI + SQL, hourly scheduler, Docker | 53 automated tests incl. valid/invalid/duplicate/failure/provenance; live `collect` → `show` → `verify` transcript |

## 6. Known limitations / next planned improvements

* Variable availability depends on the model: `probe` must be run live; if a variable is all-null, set `OPEN_METEO_MODEL`.
  (The build sandbox could not reach api.open-meteo.com, so this step must be confirmed on your machine.)
* Forecast API gives no model-run time; **receipt time is the version key** (proposal Section 7).
* Later-version (archive) retrieval, daily features, rule engine, split and models are Checkpoints 2–4.
* Checkpoint 2: completeness report (S1), freshness (S2), alerting on missed slots, more quarantine rules.
