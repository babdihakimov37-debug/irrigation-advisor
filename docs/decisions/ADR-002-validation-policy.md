# ADR-002 – Reject values, not whole snapshots (except structural faults)
**Status:** accepted (Checkpoint 1)
**Decision:** structural problems (missing `hourly`, length mismatch, duplicate/unparsable times, non-UTC offset, grid
cell > 1° from the site, API error body) → run `failed`, nothing stored, raw body kept. Value problems (non-numeric,
outside physical range) → that value stored as NULL, logged in `data_quality_issues` (`rejected = true`), run `partial`.
JSON `null` = missing (counted, not an error). **No imputation is performed**; the decision rules of Section 8
downgrade missing data to REVIEW FIELD CONDITIONS later.
**Why:** one bad hour should not discard 95 good ones, but nothing invalid may enter analysis. Ranges are enforced twice
(Python and PostgreSQL CHECK) so direct SQL inserts cannot bypass them.
