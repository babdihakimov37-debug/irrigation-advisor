-- Checkpoint 3: leakage-safe daily features, versioned decision rules, recommendations, predictions, final-test log.

CREATE TABLE ruleset_parameters (
    ruleset_version   TEXT PRIMARY KEY,
    kc                DOUBLE PRECISION NOT NULL CHECK (kc > 0),
    zr_m              DOUBLE PRECISION NOT NULL CHECK (zr_m > 0),
    theta_fc          DOUBLE PRECISION NOT NULL CHECK (theta_fc > 0 AND theta_fc <= 1),
    theta_wp          DOUBLE PRECISION NOT NULL CHECK (theta_wp > 0),
    p_depletion       DOUBLE PRECISION NOT NULL CHECK (p_depletion > 0 AND p_depletion < 1),
    rain_threshold_mm DOUBLE PRECISION NOT NULL DEFAULT 5.0 CHECK (rain_threshold_mm >= 0),
    rain_efficiency   DOUBLE PRECISION NOT NULL DEFAULT 0.8 CHECK (rain_efficiency BETWEEN 0 AND 1),
    borderline_fraction DOUBLE PRECISION NOT NULL DEFAULT 0.70 CHECK (borderline_fraction > 0 AND borderline_fraction < 1),
    stale_hours       DOUBLE PRECISION NOT NULL DEFAULT 6.0 CHECK (stale_hours > 0),
    min_valid_hours   SMALLINT NOT NULL DEFAULT 22 CHECK (min_valid_hours BETWEEN 1 AND 24),
    et0_max_mm_day    DOUBLE PRECISION NOT NULL DEFAULT 15.0,
    sm_max            DOUBLE PRECISION NOT NULL DEFAULT 0.60,
    description       TEXT,
    created_at_utc    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT wilting_below_field_capacity CHECK (theta_wp < theta_fc)
);
-- Starting assumptions of the approved proposal (Section 3, adapted from FAO-56; re-check against Allen et al. 1998).
INSERT INTO ruleset_parameters (ruleset_version, kc, zr_m, theta_fc, theta_wp, p_depletion, description)
VALUES ('v1', 0.40, 0.50, 0.25, 0.12, 0.55,
        'Proposal Sections 3 and 8: early-stage winter wheat, loam, TAW 65 mm, RAW 35.75 mm');

CREATE TABLE daily_features (
    site_id            SMALLINT    NOT NULL REFERENCES sites(site_id),
    target_date        DATE        NOT NULL,
    horizon_code       TEXT        NOT NULL CHECK (horizon_code IN ('H1', 'H2')),
    run_id             BIGINT      NOT NULL REFERENCES collection_runs(run_id) ON DELETE RESTRICT,
    cutoff_utc         TIMESTAMPTZ NOT NULL,
    received_at_utc    TIMESTAMPTZ NOT NULL,
    age_hours          DOUBLE PRECISION NOT NULL CHECK (age_hours >= 0),
    n_valid_et0        SMALLINT NOT NULL CHECK (n_valid_et0 BETWEEN 0 AND 24),
    n_valid_precip     SMALLINT NOT NULL CHECK (n_valid_precip BETWEEN 0 AND 24),
    n_valid_soil       SMALLINT NOT NULL CHECK (n_valid_soil BETWEEN 0 AND 24),
    n_valid_temp       SMALLINT NOT NULL CHECK (n_valid_temp BETWEEN 0 AND 24),
    n_valid_rh         SMALLINT NOT NULL CHECK (n_valid_rh BETWEEN 0 AND 24),
    n_valid_wind       SMALLINT NOT NULL CHECK (n_valid_wind BETWEEN 0 AND 24),
    n_valid_sw         SMALLINT NOT NULL CHECK (n_valid_sw BETWEEN 0 AND 24),
    temp_mean_c        DOUBLE PRECISION,
    temp_max_c         DOUBLE PRECISION,
    temp_min_c         DOUBLE PRECISION,
    rh_mean_pct        DOUBLE PRECISION,
    wind_mean_ms       DOUBLE PRECISION,
    precip_mm          DOUBLE PRECISION CHECK (precip_mm >= 0),
    shortwave_sum_whm2 DOUBLE PRECISION CHECK (shortwave_sum_whm2 >= 0),
    et0_forecast_mm_day DOUBLE PRECISION CHECK (et0_forecast_mm_day >= 0),   -- provider forecast for D (comparator)
    et0_prev_day_mm    DOUBLE PRECISION CHECK (et0_prev_day_mm >= 0),         -- ET0 of D-1 in the same snapshot (persistence)
    sm_0_7_cutoff      DOUBLE PRECISION CHECK (sm_0_7_cutoff BETWEEN 0 AND 1),
    sm_7_28_cutoff     DOUBLE PRECISION CHECK (sm_7_28_cutoff BETWEEN 0 AND 1),
    sm_28_100_cutoff   DOUBLE PRECISION CHECK (sm_28_100_cutoff BETWEEN 0 AND 1),
    usable             BOOLEAN     NOT NULL,
    built_at_utc       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (site_id, target_date, horizon_code),
    -- LEAKAGE GUARD: a feature row may only use a snapshot received at or before its cutoff
    CONSTRAINT snapshot_received_not_after_cutoff CHECK (received_at_utc <= cutoff_utc)
);
CREATE INDEX idx_features_date ON daily_features (target_date);

CREATE TABLE recommendations (
    site_id           SMALLINT NOT NULL REFERENCES sites(site_id),
    target_date       DATE     NOT NULL,
    horizon_code      TEXT     NOT NULL CHECK (horizon_code IN ('H1', 'H2')),
    ruleset_version   TEXT     NOT NULL REFERENCES ruleset_parameters(ruleset_version),
    basis             TEXT     NOT NULL CHECK (basis IN ('forecast', 'later_version')),
    recommendation    TEXT     NOT NULL CHECK (recommendation IN
                        ('CONSIDER IRRIGATION', 'POSTPONE IRRIGATION', 'REVIEW FIELD CONDITIONS')),
    reason_code       TEXT     NOT NULL CHECK (reason_code IN
                        ('DEPLETION_AT_OR_ABOVE_RAW', 'ADEQUATE_MOISTURE', 'RAIN_FORECAST', 'BORDERLINE',
                         'MISSING', 'STALE', 'IMPLAUSIBLE')),
    theta_rz          DOUBLE PRECISION,
    dr0_mm            DOUBLE PRECISION,
    etc_mm            DOUBLE PRECISION,
    pe_mm             DOUBLE PRECISION,
    dr1_mm            DOUBLE PRECISION,
    dr1_no_rain_mm    DOUBLE PRECISION,
    raw_mm            DOUBLE PRECISION,
    run_id            BIGINT REFERENCES collection_runs(run_id) ON DELETE RESTRICT,
    inputs_json       JSONB    NOT NULL,
    created_at_utc    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (site_id, target_date, horizon_code, ruleset_version, basis),
    CONSTRAINT reason_matches_recommendation CHECK (
        (recommendation = 'CONSIDER IRRIGATION' AND reason_code = 'DEPLETION_AT_OR_ABOVE_RAW')
     OR (recommendation = 'POSTPONE IRRIGATION' AND reason_code IN ('ADEQUATE_MOISTURE', 'RAIN_FORECAST'))
     OR (recommendation = 'REVIEW FIELD CONDITIONS' AND reason_code IN ('BORDERLINE', 'MISSING', 'STALE', 'IMPLAUSIBLE'))),
    -- a decided (non-REVIEW-for-data) output always carries its numbers
    CONSTRAINT decided_has_numbers CHECK (
        reason_code IN ('MISSING', 'STALE', 'IMPLAUSIBLE') OR (dr1_mm IS NOT NULL AND raw_mm IS NOT NULL))
);
CREATE INDEX idx_reco_date ON recommendations (target_date);
CREATE TRIGGER recommendations_no_update_delete BEFORE UPDATE OR DELETE ON recommendations
    FOR EACH ROW EXECUTE FUNCTION reject_change();

CREATE TABLE predictions (
    site_id            SMALLINT NOT NULL REFERENCES sites(site_id),
    target_date        DATE     NOT NULL,
    horizon_code       TEXT     NOT NULL CHECK (horizon_code IN ('H1', 'H2')),
    model_name         TEXT     NOT NULL,
    model_version      TEXT     NOT NULL,          -- includes a hash of the exact dataset used
    predicted_et0_mm_day DOUBLE PRECISION NOT NULL CHECK (predicted_et0_mm_day >= -5),
    split_label        TEXT     NOT NULL CHECK (split_label IN ('train', 'validation', 'test', 'embargo')),
    artefact_sha256    CHAR(64),
    created_at_utc     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (site_id, target_date, horizon_code, model_name, model_version)
);

-- The test partition is "touched once": every final evaluation is logged; a second one needs --force-final.
CREATE TABLE evaluation_log (
    log_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind           TEXT NOT NULL CHECK (kind IN ('final_test')),
    data_sha256    CHAR(64) NOT NULL,
    n_test_rows    INTEGER NOT NULL,
    code_version   TEXT NOT NULL,
    forced         BOOLEAN NOT NULL DEFAULT false,
    results_json   JSONB NOT NULL,
    created_at_utc TIMESTAMPTZ NOT NULL DEFAULT now()
);
