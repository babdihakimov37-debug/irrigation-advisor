# ADR-003 – Provider default model, confirmed by a live probe
**Status:** accepted, **to be confirmed live** (Checkpoint 1)
**Decision:** use Open-Meteo `best_match` unless `OPEN_METEO_MODEL` is set. `python -m irrigation probe` requests all nine
variables for one site and reports any variable that comes back entirely null; the summary JSON is committed under
`docs/evidence/`. `model` and the full request URL are stored with every run (proposal Section 6.1).
