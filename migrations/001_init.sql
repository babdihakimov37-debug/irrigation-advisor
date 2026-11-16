-- Checkpoint 1 schema: sites, collection_runs, hourly_forecasts, data_quality_issues.
-- All timestamps are stored in UTC (timestamptz). Local day = Asia/Tashkent (UTC+5, no DST).
-- Later checkpoints add: later_estimates, daily_features, recommendations, predictions, ruleset_parameters.

CREATE TABLE sites (
    site_id             SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name                TEXT         NOT NULL UNIQUE,
    region              TEXT         NOT NULL,
    latitude            NUMERIC(7,4) NOT NULL CHECK (latitude  BETWEEN  -90 AND  90),
    longitude           NUMERIC(7,4) NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    timezone            TEXT         NOT NULL,
    -- grid cell actually used by the provider (filled from the API response)
    grid_latitude       DOUBLE PRECISION CHECK (grid_latitude  BETWEEN  -90 AND  90),
    grid_longitude      DOUBLE PRECISION CHECK (grid_longitude BETWEEN -180 AND 180),
    grid_elevation_m    DOUBLE PRECISION,
    grid_updated_at_utc TIMESTAMPTZ
);

CREATE TABLE collection_runs (
    run_id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    site_id           SMALLINT    NOT NULL REFERENCES sites(site_id),
    endpoint          TEXT        NOT NULL CHECK (endpoint IN ('forecast', 'archive')),
    -- nominal collection slot (minute resolution). Retries of the same slot reuse it => idempotent.
    requested_at_utc  TIMESTAMPTZ NOT NULL,
    -- time the response was actually received (NULL if no response arrived). Version key of a snapshot.
    received_at_utc   TIMESTAMPTZ,
    request_url       TEXT        NOT NULL,
    params_json       JSONB       NOT NULL,
    model             TEXT        NOT NULL DEFAULT 'best_match',
    attempts          SMALLINT    NOT NULL DEFAULT 1 CHECK (attempts >= 1),
    http_status       INTEGER,
    status            TEXT        NOT NULL CHECK (status IN ('ok', 'partial', 'failed')),
    error_message     TEXT,
    response_sha256   CHAR(64)    CHECK (response_sha256 ~ '^[0-9a-f]{64}$'),
    raw_path          TEXT,
    n_rows            INTEGER     NOT NULL DEFAULT 0 CHECK (n_rows >= 0),
    n_missing_values  INTEGER     NOT NULL DEFAULT 0 CHECK (n_missing_values >= 0),
    n_rejected_values INTEGER     NOT NULL DEFAULT 0 CHECK (n_rejected_values >= 0),
    code_version      TEXT        NOT NULL,
    attribution       TEXT        NOT NULL,
    created_at_utc    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (site_id, endpoint, requested_at_utc),
    -- a stored snapshot must carry receipt time + response hash (provenance is mandatory)
    CONSTRAINT stored_run_has_provenance CHECK (
        status = 'failed' OR (received_at_utc IS NOT NULL AND response_sha256 IS NOT NULL AND n_rows > 0)
    ),
    CONSTRAINT failed_run_has_reason CHECK (status <> 'failed' OR error_message IS NOT NULL)
);
CREATE INDEX idx_runs_site_received ON collection_runs (site_id, received_at_utc DESC);

CREATE TABLE hourly_forecasts (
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
    CONSTRAINT valid_time_on_the_hour CHECK (date_trunc('hour', valid_time_utc) = valid_time_utc)
);
CREATE INDEX idx_hourly_valid_time ON hourly_forecasts (valid_time_utc);

-- Forecast rows are append-only: every forecast version must stay retrievable.
CREATE FUNCTION reject_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is not allowed: table is append-only', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$;
CREATE TRIGGER hourly_forecasts_no_update_delete
    BEFORE UPDATE OR DELETE ON hourly_forecasts
    FOR EACH ROW EXECUTE FUNCTION reject_change();
CREATE TRIGGER hourly_forecasts_no_truncate
    BEFORE TRUNCATE ON hourly_forecasts
    FOR EACH STATEMENT EXECUTE FUNCTION reject_change();

CREATE TABLE data_quality_issues (
    issue_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          BIGINT NOT NULL REFERENCES collection_runs(run_id) ON DELETE RESTRICT,
    issue_type      TEXT   NOT NULL CHECK (issue_type IN
                      ('out_of_range', 'non_numeric', 'all_null_variable', 'structural', 'http_error', 'network_error')),
    variable        TEXT,
    valid_time_utc  TIMESTAMPTZ,
    value           TEXT,
    detail          TEXT,
    rejected        BOOLEAN NOT NULL,
    created_at_utc  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_issues_run ON data_quality_issues (run_id);
