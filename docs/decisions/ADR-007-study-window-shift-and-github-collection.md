# ADR-007 – Study window shifted by 14 days; collection on GitHub Actions

**Status:** accepted – Module Leader (Sanjar Bekov) approval reported by the student on 2026-11-29; written approval reference: `<< date, route (email/LMS), message subject >>` · **Date:** 2026-11-29

**Context.** Collection could only start on 2026-11-29, so the approved window (16 Nov–12 Dec) cannot be met: hourly snapshots cannot be recreated afterwards, and back-filling would misrepresent them.

**Decision.** Keep the design, shift every date by +14 days: train 30 Nov–14 Dec, embargo 15 and 20 Dec, validation 16–19 Dec, test 21–26 Dec (`config/study.json`). Targets (≥ 96 usable site-days, ≥ 24 per site) unchanged. Tests keep the original window (`tests/fixtures/study_original.json`, via `STUDY_CONFIG`).
Collection runs hourly in GitHub Actions (`.github/workflows/collect.yml`) so it does not depend on a personal computer; raw responses are committed as they arrive and the database is rebuilt with `python -m irrigation rebuild`.

**Consequences.** The archive lags real time (about 2 days; ERA5-Land about 5), so the last test days become analysable only around 28–31 Dec. First usable target day is 30 Nov (needs the snapshot received on 29 Nov before 18:00 Tashkent).
