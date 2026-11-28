# ADR-009 – Data-sufficiency gate scaled to the partitions being analysed (defect fix)

**Status:** accepted · **Date:** 2026-11-29 · **Type:** defect correction (no change to the approved target)

**Context.** `analyze` refuses to run unless the approved data target is met (CP3 AC7). The target in the proposal
(O1) is a *coverage* requirement over the whole window: ≥ 24 of 27 target dates per site and ≥ 96 of 108 site-days.
The gate applied these whole-window numbers to the **train + validation rows only** (development mode never loads the
test dates). Train + validation contain at most 19 dates × 4 sites = 76 site-days, so the gate could never pass and the
real analysis could never run. The tests did not show this because the synthetic study lowers the thresholds to 12/48.
Found on 2026-11-29 while re-checking the CP3 timeline against `config/study.json`.

**Decision.** Keep the approved coverage share (24/27 per site, 96/108 in total) and apply it to the planned dates of
the partitions being analysed (`dataset.required_counts`):

| Mode | Partitions | Planned dates | Required dates per site | Required site-days |
|---|---|---|---|---|
| development (`analyze`) | train + validation | 19 | ⌈24 × 19/27⌉ = 17 | ⌈96 × 19/27⌉ = 68 |
| final (`analyze --final`) | train + validation + test | 25 (embargo days excluded) | ⌈24 × 25/27⌉ = 23 | ⌈96 × 25/27⌉ = 89 |

The collection target O1 itself (≥ 96 usable site-days over all 27 dates) is unchanged and is still reported by
`python -m irrigation report`.

**Verification.** `tests/test_analysis.py`: `test_required_counts_translate_the_approved_target_to_each_mode`,
`test_real_thresholds_are_reachable_in_development_mode` (fails on the old code),
`test_insufficient_data_is_refused_with_the_real_thresholds` (train-only data → refused).

**Consequences.** With the shifted window (ADR-007) the development analysis becomes possible once ≥ 17 of the 19
train/validation dates per site have their later-version target, i.e. about 21–22 Dec (validation ends 19 Dec, archive
lag ≈ 2 days). The final test evaluation becomes possible about 28 Dec.
