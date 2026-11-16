-- S1  Collection completeness: stored hourly snapshots versus the 24 expected per site and local day.
-- Techniques: generate_series, CROSS JOIN, LEFT JOIN, FILTER aggregation.   Params: start, end (local dates).
WITH days AS (
    SELECT d::date AS day FROM generate_series(%(start)s::date, %(end)s::date, interval '1 day') AS d
), slots AS (
    SELECT s.site_id, s.name, d.day,
           generate_series((d.day::timestamp AT TIME ZONE 'Asia/Tashkent'),
                           (d.day::timestamp AT TIME ZONE 'Asia/Tashkent') + interval '23 hours',
                           interval '1 hour') AS slot_hour
    FROM sites s CROSS JOIN days d
), per_hour AS (
    SELECT site_id, date_trunc('hour', requested_at_utc) AS slot_hour,
           count(*) FILTER (WHERE status IN ('ok', 'partial')) AS stored,
           count(*) FILTER (WHERE status = 'failed')           AS failed
    FROM collection_runs
    WHERE endpoint = 'forecast' AND model = %(model)s
    GROUP BY site_id, date_trunc('hour', requested_at_utc)
)
SELECT sl.name AS site, sl.day AS local_day,
       count(*)                                              AS expected,
       count(*) FILTER (WHERE coalesce(p.stored, 0) > 0)     AS collected,
       round(100.0 * count(*) FILTER (WHERE coalesce(p.stored, 0) > 0) / count(*), 1) AS completeness_pct,
       coalesce(sum(p.failed), 0)                            AS failed_attempts
FROM slots sl
LEFT JOIN per_hour p ON p.site_id = sl.site_id AND p.slot_hour = sl.slot_hour
GROUP BY sl.site_id, sl.name, sl.day
ORDER BY sl.site_id, sl.day;
