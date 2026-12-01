
import { Router } from "express";
import pool from "../db/pool.js";

const router = Router();

const DEVICE_CODE =
  process.env.DEVICE_CODE || "VFR-2/8-Unit-A";

const TIMEOUT_SECONDS = 30;

router.get("/", async (req, res) => {
  try {
    const result = await pool.query(
      `SELECT
         s.id AS session_id,
         v.name AS vaccine_name,
         v.min_temperature_c,
         v.max_temperature_c,
         r.id AS reading_id,
         r.inside_temperature,
         r.outside_temperature,
         r.outside_humidity,
         r.voltage,
         r.door_open,
         r.cooling_level,
         r.recorded_at,
         r.device_connected,
         r.data_source
       FROM monitoring_sessions s
       JOIN devices d ON d.id = s.device_id
       JOIN vaccine_profiles v ON v.id = s.vaccine_id
       LEFT JOIN LATERAL (
         SELECT *
         FROM sensor_readings
         WHERE session_id = s.id
         ORDER BY recorded_at DESC, id DESC
         LIMIT 1
       ) r ON TRUE
       WHERE d.device_code = $1
         AND s.status = 'active'
       LIMIT 1`,
      [DEVICE_CODE]
    );

    if (!result.rowCount) {
      return res.json({
        sessionId: null,
        vaccineName: null,
        insideTemperature: null,
        outsideTemperature: null,
        outsideHumidity: null,
        voltage: null,
        doorOpen: null,
        coolingLevel: 0,
        coolingOn: false,
        deviceConnected: false,
        readingFresh: false,
        readingAgeSeconds: null,
        dataSource: null,
        temperatureFailure: true,
        voltageFailure: true,
        doorFailure: true,
        recordedAt: null,
      });
    }

    const row = result.rows[0];

    if (!row.reading_id) {
      return res.json({
        sessionId: row.session_id,
        vaccineName: row.vaccine_name,
        minTemperature: Number(row.min_temperature_c),
        maxTemperature: Number(row.max_temperature_c),
        insideTemperature: null,
        outsideTemperature: null,
        outsideHumidity: null,
        voltage: null,
        doorOpen: null,
        coolingLevel: 0,
        coolingOn: false,
        deviceConnected: false,
        readingFresh: false,
        readingAgeSeconds: null,
        dataSource: null,
        temperatureFailure: true,
        voltageFailure: true,
        doorFailure: true,
        recordedAt: null,
      });
    }

    const ageSeconds = Math.max(
      0,
      (Date.now() - new Date(row.recorded_at).getTime()) / 1000
    );

    // Actual ESP32 connection status
    const connected =
      ageSeconds <= TIMEOUT_SECONDS &&
      row.device_connected === true;

    // Display saved readings even when they are simulated.
    const hasValue = (value) =>
      value !== null && value !== undefined;

    const insideTemperature = hasValue(row.inside_temperature)
      ? Number(row.inside_temperature)
      : null;

    const outsideTemperature = hasValue(row.outside_temperature)
      ? Number(row.outside_temperature)
      : null;

    const outsideHumidity = hasValue(row.outside_humidity)
      ? Number(row.outside_humidity)
      : null;

    const voltage = hasValue(row.voltage)
      ? Number(row.voltage)
      : null;

    const doorOpen = hasValue(row.door_open)
      ? row.door_open
      : null;

    const coolingLevel = Number(row.cooling_level ?? 0);

    return res.json({
      sessionId: row.session_id,
      vaccineName: row.vaccine_name,

      minTemperature: Number(row.min_temperature_c),
      maxTemperature: Number(row.max_temperature_c),

      insideTemperature,
      outsideTemperature,
      outsideHumidity,
      voltage,
      doorOpen,

      coolingLevel,
      coolingOn: coolingLevel > 0,

      // This indicates a real, recently connected ESP32.
      deviceConnected: connected,

      // Reading freshness is independent of device connection.
      readingFresh: ageSeconds <= TIMEOUT_SECONDS,
      readingAgeSeconds: Math.round(ageSeconds),
      dataSource: row.data_source || "UNKNOWN",

      temperatureFailure: insideTemperature === null,
      voltageFailure: voltage === null,
      doorFailure: doorOpen === null,

      recordedAt: row.recorded_at,
    });
  } catch (error) {
    console.error("GET /api/monitoring error:", error);

    return res.status(500).json({
      error: "Failed to fetch monitoring data",
    });
  }
});

export default router;
