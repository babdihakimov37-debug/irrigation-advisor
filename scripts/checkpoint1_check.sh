#!/usr/bin/env bash
# Clean-checkout verification for Checkpoint 1.  Usage:  bash scripts/checkpoint1_check.sh
# Needs: Python >= 3.10, git, a reachable PostgreSQL 16 (docker compose up -d db) and internet for the live step.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== commit under test =="; git rev-parse HEAD 2>/dev/null || echo "(not a git checkout)"
[ -f .env ] || cp .env.example .env
[ -d .venv ] || python -m venv .venv
if [ -f .venv/bin/activate ]; then . .venv/bin/activate; else . .venv/Scripts/activate; fi   # Linux/macOS or Windows (Git Bash)
pip install -q -r requirements-dev.txt
export CODE_VERSION="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
echo "== 1. automated tests =="; python -m pytest -q
echo "== 2. initialise database =="; python -m irrigation init-db
echo "== 3. live API probe (which variables does the model return?) =="
python -m irrigation probe --save "docs/evidence/probe_$(date +%F).json" || echo "probe reported a problem - see output"
echo "== 4. collect one new genuine record per site (live Open-Meteo API) =="; python -m irrigation collect
echo "== 5. retrieve it with provenance =="; python -m irrigation show --site Fergana --hours 6
echo "== 6. verify provenance (hash, raw file, manifest, row count) =="; python -m irrigation verify --site Fergana
echo "== 7. status =="; python -m irrigation status
