# AI use record – Checkpoint 1 period (representative, dated)

> Keep this file truthful and add your own entries as you work. You must be able to explain and modify everything.

| Date | Tool | Purpose | Material contribution | How it was checked |
|---|---|---|---|---|
| 2026-11-12 | Claude (Anthropic, Sonnet 5.5) | Scaffolding of the Checkpoint 1 collection MVP from my approved proposal and the assessment brief | First version of `src/irrigation/*`, `migrations/001_init.sql`, `tests/*`, Docker/CI files, docs | Ran the 53 tests on PostgreSQL 16; mutation checks (disabled the duplicate check and the append-only trigger → tests failed as expected); ran the CLI end-to-end against a local mock API; reviewed schema constraints against proposal Section 10 |
| 2026-11-16 | Claude (Anthropic, Sonnet 5.5) | Checkpoint 2: archive/later-estimate retrieval, recovery job, quality queries S1/S2/S6, offline rebuild + checksums, scheduler jobs | `archive.py`, `later.py`, `aggregate.py`, `rebuild.py`, `queries.py`, `sql/S*.sql`, `scheduler.py`, tests | Tests (> 90); a defect in S2 (cutoff-hour window) was caught by my test, not by review, and fixed; Open-Meteo variable/endpoint names checked against the Open-Meteo source archive I supplied (`openapi/*.yml`) |
| 2026-11-16 | Claude (Anthropic, Sonnet 5.5) | Checkpoint 3: features, rule engine, statistics, models, robustness, figures, export | `features.py`, `rules.py`, `advise.py`, `dataset.py`, `stats.py`, `models.py`, `robustness.py`, `analysis.py`, `figures.py`, `export.py`, `migrations/003`, tests, `tests/synth.py` (synthetic data for tests only) | Tests; the leakage test exposed a wrong cutoff offset (13 h instead of 18 h) which I verified by hand (18:00 Tashkent = 13:00 UTC); statistical procedures checked on data with a known effect and on a null case; I must re-derive the rule arithmetic myself before the viva |
| 2026-11-16 | Claude (Anthropic, Sonnet 5.5) | Checkpoint 4: local API, dashboard, live preview, advise jobs, compose service, final documentation | `api.py`, `web/index.html`, `advise.live_decision/run_advise`, `scheduler.py`, `docker-compose.yml`, `tests/test_api.py` | Tests incl. an end-to-end test with a new record; I must open the dashboard on my machine with live data and check that it renders and that the numbers agree with `python -m irrigation query` |
| `<< date >>` | | `<< e.g. corrected X after live probe >>` | | |

Rejected/corrected AI suggestions: `<< add real examples as they happen, e.g. changed model, thresholds, ranges >>`
