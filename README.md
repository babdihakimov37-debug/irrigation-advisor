# Weather-Based Irrigation Advisory – day-ahead irrigation decision support (Checkpoint 4, integrated system)

UDE5014CM Assessment 2 · Student: Abdihakimov Bahodir (5ITB02) · Module Leader: Sanjar Bekov

Educational prototype: Open-Meteo forecast snapshots → validated, provenance-stamped PostgreSQL records for four
irrigated-agriculture sites in Uzbekistan (Fergana, Gulistan, Samarkand, Urgench). All values are **model forecasts**,
not field measurements. This is not agronomic advice.

> Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0). Values are processed (stored per forecast
> snapshot; later aggregated to local days).

**Stages:** [CP1](docs/CHECKPOINT1.md) collection MVP · [CP2](docs/CHECKPOINT2.md) reliability, later-version retrieval, quality monitoring, offline rebuild ·
[CP3](docs/CHECKPOINT3.md) features, rules, statistics, models, robustness · [CP4](docs/CHECKPOINT4.md) API + dashboard, end to end.
Each stage is a git tag (`git checkout cp1` … `cp4`) that runs independently; `cp3.1` and `cp4.1` are corrected tags for the fixes made after real collection began (see CHECKPOINT3/4).
Evidence: [checkpoint evidence register](docs/EVIDENCE_REGISTER.md) · [decision records](docs/decisions/) ·
[AI-use log](docs/AI_USE_LOG.md) · [report draft](docs/REPORT_DRAFT.md) · student guide in Uzbek: [YORIQNOMA_UZ](docs/YORIQNOMA_UZ.md).

| Capability | Where |
|---|---|
| Live acquisition path (Open-Meteo Forecast API, **no API key**) with retries/back-off | `src/irrigation/openmeteo.py` |
| Validation (structural, range, type); rejected values logged, never imputed | `src/irrigation/validation.py` |
| Provenance: request URL + params, receipt time, HTTP status, SHA-256, raw gzip file + manifest, git hash, attribution | `collection_runs`, `rawstore.py` |
| PostgreSQL 16 schema with keys, CHECK constraints, append-only forecasts | `migrations/001_init.sql` |
| Persistence + retrieval of new records | `collector.py`, `repository.py`, CLI `show` / `runs` / SQL |
| Automatic hourly collection (minute 05, Asia/Tashkent) | `scheduler.py`, `docker-compose.yml` |
| Recovery of failed hourly slots (:20, :35), daily archive retrieval → `later_estimates` | `collector.collect_missing`, `archive.py`, `later.py` |
| Quality monitoring S1 / S2 / S6, data-target progress report | `sql/`, `queries.py`, `irrigation report` |
| Offline rebuild from `data/raw` + md5 table checksums | `rebuild.py`, `irrigation rebuild / checksum` |
| Leakage-safe features, rule engine v1, hypothesis test, baseline + 2 models, robustness | `features.py`, `rules.py`, `stats.py`, `models.py`, `robustness.py`, `analysis.py` |
| Local API + dashboard, live preview, stored recommendations with provenance | `api.py`, `web/index.html` |
| Automated tests (valid, invalid, boundary, duplicate, failure, persistence/provenance, rebuild) | `tests/` |

## Collection without your computer (GitHub Actions)

`.github/workflows/collect.yml` runs hourly (slot :05 UTC; triggered at :05/:25/:45 because GitHub drops scheduled runs, the
first run collects and the others skip, [ADR-010](docs/decisions/ADR-010-redundant-collection-triggers.md)) on GitHub, collects the four sites from Open-Meteo (no key) and commits
the raw responses to `data/raw/`. Enable Actions in the repository (Settings → Actions → allow; Workflow permissions →
*Read and write*), push to the default branch, then run **Actions → collect → Run workflow** once. To analyse:
`git pull && python -m irrigation rebuild && python -m irrigation report`. Do not rewrite or backdate this history.
Study window: see `config/study.json` and [ADR-007](docs/decisions/ADR-007-study-window-shift-and-github-collection.md).

## Quick start A – fully automatic (Docker)

```bash
cp .env.example .env
export CODE_VERSION=$(git rev-parse HEAD)        # stored with every snapshot
docker compose up -d --build                     # PostgreSQL 16 + collector (hourly :05, recovery, archive, advise) + dashboard
docker compose logs -f collector                 # watch it collect
# dashboard + API:  http://127.0.0.1:8000/   (API docs: /docs)
```
The collector initialises the database, collects immediately (idempotent per hourly slot) and then every hour at
minute 05. Raw API responses accumulate in `data/raw/`; the database lives in the `pgdata` volume.
Stop with `docker compose down` (data are kept; add `-v` only to wipe the database).

## Quick start B – local Python (database from Docker or your own PostgreSQL 16)

```bash
python -m venv .venv && source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
docker compose up -d db                                  # or point DATABASE_URL at your PostgreSQL
export CODE_VERSION=$(git rev-parse HEAD)

python -m irrigation init-db                             # tables + the 4 sites
python -m irrigation probe --save docs/evidence/probe_$(date +%F).json   # confirm model/variables live
python -m irrigation collect                             # one new genuine record per site (live API)
python -m irrigation show --site Fergana --hours 12      # retrieve it, with full provenance
python -m irrigation verify --site Fergana               # hash / raw file / manifest / row count
python -m irrigation status
python -m irrigation collect-archive                     # later source version (stores only complete days)
python -m irrigation report                              # completeness S1, usable site-days S2, issues S6
python -m irrigation query S2                            # any named query (sql/S*.sql)
python -m irrigation checksum                            # row counts + md5 per data table
python -m irrigation rebuild                             # replay data/raw into the DB (offline, idempotent)
python -m irrigation run                                 # automatic: collect :05, recover :20/:35, archive 07:00Z, advise 07:10Z/13:10Z
python -m irrigation serve                               # dashboard + API on http://127.0.0.1:8000/
```

If `probe` reports a variable as `ALL NULL`, set `OPEN_METEO_MODEL` in `.env` to a model that provides it and re-run.
The one-shot version of all steps: `bash scripts/checkpoint1_check.sh`.

## Checkpoint 3 – analysis (needs collected data)

```bash
python -m irrigation collect-archive && python -m irrigation collect-archive --model era5
python -m irrigation build-features && python -m irrigation advise
python -m irrigation analyze --out reports            # stops with a message if data are insufficient
python -m irrigation analyze --out reports --final    # test partition: ONCE, after 12 Dec
```
Details: [docs/CHECKPOINT3.md](docs/CHECKPOINT3.md). Tests use a synthetic database (`tests/synth.py`) and never feed any result.

## Tests

```bash
docker compose up -d db          # tests use a throw-away schema inside this PostgreSQL
python -m pytest -v              # ~90 s (analysis tests use a synthetic database)
```
Set `TEST_DATABASE_URL` to use another PostgreSQL. Tests that need PostgreSQL are *skipped* (with a message) if it
is unreachable; CI (`.github/workflows/ci.yml`) runs them against a PostgreSQL 16 service.
`tests/fixtures/` holds **synthetic, clearly flagged** fixtures used for testing only – never for analysis.

## Retrieval with SQL

`psql "$DATABASE_URL" -f sql/checkpoint1_queries.sql` – newest snapshot per site, next 24 forecast hours in local
time, collection health, data-quality issues, provenance completeness (must return 0 rows).

## Layout

```
src/irrigation/   config, study, timeutil, sites, validation, openmeteo, rawstore, db, collector, archive, later, aggregate,
                  queries, rebuild, repository, verify, scheduler, cli | features, rules, advise, dataset, stats, models,
                  robustness, analysis, figures, export | api, web/index.html
config/           study.json (approved study design)
migrations/       001_init.sql, 002_archive_and_later.sql, 003_features_rules_predictions.sql
sql/              S1–S7 (+ checkpoint1_queries.sql)
tests/            unit, integration (PostgreSQL), HTTP-client, end-to-end CLI, scheduler tests + synthetic fixtures
docs/             CHECKPOINT1.md, decisions/ (ADRs), issues/ (work items), AI_USE_LOG.md, evidence/
data/raw/         gzip raw responses + manifest.jsonl (created by the collector)
```

## Licence, fair use, privacy

Open-Meteo free API: non-commercial, fewer than 10,000 calls/day. This project makes 4 sites × 24 calls ≈ 96 calls/day
(plus a few archive calls per day). No API key, no personal data, no secrets – only a local-only example
password in `.env.example`.
