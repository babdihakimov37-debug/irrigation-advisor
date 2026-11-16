-- S3  How wrong was the day-ahead provider ET0 forecast, compared with the later archived value?
-- Techniques: JOIN, aggregate, percentile_cont, FILTER.   Params: start, end, horizon, source_model.
SELECT s.name AS site,
       count(*)                                                                   AS n_days,
       round(avg(f.et0_forecast_mm_day - l.et0_mm_day)::numeric, 3)               AS bias_mm,
       round(avg(abs(f.et0_forecast_mm_day - l.et0_mm_day))::numeric, 3)          AS mae_mm,
       round(sqrt(avg(power(f.et0_forecast_mm_day - l.et0_mm_day, 2)))::numeric, 3) AS rmse_mm,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY abs(f.et0_forecast_mm_day - l.et0_mm_day)))::numeric, 3) AS median_abs_err_mm,
       round(max(abs(f.et0_forecast_mm_day - l.et0_mm_day))::numeric, 3)          AS max_abs_err_mm,
       count(*) FILTER (WHERE NOT f.usable)                                       AS unusable_days
FROM daily_features f
JOIN sites s USING (site_id)
JOIN later_estimates l ON l.site_id = f.site_id AND l.target_date = f.target_date AND l.source_model = %(source_model)s
WHERE f.horizon_code = %(horizon)s AND f.target_date BETWEEN %(start)s AND %(end)s
GROUP BY s.name
ORDER BY s.name;
