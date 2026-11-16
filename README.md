# Weather-Based Irrigation Advisory – Data Collection MVP (Checkpoint 1)

UDE5014CM Assessment 2 · Student: Abdihakimov Bahodir (5ITB02) · Module Leader: Sanjar Bekov

Educational prototype: Open-Meteo forecast snapshots → validated, provenance-stamped PostgreSQL records for four
irrigated-agriculture sites in Uzbekistan (Fergana, Gulistan, Samarkand, Urgench). All values are **model forecasts**,
not field measurements. This is not agronomic advice.

> Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0). Values are processed (stored per forecast
> snapshot; later aggregated to local days).

**What Checkpoint 1 delivers** – see [docs/CHECKPOINT1.md](docs/CHECKPOINT1.md) for the value statement, acceptance
criteria, test specification and evidence register.

| Capability | Where |
|---|---|
| Live acquisition path (Open-Meteo Forecast API, **no API key**) with retries/back-off | `src/irrigation/openmeteo.py` |
| Validation (structural, range, type); rejected values logged, never imputed | `src/irrigation/validation.py` |
| Provenance: request URL + params, receipt time, HTTP status, SHA-256, raw gzip file + manifest, git hash, attribution | `collection_runs`, `rawstore.py` |
| PostgreSQL 16 schema with keys, CHECK constraints, append-only forecasts | `migrations/001_init.sql` |
| Persistence + retrieval of new records | `collector.py`, `repository.py`, CLI `show` / `runs` / SQL |
| Automatic hourly collection (minute 05, Asia/Tashkent) | `scheduler.py`, `docker-compose.yml` |
| 53 automated tests (valid, invalid, boundary, duplicate, failure, persistence/provenance) | `tests/` |

## Quick start A – fully automatic (Docker)

```bash
cp .env.example .env
export CODE_VERSION=$(git rev-parse HEAD)        # stored with every snapshot
docker compose up -d --build                     # PostgreSQL 16 + collector service (hourly at :05)
docker compose logs -f collector                 # watch it collect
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
python -m irrigation run                                 # automatic hourly collection (foreground)
```

If `probe` reports a variable as `ALL NULL`, set `OPEN_METEO_MODEL` in `.env` to a model that provides it and re-run.
The one-shot version of all steps: `bash scripts/checkpoint1_check.sh`.

## Tests

```bash
docker compose up -d db          # tests use a throw-away schema inside this PostgreSQL
python -m pytest -v              # 53 tests, ~5 s
```
Set `TEST_DATABASE_URL` to use another PostgreSQL. Tests that need PostgreSQL are *skipped* (with a message) if it
is unreachable; CI (`.github/workflows/ci.yml`) runs them against a PostgreSQL 16 service.
`tests/fixtures/` holds **synthetic, clearly flagged** fixtures used for testing only – never for analysis.

## Retrieval with SQL

`psql "$DATABASE_URL" -f sql/checkpoint1_queries.sql` – newest snapshot per site, next 24 forecast hours in local
time, collection health, data-quality issues, provenance completeness (must return 0 rows).

## Layout

```
src/irrigation/   config, timeutil, sites, validation, openmeteo, rawstore, db, collector, repository, verify, scheduler, cli
migrations/       001_init.sql
sql/              checkpoint1_queries.sql
tests/            unit, integration (PostgreSQL), HTTP-client, end-to-end CLI, scheduler tests + synthetic fixtures
docs/             CHECKPOINT1.md, decisions/ (ADRs), issues/ (work items), AI_USE_LOG.md, evidence/
data/raw/         gzip raw responses + manifest.jsonl (created by the collector)
```

## Licence, fair use, privacy

Open-Meteo free API: non-commercial, fewer than 10,000 calls/day. This project makes 4 sites × 24 calls ≈ 96 calls/day
(plus a once-a-day archive call from Checkpoint 2). No API key, no personal data, no secrets – only a local-only example
password in `.env.example`.
