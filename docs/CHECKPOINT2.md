# Checkpoint 2 – Database Design, Reliable Collection and Data Quality (LO2)

Builds on [Checkpoint 1](CHECKPOINT1.md) (`git checkout cp1` still works independently).

## 1. Value statement

This component enables **a farm advisor or farmer managing irrigated winter wheat in Uzbekistan** to **judge, before any
analysis, whether each day-ahead decision has enough trustworthy data** by **hourly self-healing collection (recovery of
failed slots at :20/:35), a daily later-version (archive) retrieval, and quality/monitoring queries S1, S2 and S6 that count
usable site-days against the approved target (≥ 96 of 108, ≥ 24 of 27 per site)**, resulting in **a reproducible report that
names every missed hour, stale or incomplete snapshot and rejected value, and a database that can be rebuilt offline from
`data/raw` with identical table checksums**.

## 2. What changed since Checkpoint 1 (substantive diff)

| Area | Change |
|---|---|
| Schema (`migrations/002`) | `hourly_archive` (append-only), `later_estimates` (immutable, PK site/date/source), `collection_runs.note`, slot key now includes the model |
| Collection | One generic `Job` pipeline for forecast **and** archive; `collect_missing` (recovery); `collect_later` (rolling look-back, incomplete days stay pending) |
| Provenance | Manifest lines now carry full request metadata (`meta`) so `rebuild` can replay raw files; checksums independent of surrogate ids |
| Monitoring | `sql/S1` completeness, `sql/S2` freshness + coverage + usable flag, `sql/S6` quality issues; `report`, `query`, `checksum`, `rebuild`, `recover`, `collect-archive` commands |
| Automation | Scheduler runs `collect` (:05), `recover` (:20, :35), `archive` (daily 07:00 UTC = 12:00 Tashkent) |
| Config | `config/study.json` = approved study design (dates, split, targets) |
| Defect fixed during development | S2 first checked the cutoff-hour soil value inside the wrong time window (cutoff hour lies outside local day D); caught by `test_s2_usable_when_fresh_complete_and_soil_present` and fixed in `sql/S2_*.sql` |

## 3. Acceptance criteria

| # | Criterion | Verified by |
|---|---|---|
| AC1 | A failed hourly collection is retried in the same hour without creating duplicates; the failed attempt stays logged | `test_recover_collects_only_sites_that_failed` |
| AC2 | The archive endpoint is queried once per day per model, only when days are pending; incomplete days (< 22 valid ET0 hours) are not stored and are retried the next day | `test_incomplete_recent_day_stays_pending_then_completes_next_day`, `test_nothing_pending_means_no_api_call` |
| AC3 | Each later estimate (ET0, mean temperature, rain, soil at cutoff, n valid hours) is computed on the local-day convention and never modified | `test_complete_days_become_estimates_with_known_values`, `test_later_estimates_are_immutable`, `tests/test_aggregate.py` |
| AC4 | Invalid values in archive data are rejected and never enter an estimate | `test_invalid_archive_values_are_rejected_not_stored` |
| AC5 | S1 counts stored hourly slots per site/day; S2 chooses the latest snapshot **not after** the cutoff and flags stale (> 6 h), incomplete and soil-missing days | `tests/test_queries.py` (10 tests) |
| AC6 | Data-target progress is reproducible (`python -m irrigation report`) | `test_due_dates_and_progress`, `test_report_text_mentions_all_sections` |
| AC7 | Offline rebuild from `data/raw` reproduces row counts and md5 checksums; tampered raw files are detected | `tests/test_rebuild.py` |
| AC8 | Duplicate, invalid, edge-case input handled (cumulative ≥ 5 tests required by the brief – there are > 90) | whole suite |

## 4. Independent test specification

* **Start:** `docker compose up -d db` · `python -m irrigation init-db` (applies migrations 001 + 002)
* **Test:** `python -m pytest -v` (needs the local PostgreSQL; ~10 s)
* **Live reproduction (needs internet):**
  ```bash
  python -m irrigation collect            # forecast snapshots for 4 sites
  python -m irrigation collect-archive    # later-version retrieval (stores only complete days)
  python -m irrigation report             # S1 completeness, S2 usable site-days vs target, S6 issues
  python -m irrigation query S2 --limit 20
  python -m irrigation checksum           # md5 per table
  python -m irrigation rebuild            # replay data/raw into the DB; no-op when already complete
  ```
* **Reproducible quality result:** after ≥ 1 day of collection `report` prints per-site completeness (target ≥ 95 %) and usable
  site-days; the same numbers come from `psql -f sql/S1_collection_completeness.sql` with the params documented in the file.
* **Actual result (build environment):** see `docs/evidence/` (generated with `bash scripts/make_evidence.sh cp2`).
  `<< paste live report after a few days of collection >>`

## 5. Evidence register row

| Checkpoint | Deadline and full commit hash | Operational component and substantive change | Tests and verifiable results |
|---|---|---|---|
| 2 | `<< Week-8 deadline >>` · `<< git rev-parse cp2 (40 chars) >>` | Reliable collection (recovery, archive/later estimates), quality monitoring S1/S2/S6, offline rebuild with checksums, migration 002, study config | > 90 cumulative tests incl. duplicate/invalid/edge/failure; `report` + checksum transcript |

## 6. Known limitations / next improvements

* The archive publishes data with a delay; days stay *pending* until ≥ 22 hours exist (visible in `collection_runs.note`).
* Forecast snapshots cannot be back-filled (the forecast API has no history); a missed hour is a permanent gap, reported by S1.
* Alerting is a report, not a push notification (Checkpoint 4 dashboard shows the same figures).
