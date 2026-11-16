-- S6  Rejected or flagged values by type, variable and site.   Params: none.
SELECT s.name AS site, i.issue_type, coalesce(i.variable, '(whole response)') AS variable,
       count(*) AS n, count(*) FILTER (WHERE i.rejected) AS rejected,
       min(r.requested_at_utc) AS first_seen, max(r.requested_at_utc) AS last_seen
FROM data_quality_issues i
JOIN collection_runs r USING (run_id)
JOIN sites s USING (site_id)
GROUP BY s.name, i.issue_type, coalesce(i.variable, '(whole response)')
ORDER BY n DESC, s.name;
