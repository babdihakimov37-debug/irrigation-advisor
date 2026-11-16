# ADR-005 – Rule engine in Checkpoint 3; test partition touched once

**Status:** accepted · **Date:** 2026-11-16

**Context.** The decision rules need only stored features, and Q-analyses (rule agreement, rain-term effect) need the
recommendation, so the rule engine and the `recommendations` table belong to analysis (CP3). The API/dashboard (CP4) only serves them.

**Decisions.**
1. `rules.py` is a pure function module (no I/O) so boundary behaviour is unit-testable; parameters live in `ruleset_parameters` (versioned) and every recommendation stores its inputs.
2. Depletion is rounded to 6 decimals before comparison with RAW and 0.70·RAW to avoid floating-point flips at the boundary.
3. R0 order MISSING → STALE → IMPLAUSIBLE (a stale snapshot is reported as stale even if a value is odd).
4. Development mode never loads the test partition (7–12 Dec). The final evaluation is logged in `evaluation_log`; a second run needs `--force-final` and is recorded as forced.
5. `analyze` refuses to run below the approved data targets instead of printing numbers from a too-small sample.

**Alternatives rejected.** Learning decision thresholds from data (not enough data, would hide assumptions); evaluating the test set repeatedly while tuning (leakage).
