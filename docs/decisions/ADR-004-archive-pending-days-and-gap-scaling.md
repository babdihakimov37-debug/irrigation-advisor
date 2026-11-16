# ADR-004 – Archive days stay pending until complete; daily sums are gap-scaled
**Status:** accepted (Checkpoint 2)
**Context:** The Historical Weather (archive) endpoint publishes recent days with a delay, so the proposal's "retrieved at
12:00 on D+1" may return nulls for the most recent hours. The proposal also allows days with 22–23 valid hours (rule R0).
**Decision:**
1. A daily job requests a rolling window (default 10 days, only days inside the study window) for days that have **no**
   `later_estimates` row yet. A day becomes an estimate only when ≥ 22 of its 24 local-day hours have ET0; otherwise it stays
   *pending* (noted in `collection_runs.note`) and is requested again next day. `retrieved_at_utc` = receipt time of the first
   complete answer.
2. Estimates are immutable (trigger). Later revisions of the archive (ERA5T → ERA5) are therefore **not** propagated – the
   stored value is "the later version as first available", consistent with the forecast side being stored as first received.
3. Local day D = hours labelled 00:00–23:00 Asia/Tashkent (the provider's own daily convention). Sums over days with 22–23 valid
   hours are scaled to 24 h (mean × 24); `n_valid_hours` is always stored and R0 downgrades days with < 22.
**Alternatives rejected:** requesting exactly one day at 12:00 (would miss days when the archive lags); overwriting estimates
when the archive changes (breaks reproducibility).
