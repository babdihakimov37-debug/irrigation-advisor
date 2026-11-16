-- S5  Where does the forecast rain term change the advice? Class with rain (stored) vs class if rain were ignored.
-- Params: start, end, horizon, ruleset.  Forecast basis only (the rain input is a forecast).
WITH x AS (
    SELECT s.name AS site, r.target_date, r.recommendation AS with_rain, r.pe_mm, r.dr1_mm, r.dr1_no_rain_mm,
           CASE WHEN r.dr1_no_rain_mm >= round(r.raw_mm::numeric, 6) THEN 'CONSIDER IRRIGATION'
                WHEN r.dr1_no_rain_mm >= round((r.raw_mm * p.borderline_fraction)::numeric, 6) THEN 'REVIEW FIELD CONDITIONS'
                ELSE 'POSTPONE IRRIGATION' END AS without_rain
    FROM recommendations r
    JOIN sites s USING (site_id)
    JOIN ruleset_parameters p ON p.ruleset_version = r.ruleset_version
    WHERE r.basis = 'forecast' AND r.horizon_code = %(horizon)s AND r.ruleset_version = %(ruleset)s
      AND r.target_date BETWEEN %(start)s AND %(end)s AND r.dr1_mm IS NOT NULL
)
SELECT site, count(*) AS decided_days, count(*) FILTER (WHERE pe_mm > 0) AS days_with_effective_rain,
       count(*) FILTER (WHERE with_rain <> without_rain) AS days_where_rain_changed_advice,
       round(coalesce(avg(dr1_no_rain_mm - dr1_mm) FILTER (WHERE pe_mm > 0), 0)::numeric, 2) AS mean_depletion_saved_mm
FROM x GROUP BY site ORDER BY site;
