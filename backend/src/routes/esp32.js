
import { Router } from "express";
import { timingSafeEqual } from "node:crypto";
import pool from "../db/pool.js";

const router = Router();

const DEVICE_CODE =
  process.env.DEVICE_CODE || "VFR-2/8-Unit-A";

const ESP32_DEVICE_TOKEN =
  process.env.ESP32_DEVICE_TOKEN || "";

const ML_URL =
  process.env.ML_URL || "http://127.0.0.1:5000/predict";

// Verify ESP32 bearer token
function isAuthenticatedDevice(req) {
  const authorization = req.get("Authorization") || "";
  const match = authorization.match(/^Bearer\s+(.+)$/i);

  if (!match || !ESP32_DEVICE_TOKEN) {
    return false;
  }

  const suppliedToken = Buffer.from(match[1]);
  const expectedToken = Buffer.from(ESP32_DEVICE_TOKEN);

  if (suppliedToken.length !== expectedToken.length) {
    return false;
  }

  return timingSafeEqual(suppliedToken, expectedToken);
}

// POST /api/esp32
// ESP32 -> Node.js -> Flask -> PostgreSQL
router.post("/", async (req, res) => {
  try {
    // 1. Authenticate device
    const authorization = req.get("Authorization") || "";
    const hasAuthorization = authorization.length > 0;

    if (hasAuthorization && !ESP32_DEVICE_TOKEN) {
      return res.status(503).json({
        success: false,
        error: "Device authentication is not configured on the server.",
      });
    }

    const authenticated = isAuthenticatedDevice(req);

    if (hasAuthorization && !authenticated) {
      return res.status(401).json({
        success: false,
        error: "Invalid ESP32 device authentication token.",
      });
    }

    const dataSource = authenticated ? "VERIFIED" : "SIMULATED";
    const sourceVerified = authenticated;

    // 2. Read sensor data
    const {
      inside_temperature,
      outside_temperature = null,
      humidity = null,
      voltage = null,
      power_present = true,
      door_open = null,
    } = req.body || {};

    if (
      inside_temperature === null ||
      inside_temperature === undefined ||
      !Number.isFinite(Number(inside_temperature))
    ) {
      return res.status(400).json({
        success: false,
        error: "A valid inside temperature is required.",
      });
    }

    const insideTemp = Number(inside_temperature);

    const outsideTemp =
      outside_temperature == null
        ? null
        : Number(outside_temperature);

    const humidityValue =
      humidity == null ? null : Number(humidity);

    const voltageValue =
      voltage == null ? null : Number(voltage);

    if (
      (outsideTemp !== null && !Number.isFinite(outsideTemp)) ||
      (humidityValue !== null &&
        (!Number.isFinite(humidityValue) ||
          humidityValue < 0 ||
          humidityValue > 100)) ||
      (voltageValue !== null && !Number.isFinite(voltageValue))
    ) {
      return res.status(400).json({
        success: false,
        error: "Invalid outside temperature, humidity, or voltage.",
      });
    }

    if (typeof power_present !== "boolean") {
      return res.status(400).json({
        success: false,
        error: "power_present must be a boolean.",
      });
    }

    if (
      door_open !== null &&
      typeof door_open !== "boolean"
    ) {
      return res.status(400).json({
        success: false,
        error: "door_open must be true, false, or null.",
      });
    }

    // 3. Find active session and selected vaccine
    const sessionResult = await pool.query(
      `SELECT
         s.id AS session_id,
         d.id AS device_id,
         d.device_code,
         v.id AS vaccine_id,
         v.name AS vaccine_name,
         v.min_temperature_c,
         v.max_temperature_c
       FROM monitoring_sessions s
       JOIN devices d ON d.id = s.device_id
       JOIN vaccine_profiles v ON v.id = s.vaccine_id
       WHERE d.device_code = $1
         AND s.status = 'active'
         AND d.is_active = TRUE
       LIMIT 1`,
      [DEVICE_CODE]
    );

    if (!sessionResult.rowCount) {
      return res.status(409).json({
        success: false,
        error:
          "No active monitoring session found. Start a vaccine session first.",
      });
    }

    const session = sessionResult.rows[0];

    const minTemp = Number(session.min_temperature_c);
    const maxTemp = Number(session.max_temperature_c);

    // 4. Safety fallback calculation
    let safetyLevel;
    let alert = null;

    if (insideTemp > maxTemp) {
      safetyLevel = 2;
      alert = "TEMPERATURE_ABOVE_RANGE";
    } else if (insideTemp < minTemp) {
      safetyLevel = 0;
      alert = "TEMPERATURE_BELOW_RANGE";
    } else {
      safetyLevel = 1;
    }

    // 5. Send sensor data to Flask API
    let coolingLevel = safetyLevel;
    let controlMode = "SAFETY";
    let mlStatus = "UNAVAILABLE";
    let mlDecision = null;
    let mlError = null;

    try {
      const vaccineName = String(session.vaccine_name)
        .toUpperCase()
        .replace(/\s+/g, "_");

      const mlResponse = await fetch(ML_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          vaccine: vaccineName,
          session_id: Number(session.session_id),
          inside_temperature: insideTemp,
          outside_temperature: outsideTemp,
          history: [],
        }),
        signal: AbortSignal.timeout(5000),
      });

      if (!mlResponse.ok) {
        throw new Error(
          `Flask returned HTTP ${mlResponse.status}`
        );
      }

      mlDecision = await mlResponse.json();

      const predictedLevel = Number(
        mlDecision.cooling_level
      );

      if (
        mlDecision.success !== true ||
        !Number.isInteger(predictedLevel) ||
        predictedLevel < 0 ||
        predictedLevel > 2
      ) {
        throw new Error(
          "Invalid cooling decision received from Flask"
        );
      }

      // Accept Flask decision for normal operation.
      coolingLevel = predictedLevel;
      controlMode = "ML_CONTROL";
      mlStatus = "SUCCESS";

      // Enforce temperature safety limits.
      if (insideTemp > maxTemp) {
        coolingLevel = 2;
        alert = "TEMPERATURE_ABOVE_RANGE";
      } else if (insideTemp < minTemp) {
        coolingLevel = 0;
        alert = "TEMPERATURE_BELOW_RANGE";
      }

    } catch (error) {
      console.error("[ML] Flask API error:", error.message);

      mlError = error.message;
      coolingLevel = safetyLevel;
      controlMode = "SAFETY";
      mlStatus = "FALLBACK";
    }

    // 6. Save sensor reading in PostgreSQL
    const insertResult = await pool.query(
      `INSERT INTO sensor_readings (
         session_id,
         device_id,
         inside_temperature,
         outside_temperature,
         outside_humidity,
         voltage,
         door_open,
         cooling_level,
         control_mode,
         device_connected,
         sensor_status,
         raw_payload,
         recorded_at,
         data_source,
         source_verified
       )
       VALUES (
         $1, $2, $3, $4, $5, $6, $7, $8, $9,
         $10, $11::jsonb, $12::jsonb, NOW(), $13, $14
       )
       RETURNING id, recorded_at`,
      [
        session.session_id,
        session.device_id,
        insideTemp,
        outsideTemp,
        humidityValue,
        voltageValue,
        door_open,
        coolingLevel,
        controlMode,
        authenticated,

        JSON.stringify({
          inside_temperature: true,
          outside_temperature: outsideTemp !== null,
          humidity: humidityValue !== null,
          voltage: voltageValue !== null,
          door: door_open !== null,
          power_present,
          data_source: dataSource,
          source_verified: sourceVerified,
        }),

        JSON.stringify(req.body),
        dataSource,
        sourceVerified,
      ]
    );

    const savedReading = insertResult.rows[0];

    // 7. Backend logs
    console.log("[ESP32] Reading saved:", {
      readingId: savedReading.id,
      sessionId: session.session_id,
      vaccine: session.vaccine_name,
      dataSource,
      sourceVerified,
      insideTemperature: insideTemp,
      requestedCoolingLevel: coolingLevel,
      controlMode,
      mlStatus,
    });

    // 8. Return response
    const coolingDecision =
      coolingLevel === 2
        ? "HIGH"
        : coolingLevel === 1
          ? "LOW"
          : "OFF";

    return res.status(201).json({
      success: true,
      message: "Sensor reading saved successfully.",

      reading_id: savedReading.id,
      session_id: session.session_id,
      vaccine: session.vaccine_name,

      inside_temperature: insideTemp,
      outside_temperature: outsideTemp,
      humidity: humidityValue,
      voltage: voltageValue,
      power_present,

      cooling_level: coolingLevel,
      cooling_decision: coolingDecision,

      control_mode: controlMode,
      ml_status: mlStatus,
      ml_error: mlError,

      data_source: dataSource,
      source_verified: sourceVerified,
      device_connected: authenticated,

      alert,
      pwm_duty_cycle: null,

      timestamp: savedReading.recorded_at,
    });

  } catch (error) {
    console.error("[ESP32] API error:", error);

    return res.status(500).json({
      success: false,
      error: "Unable to process ESP32 sensor data.",
    });
  }
});

export default router;
