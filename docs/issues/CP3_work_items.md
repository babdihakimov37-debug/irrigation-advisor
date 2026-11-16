# Checkpoint 3 work items (create as GitHub issues, reference them in commits)

**#12 Requirement – Leakage-safe features (O2).** AC1/AC2 in CHECKPOINT3.md. Verification: `tests/test_features.py`, `tests/test_split.py`.
**#13 Requirement – Rule engine v1 with explicit failure handling (O3).** AC3. Verification: `tests/test_rules.py`.
**#14 Defect – day-ahead cutoff computed as 08:00 UTC instead of 13:00 UTC.** Found by the leakage test: the feature for 20 Nov chose
the previous day's snapshot (age > 6 h → unusable). Cause: `cutoff_hour_utc` added 13 h to local midnight instead of 18 h. Fix: +18 h.
Closed by the CP3 commit; regression covered by `test_every_feature_snapshot_arrived_before_its_cutoff`.
**#15 Requirement – Hypothesis test, baseline + 2 models, robustness (O3).** AC4–AC6, AC9. Verification: `tests/test_stats.py`, `tests/test_analysis.py`.
**#16 Requirement – Data-sufficiency gate and one-time final test (O3).** AC7/AC8. Verification: `tests/test_analysis.py`.
