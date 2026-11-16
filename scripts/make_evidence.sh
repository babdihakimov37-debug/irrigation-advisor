#!/usr/bin/env bash
# Writes a dated evidence file for a checkpoint:  bash scripts/make_evidence.sh cp2
# Contains the exact commit, test results and (if the database is reachable) the collection report + checksums.
set -uo pipefail
cd "$(dirname "$0")/.."
CP="${1:-cp}"; OUT="docs/evidence/${CP}_$(date +%F).txt"
PY="${PYTHON:-python}"
{
  echo "checkpoint : $CP"
  echo "date (UTC) : $(date -u +%FT%TZ)"
  echo "commit     : $(git rev-parse HEAD 2>/dev/null || echo 'not a git checkout')"
  echo "dirty      : $(git status --porcelain 2>/dev/null | wc -l) changed files"
  echo "python     : $($PY --version 2>&1)"
  echo; echo "== pytest =="; $PY -m pytest -q 2>&1 | tail -15
  echo; echo "== irrigation status =="; $PY -m irrigation status 2>&1 | head -12
  echo; echo "== irrigation report =="; $PY -m irrigation report 2>&1 | head -40
  echo; echo "== table checksums =="; $PY -m irrigation checksum 2>&1 | head -8
} | tee "$OUT"
echo; echo "written: $OUT  (commit it AFTER the checkpoint commit hash is fixed; quote the hash in the checkpoint form)"
