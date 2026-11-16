-- S4  Distribution of recommendations and reasons per site and basis (window function for the within-site share).
-- Params: start, end, horizon, ruleset.
SELECT s.name AS site, r.basis, r.recommendation, r.reason_code, count(*) AS n_days,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY s.name, r.basis), 1) AS pct_of_site_basis
FROM recommendations r
JOIN sites s USING (site_id)
WHERE r.horizon_code = %(horizon)s AND r.ruleset_version = %(ruleset)s AND r.target_date BETWEEN %(start)s AND %(end)s
GROUP BY s.name, r.basis, r.recommendation, r.reason_code
ORDER BY s.name, r.basis, n_days DESC, r.reason_code;
