
-- =========================================================
-- VACCINE COLD CHAIN MONITORING DATABASE
-- PostgreSQL
-- Migration: 001_initial_vaccine_cold_chain_schema
-- =========================================================

CREATE TABLE IF NOT EXISTS schema_migrations (
    migration_id TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =========================================================
-- 1. VACCINE PROFILES
-- =========================================================

CREATE TABLE IF NOT EXISTS vaccine_profiles (
    id BIGSERIAL PRIMARY KEY,
    code VARCHAR(32) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL UNIQUE,
    min_temperature_c NUMERIC(5,2) NOT NULL,
    max_temperature_c NUMERIC(5,2) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT vaccine_temperature_range_valid
        CHECK (min_temperature_c < max_temperature_c)
);

INSERT INTO vaccine_profiles
(code, name, min_temperature_c, max_temperature_c)
VALUES
    ('BCG', 'BCG', 2.00, 8.00),
    ('OPV', 'OPV', 5.00, 10.00),
    ('HEPATITIS_B', 'Hepatitis B', 8.00, 12.00),
    ('PENTAVALENT', 'Pentavalent', 0.00, 6.00)
ON CONFLICT (code) DO UPDATE SET
    name = EXCLUDED.name,
    min_temperature_c = EXCLUDED.min_temperature_c,
    max_temperature_c = EXCLUDED.max_temperature_c,
    is_active = TRUE;

-- =========================================================
-- 2. ESP32 DEVICE
-- =========================================================

CREATE TABLE IF NOT EXISTS devices (
    id BIGSERIAL PRIMARY KEY,
    device_code VARCHAR(100) NOT NULL UNIQUE,
    device_name VARCHAR(150),
    firmware_version VARCHAR(80),
    inside_sensor_type VARCHAR(40) NOT NULL DEFAULT 'DS18B20',
    outside_sensor_type VARCHAR(40) NOT NULL DEFAULT 'DHT22',
    cooling_hardware VARCHAR(80) NOT NULL DEFAULT 'Peltier',
    driver_type VARCHAR(80) NOT NULL DEFAULT 'TC402 MOSFET driver',
    sampling_interval_seconds INTEGER NOT NULL DEFAULT 10
        CHECK (sampling_interval_seconds > 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO devices (device_code, device_name)
VALUES ('VFR-2/8-Unit-A', 'Vaccine Cold-Chain Unit 01')
ON CONFLICT (device_code) DO NOTHING;

-- =========================================================
-- 3. MONITORING SESSIONS
-- =========================================================

CREATE TABLE IF NOT EXISTS monitoring_sessions (
    id BIGSERIAL PRIMARY KEY,
    device_id BIGINT NOT NULL REFERENCES devices(id),
    vaccine_id BIGINT NOT NULL REFERENCES vaccine_profiles(id),
    status VARCHAR(20) NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'completed', 'aborted')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at TIMESTAMPTZ,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT session_end_after_start
        CHECK (ended_at IS NULL OR ended_at >= started_at),
    CONSTRAINT session_id_device_unique UNIQUE (id, device_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS one_active_session_per_device
ON monitoring_sessions(device_id)
WHERE status = 'active';

CREATE INDEX IF NOT EXISTS monitoring_sessions_vaccine_started_idx
ON monitoring_sessions(vaccine_id, started_at DESC);

-- =========================================================
-- 4. SENSOR READINGS
-- =========================================================

CREATE TABLE IF NOT EXISTS sensor_readings (
    id BIGSERIAL PRIMARY KEY,
    session_id BIGINT NOT NULL,
    device_id BIGINT NOT NULL,

    inside_temperature NUMERIC(6,2) NOT NULL,
    outside_temperature NUMERIC(6,2),
    outside_humidity NUMERIC(6,2)
        CHECK (
            outside_humidity IS NULL
            OR outside_humidity BETWEEN 0 AND 100
        ),

    voltage NUMERIC(7,3),
    door_open BOOLEAN,

    cooling_level SMALLINT
        CHECK (cooling_level IS NULL OR cooling_level IN (0,1,2)),

    pwm_duty_cycle NUMERIC(5,2)
        CHECK (
            pwm_duty_cycle IS NULL
            OR pwm_duty_cycle BETWEEN 0 AND 100
        ),

    control_mode VARCHAR(20)
        CHECK (
            control_mode IS NULL
            OR control_mode IN (
                'ML_CONTROL',
                'MANUAL',
                'SAFETY',
                'PRE_COOLING'
            )
        ),

    device_connected BOOLEAN NOT NULL DEFAULT TRUE,
    sensor_status JSONB NOT NULL DEFAULT '{}'::JSONB,
    raw_payload JSONB,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Compatibility with existing monitoring API
    temperature NUMERIC(6,2)
        GENERATED ALWAYS AS (inside_temperature) STORED,

    humidity NUMERIC(6,2)
        GENERATED ALWAYS AS (outside_humidity) STORED,

    cooling_on BOOLEAN
        GENERATED ALWAYS AS (
            cooling_level IS NOT NULL AND cooling_level > 0
        ) STORED,

    CONSTRAINT sensor_reading_session_device_fk
        FOREIGN KEY (session_id, device_id)
        REFERENCES monitoring_sessions(id, device_id)
);

CREATE INDEX IF NOT EXISTS sensor_readings_session_time_idx
ON sensor_readings(session_id, recorded_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS sensor_readings_device_time_idx
ON sensor_readings(device_id, recorded_at DESC, id DESC);

-- =========================================================
-- 5. PWM CALIBRATION
-- =========================================================

CREATE TABLE IF NOT EXISTS cooling_level_calibrations (
    id BIGSERIAL PRIMARY KEY,
    device_id BIGINT NOT NULL REFERENCES devices(id),

    cooling_level SMALLINT NOT NULL
        CHECK (cooling_level IN (0,1,2)),

    pwm_duty_cycle NUMERIC(5,2)
        CHECK (
            pwm_duty_cycle IS NULL
            OR pwm_duty_cycle BETWEEN 0 AND 100
        ),

    is_calibrated BOOLEAN NOT NULL DEFAULT FALSE,
    calibrated_at TIMESTAMPTZ,
    calibration_notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (device_id, cooling_level),

    CHECK (
        (is_calibrated = FALSE AND pwm_duty_cycle IS NULL)
        OR
        (is_calibrated = TRUE
         AND pwm_duty_cycle IS NOT NULL
         AND calibrated_at IS NOT NULL)
    )
);

INSERT INTO cooling_level_calibrations
(device_id, cooling_level, is_calibrated)
SELECT d.id, levels.cooling_level, FALSE
FROM devices d
CROSS JOIN (VALUES (0), (1), (2))
AS levels(cooling_level)
WHERE d.device_code = 'VFR-2/8-Unit-A'
ON CONFLICT (device_id, cooling_level) DO NOTHING;

-- =========================================================
-- 6. COOLING ACTION HISTORY
-- =========================================================

CREATE TABLE IF NOT EXISTS cooling_actions (
    id BIGSERIAL PRIMARY KEY,
    session_id BIGINT NOT NULL
        REFERENCES monitoring_sessions(id),

    sensor_reading_id BIGINT
        REFERENCES sensor_readings(id),

    requested_level SMALLINT NOT NULL
        CHECK (requested_level IN (0,1,2)),

    applied_level SMALLINT
        CHECK (applied_level IS NULL OR applied_level IN (0,1,2)),

    pwm_duty_cycle NUMERIC(5,2)
        CHECK (
            pwm_duty_cycle IS NULL
            OR pwm_duty_cycle BETWEEN 0 AND 100
        ),

    command_source VARCHAR(20) NOT NULL DEFAULT 'ml'
        CHECK (
            command_source IN ('ml','manual','safety','fallback')
        ),

    reason TEXT,
    applied BOOLEAN NOT NULL DEFAULT FALSE,
    commanded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    applied_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS cooling_actions_session_time_idx
ON cooling_actions(session_id, commanded_at DESC);

-- =========================================================
-- 7. ML PREDICTIONS
-- =========================================================

CREATE TABLE IF NOT EXISTS ml_predictions (
    id BIGSERIAL PRIMARY KEY,
    session_id BIGINT NOT NULL
        REFERENCES monitoring_sessions(id),

    sensor_reading_id BIGINT
        REFERENCES sensor_readings(id),

    vaccine_id BIGINT NOT NULL
        REFERENCES vaccine_profiles(id),

    prediction_type VARCHAR(30) NOT NULL
        CHECK (prediction_type IN ('temperature','cooling_level')),

    predicted_temperature_c NUMERIC(6,2),
    future_temperatures JSONB,

    predicted_cooling_level SMALLINT
        CHECK (
            predicted_cooling_level IS NULL
            OR predicted_cooling_level IN (0,1,2)
        ),

    model_name VARCHAR(100) NOT NULL,
    model_version VARCHAR(80),
    model_metrics JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ml_predictions_session_time_idx
ON ml_predictions(session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ml_predictions_vaccine_type_time_idx
ON ml_predictions(vaccine_id, prediction_type, created_at DESC);

-- =========================================================
-- 8. ML MODEL REGISTRY
-- =========================================================

CREATE TABLE IF NOT EXISTS model_registry (
    id BIGSERIAL PRIMARY KEY,
    vaccine_id BIGINT NOT NULL
        REFERENCES vaccine_profiles(id),

    model_type VARCHAR(30) NOT NULL
        CHECK (model_type IN ('temperature','cooling_level')),

    model_version VARCHAR(80) NOT NULL,
    artifact_uri TEXT,
    training_rows BIGINT,
    metrics JSONB NOT NULL DEFAULT '{}'::JSONB,

    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (
            status IN (
                'pending',
                'training',
                'validated',
                'active',
                'retired',
                'failed'
            )
        ),

    trained_at TIMESTAMPTZ,
    activated_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (vaccine_id, model_type, model_version)
);

CREATE UNIQUE INDEX IF NOT EXISTS one_active_model_per_vaccine_type
ON model_registry(vaccine_id, model_type)
WHERE status = 'active';

-- Register 8 future models
INSERT INTO model_registry
(vaccine_id, model_type, model_version, status)
SELECT v.id, model_types.model_type, 'not-trained', 'pending'
FROM vaccine_profiles v
CROSS JOIN (VALUES ('temperature'), ('cooling_level'))
AS model_types(model_type)
ON CONFLICT (vaccine_id, model_type, model_version) DO NOTHING;

-- =========================================================
-- 9. DEVICE EVENTS
-- =========================================================

CREATE TABLE IF NOT EXISTS device_events (
    id BIGSERIAL PRIMARY KEY,
    device_id BIGINT NOT NULL REFERENCES devices(id),
    session_id BIGINT REFERENCES monitoring_sessions(id),

    event_type VARCHAR(80) NOT NULL,

    severity VARCHAR(20) NOT NULL DEFAULT 'info'
        CHECK (severity IN ('info','warning','critical')),

    message TEXT,
    event_data JSONB NOT NULL DEFAULT '{}'::JSONB,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS device_events_device_time_idx
ON device_events(device_id, occurred_at DESC);

-- =========================================================
-- 10. INVENTORY TRANSACTIONS
-- =========================================================

CREATE TABLE IF NOT EXISTS inventory_transactions (
    id BIGSERIAL PRIMARY KEY,

    vaccine_id BIGINT REFERENCES vaccine_profiles(id),
    vaccine VARCHAR(100) NOT NULL,

    transaction_type VARCHAR(10) NOT NULL
        CHECK (transaction_type IN ('in','out')),

    quantity INTEGER NOT NULL CHECK (quantity > 0),

    date_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    device_id VARCHAR(100) NOT NULL DEFAULT 'VFR-2/8-Unit-A',

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Link inventory transactions to vaccine profiles
CREATE OR REPLACE FUNCTION link_inventory_vaccine_profile()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.vaccine_id IS NOT NULL THEN

        SELECT name INTO NEW.vaccine
        FROM vaccine_profiles
        WHERE id = NEW.vaccine_id;

        IF NEW.vaccine IS NULL THEN
            RAISE EXCEPTION 'Unknown vaccine_id: %', NEW.vaccine_id;
        END IF;

    ELSE

        SELECT id, name
        INTO NEW.vaccine_id, NEW.vaccine
        FROM vaccine_profiles
        WHERE LOWER(name) = LOWER(TRIM(NEW.vaccine))
           OR LOWER(code) =
              LOWER(REPLACE(TRIM(NEW.vaccine), ' ', '_'));

        IF NEW.vaccine_id IS NULL THEN
            RAISE EXCEPTION 'Unsupported vaccine: %', NEW.vaccine;
        END IF;

    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS inventory_vaccine_profile_link
ON inventory_transactions;

CREATE TRIGGER inventory_vaccine_profile_link
BEFORE INSERT OR UPDATE OF vaccine, vaccine_id
ON inventory_transactions
FOR EACH ROW
EXECUTE FUNCTION link_inventory_vaccine_profile();

CREATE INDEX IF NOT EXISTS inventory_transactions_vaccine_time_idx
ON inventory_transactions(vaccine_id, date_time DESC);

-- =========================================================
-- 11. MIGRATION RECORD
-- =========================================================

INSERT INTO schema_migrations (migration_id)
VALUES ('001_initial_vaccine_cold_chain_schema')
ON CONFLICT (migration_id) DO NOTHING;

-- =========================================================
-- DATABASE SCHEMA CREATION COMPLETE
-- =========================================================
