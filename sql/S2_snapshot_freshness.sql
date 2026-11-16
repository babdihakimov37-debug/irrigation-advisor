-- S2  Snapshot freshness and coverage at each day-ahead cutoff (18:00 Asia/Tashkent on D-1 = 13:00 UTC).
-- Techniques: CTE, row_number() window, LATERAL join.   Params: start, end (target dates), model.
-- usable = snapshot exists, age <= 6 h (rule R0 STALE), >= 22 valid hours of ET0, precipitation and all three
--          soil layers for day D, and soil moisture available at the cutoff hour.
WITH targets AS (
    SELECT d::date AS target_date FROM generate_series(%(start)s::date, %(end)s::date, interval '1 day') AS d
), cut AS (
    SELECT s.site_id, s.name, t.target_date,
           (t.target_date::timestamp AT TIME ZONE 'Asia/Tashkent')                         AS day_start_utc,
           (((t.target_date - 1)::timestamp + time '18:00') AT TIME ZONE 'Asia/Tashkent')  AS cutoff_utc
    FROM sites s CROSS JOIN targets t
), ranked AS (
    SELECT c.*, r.run_id, r.received_at_utc,
           row_number() OVER (PARTITION BY c.site_id, c.target_date ORDER BY r.received_at_utc DESC) AS rn
    FROM cut c
    LEFT JOIN collection_runs r
           ON r.site_id = c.site_id AND r.endpoint = 'forecast' AND r.model = %(model)s
          AND r.status IN ('ok', 'partial') AND r.received_at_utc <= c.cutoff_utc
), latest AS (
    SELECT * FROM ranked WHERE rn = 1
)
SELECT l.name AS site, l.target_date, l.cutoff_utc, l.run_id, l.received_at_utc,
       round((extract(epoch FROM (l.cutoff_utc - l.received_at_utc)) / 3600.0)::numeric, 2) AS age_hours,
       c.n_et0, c.n_precip, c.n_soil, sc.soil_at_cutoff,
       (l.run_id IS NOT NULL
        AND l.cutoff_utc - l.received_at_utc <= interval '6 hours'
        AND c.n_et0 >= 22 AND c.n_precip >= 22 AND c.n_soil >= 22 AND sc.soil_at_cutoff) AS usable
FROM latest l
LEFT JOIN LATERAL (
    SELECT count(h.et0_fao_evapotranspiration) AS n_et0,
           count(h.precipitation)              AS n_precip,
           least(count(h.soil_moisture_0_to_7cm), count(h.soil_moisture_7_to_28cm),
                 count(h.soil_moisture_28_to_100cm)) AS n_soil
    FROM hourly_forecasts h
    WHERE h.run_id = l.run_id AND h.valid_time_utc >= l.day_start_utc
      AND h.valid_time_utc < l.day_start_utc + interval '24 hours'
) c ON true
CROSS JOIN LATERAL (
    -- the cutoff hour (13:00 UTC on D-1) lies outside the local day D, so it is checked separately
    SELECT EXISTS (
        SELECT 1 FROM hourly_forecasts h
        WHERE h.run_id = l.run_id AND h.valid_time_utc = l.cutoff_utc
          AND h.soil_moisture_0_to_7cm IS NOT NULL AND h.soil_moisture_7_to_28cm IS NOT NULL
          AND h.soil_moisture_28_to_100cm IS NOT NULL) AS soil_at_cutoff
) sc
ORDER BY l.name, l.target_date;
