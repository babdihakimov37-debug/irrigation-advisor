-- Retrieval and monitoring queries for Checkpoint 1.  Run:  psql "$DATABASE_URL" -f sql/checkpoint1_queries.sql

-- Q1. Newest stored snapshot per site, with provenance (retrieval of newly collected records)
SELECT DISTINCT ON (s.site_id)
       s.name, r.run_id, r.requested_at_utc, r.received_at_utc, r.status, r.n_rows,
       r.response_sha256, r.code_version, r.model
FROM sites s JOIN collection_runs r USING (site_id)
WHERE r.status IN ('ok', 'partial')
ORDER BY s.site_id, r.received_at_utc DESC;

-- Q2. Next 24 forecast hours of the newest Fergana snapshot (local Tashkent time)
WITH latest AS (
    SELECT r.run_id FROM collection_runs r JOIN sites s USING (site_id)
    WHERE s.name = 'Fergana' AND r.status IN ('ok', 'partial')
    ORDER BY r.received_at_utc DESC LIMIT 1)
SELECT h.valid_time_utc AT TIME ZONE 'Asia/Tashkent' AS local_time,
       h.temperature_2m, h.precipitation, h.et0_fao_evapotranspiration, h.soil_moisture_0_to_7cm
FROM hourly_forecasts h JOIN latest USING (run_id)
WHERE h.valid_time_utc >= date_trunc('hour', now())
ORDER BY h.valid_time_utc LIMIT 24;

-- Q3. Collection health per site: stored / failed runs and rejected values (prototype of proposal queries S1/S6)
SELECT s.name,
       count(*) FILTER (WHERE r.status IN ('ok', 'partial')) AS stored_runs,
       count(*) FILTER (WHERE r.status = 'failed')           AS failed_runs,
       coalesce(sum(r.n_rejected_values), 0)                 AS rejected_values,
       max(r.received_at_utc)                                AS last_received
FROM sites s LEFT JOIN collection_runs r USING (site_id)
GROUP BY s.site_id, s.name ORDER BY s.site_id;

-- Q4. Data-quality issues by type and variable
SELECT issue_type, variable, count(*) AS n, bool_or(rejected) AS any_rejected
FROM data_quality_issues GROUP BY issue_type, variable ORDER BY n DESC;

-- Q5. Provenance completeness: must return 0 rows (every stored snapshot has receipt time, hash, code version)
SELECT run_id FROM collection_runs
WHERE status IN ('ok', 'partial')
  AND (received_at_utc IS NULL OR response_sha256 IS NULL OR code_version IS NULL OR raw_path IS NULL);
