# ADR-001 – One immutable snapshot per (site, hourly slot)
**Status:** accepted (Checkpoint 1)
**Context:** The forecast API overwrites its numbers every model update and exposes no model-run time. The study
needs the forecast *as it was known at the 18:00 cutoff* (proposal Sections 7, 8, leakage test T6).
**Decision:** every call is a `collection_runs` row (version key = `received_at_utc`); its hourly rows are append-only
(trigger rejects UPDATE/DELETE/TRUNCATE); `UNIQUE(site_id, endpoint, requested_at_utc)` makes retries of a slot idempotent.
**Alternatives rejected:** upsert latest forecast per hour (destroys history → leakage risk); store only daily aggregates
(loses the hourly record the proposal calls the raw record).
**Consequences:** ≈ 250k rows over the study (small); every later feature can name the exact snapshot it used.
