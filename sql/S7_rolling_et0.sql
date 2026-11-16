-- S7  Rolling 3-day mean of the later-version ET0 per site (window frame) with the change against the previous day.
-- Params: start, end, source_model.
SELECT s.name AS site, l.target_date, round(l.et0_mm_day::numeric, 3) AS et0_mm_day,
       round((avg(l.et0_mm_day) OVER w)::numeric, 3) AS et0_rolling3_mm_day,
       round((l.et0_mm_day - lag(l.et0_mm_day) OVER (PARTITION BY l.site_id ORDER BY l.target_date))::numeric, 3) AS change_vs_prev_day
FROM later_estimates l
JOIN sites s USING (site_id)
WHERE l.source_model = %(source_model)s AND l.target_date BETWEEN %(start)s AND %(end)s
WINDOW w AS (PARTITION BY l.site_id ORDER BY l.target_date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
ORDER BY s.name, l.target_date;
