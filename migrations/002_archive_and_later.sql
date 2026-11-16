-- Checkpoint 2: later-version estimates (archive endpoint), richer run notes, slot key per model.

ALTER TABLE collection_runs ADD COLUMN note TEXT;

-- a forecast slot and an archive slot (or two archive models) may share the same minute
ALTER TABLE collection_runs DROP CONSTRAINT IF EXISTS collection_runs_site_id_endpoint_requested_at_utc_key;
ALTER TABLE collection_runs ADD CONSTRAINT collection_runs_slot_key
    UNIQUE (site_id, endpoint, model, requested_at_utc);

ALTER TABLE data_quality_issues DROP CONSTRAINT IF EXISTS data_quality_issues_issue_type_check;
ALTER TABLE data_quality_issues ADD CONSTRAINT data_quality_issues_issue_type_check CHECK (issue_type IN
    ('out_of_range', 'non_numeric', 'all_null_variable', 'structural', 'http_error', 'network_error'));

-- Hourly values returned by the Historical Weather (archive) endpoint: the "later source version".
CREATE TABLE hourly_archive (
    run_id                     BIGINT      NOT NULL REFERENCES collection_runs(run_id) ON DELETE RESTRICT,
    valid_time_utc             TIMESTAMPTZ NOT NULL,
    temperature_2m             DOUBLE PRECISION CHECK (temperature_2m BETWEEN -60 AND 60),
    relative_humidity_2m       DOUBLE PRECISION CHECK (relative_humidity_2m BETWEEN 0 AND 100),
    wind_speed_10m             DOUBLE PRECISION CHECK (wind_speed_10m BETWEEN 0 AND 100),
    precipitation              DOUBLE PRECISION CHECK (precipitation BETWEEN 0 AND 500),
    shortwave_radiation        DOUBLE PRECISION CHECK (shortwave_radiation BETWEEN 0 AND 1500),
    et0_fao_evapotranspiration DOUBLE PRECISION CHECK (et0_fao_evapotranspiration BETWEEN 0 AND 5),
    soil_moisture_0_to_7cm     DOUBLE PRECISION CHECK (soil_moisture_0_to_7cm BETWEEN 0 AND 1),
    soil_moisture_7_to_28cm    DOUBLE PRECISION CHECK (soil_moisture_7_to_28cm BETWEEN 0 AND 1),
    soil_moisture_28_to_100cm  DOUBLE PRECISION CHECK (soil_moisture_28_to_100cm BETWEEN 0 AND 1),
    PRIMARY KEY (run_id, valid_time_utc),
    CONSTRAINT archive_time_on_the_hour CHECK (date_trunc('hour', valid_time_utc) = valid_time_utc)
);
CREATE INDEX idx_archive_valid_time ON hourly_archive (valid_time_utc);
CREATE TRIGGER hourly_archive_no_update_delete BEFORE UPDATE OR DELETE ON hourly_archive
    FOR EACH ROW EXECUTE FUNCTION reject_change();
CREATE TRIGGER hourly_archive_no_truncate BEFORE TRUNCATE ON hourly_archive
    FOR EACH STATEMENT EXECUTE FUNCTION reject_change();

-- One row per (site, local target day, source): the modelled "truth" y(D) and later-version inputs.
-- Created the first time a complete day (>= 22 valid ET0 hours) is retrieved; never changed afterwards.
CREATE TABLE later_estimates (
    site_id              SMALLINT    NOT NULL REFERENCES sites(site_id),
    target_date          DATE        NOT NULL,
    source_model         TEXT        NOT NULL,
    run_id               BIGINT      NOT NULL REFERENCES collection_runs(run_id) ON DELETE RESTRICT,
    retrieved_at_utc     TIMESTAMPTZ NOT NULL,
    et0_mm_day           DOUBLE PRECISION NOT NULL CHECK (et0_mm_day BETWEEN 0 AND 30),
    temp_mean_c          DOUBLE PRECISION CHECK (temp_mean_c BETWEEN -60 AND 60),
    temp_max_c           DOUBLE PRECISION CHECK (temp_max_c BETWEEN -60 AND 60),
    temp_min_c           DOUBLE PRECISION CHECK (temp_min_c BETWEEN -60 AND 60),
    rh_mean_pct          DOUBLE PRECISION CHECK (rh_mean_pct BETWEEN 0 AND 100),
    wind_mean_ms         DOUBLE PRECISION CHECK (wind_mean_ms BETWEEN 0 AND 100),
    precip_mm            DOUBLE PRECISION CHECK (precip_mm >= 0),
    shortwave_sum_whm2   DOUBLE PRECISION CHECK (shortwave_sum_whm2 >= 0),
    sm_0_7_cutoff        DOUBLE PRECISION CHECK (sm_0_7_cutoff BETWEEN 0 AND 1),
    sm_7_28_cutoff       DOUBLE PRECISION CHECK (sm_7_28_cutoff BETWEEN 0 AND 1),
    sm_28_100_cutoff     DOUBLE PRECISION CHECK (sm_28_100_cutoff BETWEEN 0 AND 1),
    n_valid_hours_et0    SMALLINT    NOT NULL CHECK (n_valid_hours_et0 BETWEEN 0 AND 24),
    PRIMARY KEY (site_id, target_date, source_model)
);
CREATE INDEX idx_later_date ON later_estimates (target_date);
CREATE TRIGGER later_estimates_no_update_delete BEFORE UPDATE OR DELETE ON later_estimates
    FOR EACH ROW EXECUTE FUNCTION reject_change();
