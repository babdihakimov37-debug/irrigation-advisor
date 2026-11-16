# Checkpoint 1 work items (create these as real GitHub issues BEFORE/WHILE implementing – never retroactively)

The brief requires an evidence chain: requirement/defect/decision → issue with acceptance criteria → commit/PR →
verification → closure. Create the issues in GitHub now, reference them in commit messages (`Refs #n`, `Closes #n`).

**#1 Requirement – Live acquisition path (O1).** AC: `collect` stores one snapshot per site with 96 hourly rows;
retries on 429/5xx; every failed request logged. Verification: `tests/test_http_client.py`, `test_collection.py`.
**#2 Requirement – Validation and data-quality log (O2).** AC: RH>100, negative precipitation, non-numeric values rejected
and logged; structural faults fail the run without storing rows. Verification: `tests/test_validation.py`.
**#3 Requirement – Traceable database (O2).** AC: every stored row traceable to receipt time, request URL, SHA-256,
code version; forecast rows append-only; CHECKs enforced in SQL. Verification: `test_forecast_rows_are_append_only`,
`test_verify_detects_modified_raw_file`.
**#4 Requirement – Automatic hourly collection and idempotence (O1).** AC: slot hh:05, no duplicates on retry, service
survives a failed round. Verification: `test_scheduler.py`, `test_same_slot_twice...`.
**#5 Decision – Receipt time as snapshot version key (ADR-001)** and **#6 Decision – Validation policy (ADR-002)**.
