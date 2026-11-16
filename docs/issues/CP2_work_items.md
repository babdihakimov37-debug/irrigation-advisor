# Checkpoint 2 work items (create as GitHub issues while implementing; reference in commits)

**#7 Requirement – Recovery of failed hourly collections (O1).** AC: only sites without a stored snapshot in the hour are
retried at :20/:35; failed attempts stay logged; no duplicates. Verification: `test_recover_collects_only_sites_that_failed`.
**#8 Requirement – Later-version retrieval (O1, O2).** AC: daily archive job, rolling look-back, ≥ 22 valid hours, immutable
estimates, ERA5-Land variant for RC2. Verification: `tests/test_archive.py`. Decision record: ADR-004.
**#9 Requirement – Quality monitoring (O1).** AC: S1 completeness, S2 freshness/usable, S6 issues; reproducible report vs data
target. Verification: `tests/test_queries.py`.
**#10 Defect – S2 cutoff-hour soil check used the wrong window.** Found by `test_s2_usable_when_fresh_complete_and_soil_present`
(expected usable=True, got False); fix: separate lateral subquery for the cutoff hour. Closed by the CP2 commit.
**#11 Requirement – Offline rebuild with checksums (O2).** AC: rebuilt DB has identical md5 per data table; tampered raw
files detected. Verification: `tests/test_rebuild.py`.
