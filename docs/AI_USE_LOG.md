# AI use record – Checkpoint 1 period (representative, dated)

> Keep this file truthful and add your own entries as you work. You must be able to explain and modify everything.

| Date | Tool | Purpose | Material contribution | How it was checked |
|---|---|---|---|---|
| 2026-11-12 | Claude (Anthropic, Sonnet 5.5) | Scaffolding of the Checkpoint 1 collection MVP from my approved proposal and the assessment brief | First version of `src/irrigation/*`, `migrations/001_init.sql`, `tests/*`, Docker/CI files, docs | Ran the 53 tests on PostgreSQL 16; mutation checks (disabled the duplicate check and the append-only trigger → tests failed as expected); ran the CLI end-to-end against a local mock API; reviewed schema constraints against proposal Section 10 |
| 2026-11-16 | Claude (Anthropic, Sonnet 5.5) | Checkpoint 2: archive/later-estimate retrieval, recovery job, quality queries S1/S2/S6, offline rebuild + checksums, scheduler jobs | `archive.py`, `later.py`, `aggregate.py`, `rebuild.py`, `queries.py`, `sql/S*.sql`, `scheduler.py`, tests | Tests (> 90); a defect in S2 (cutoff-hour window) was caught by my test, not by review, and fixed; Open-Meteo variable/endpoint names checked against the Open-Meteo source archive I supplied (`openapi/*.yml`) |
| `<< date >>` | | `<< e.g. corrected X after live probe >>` | | |

Rejected/corrected AI suggestions: `<< add real examples as they happen, e.g. changed model, thresholds, ranges >>`
