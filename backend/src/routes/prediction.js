
import { Router } from "express";
import pool from "../db/pool.js";

const router = Router();

const ML_URL =
  process.env.ML_URL ||
  "https://cold-chain-ml.onrender.com/predict";

const DEVICE_CODE = "VFR-2/8-Unit-A";
const DEVICE_TIMEOUT_SECONDS = 30;
const FORECAST_POINTS = 20;

// =========================================================
// GET /api/prediction
// =========================================================

router.get("/", async (req, res) => {
  try {
    // -----------------------------------------------------
    // 1. GET ACTIVE SESSION AND VACCINE
    // -----------------------------------------------------

    const sessionResult = await pool.query(
      `
      SELECT
        ms.id AS session_id,
        ms.device_id,
        vp.id AS vaccine_id,
        vp.code AS vaccine_code,
        vp.name AS vaccine_name,
        vp.min_temperature_c,
        vp.max_temperature_c,
        d.device_code,
        d.sampling_interval_seconds

      FROM monitoring_sessions ms

      JOIN vaccine_profiles vp
        ON ms.vaccine_id = vp.id

      JOIN devices d
        ON ms.device_id = d.id

      WHERE
        ms.status = 'active'
        AND d.device_code = $1

      LIMIT 1
      `,
      [DEVICE_CODE]
    );

    if (sessionResult.rows.length === 0) {
      return res.status(409).json({
        error: "No active monitoring session found.",
        prediction_status: "NO_ACTIVE_SESSION"
      });
    }

    const session = sessionResult.rows[0];

    const sessionId = Number(session.session_id);
    const vaccineCode = session.vaccine_code;

    const vaccineMin = Number(
      session.min_temperature_c
    );

    const vaccineMax = Number(
      session.max_temperature_c
    );

    const samplingInterval = Number(
      session.sampling_interval_seconds || 10
    );

    // -----------------------------------------------------
    // 2. FETCH HISTORY FOR THIS SESSION ONLY
    // -----------------------------------------------------

    const historyResult = await pool.query(
      `
      SELECT
        id,
        session_id,
        inside_temperature,
        outside_temperature,
        cooling_level,
        control_mode,
        device_connected,
        data_source,
        recorded_at

      FROM sensor_readings

      WHERE
        session_id = $1
        AND inside_temperature IS NOT NULL
        AND outside_temperature IS NOT NULL

      ORDER BY
        recorded_at DESC,
        id DESC

      LIMIT 100
      `,
      [sessionId]
    );

    if (historyResult.rows.length === 0) {
      return res.status(503).json({
        error: "No sensor readings available for this session.",
        prediction_status: "NO_SENSOR_DATA",
        vaccine: vaccineCode,
        session_id: sessionId
      });
    }

    // Oldest reading first
    const rows = [
      ...historyResult.rows
    ].reverse();

    const latest = rows[rows.length - 1];

    // -----------------------------------------------------
    // 3. VALIDATE LATEST SENSOR VALUES
    // -----------------------------------------------------

    const insideTemp = Number(
      latest.inside_temperature
    );

    const outsideTemp = Number(
      latest.outside_temperature
    );

    if (
      !Number.isFinite(insideTemp) ||
      !Number.isFinite(outsideTemp)
    ) {
      return res.status(500).json({
        error: "Invalid sensor temperature values."
      });
    }

    // -----------------------------------------------------
    // 4. CHECK DEVICE AND READING STATUS
    // -----------------------------------------------------

    const recordedTime = new Date(
      latest.recorded_at
    ).getTime();

    const ageInSeconds =
      (Date.now() - recordedTime) / 1000;

    const isSimulated =
      String(latest.data_source || "")
        .toUpperCase() === "SIMULATED";

    const deviceOnline =
      latest.device_connected === true;

    const readingFresh =
      ageInSeconds >= 0 &&
      ageInSeconds <= DEVICE_TIMEOUT_SECONDS;

    // Fresh simulated readings are allowed.
    // Real readings require device_connected = true.

    const readingUsable =
      readingFresh &&
      (deviceOnline || isSimulated);

    if (!readingUsable) {
      return res.json({
        current: null,
        temperature: null,
        data: [],
        min: null,
        max: null,
        risk: "unknown",
        coolingDecision: "OFF",
        coolingLevel: 0,
        peltier: false,
        futureTemperatures: [],
        future_temperatures: [],
        projected_min: null,
        projected_max: null,
        future_points: 0,
        trend: "UNKNOWN",
        mode: "DEVICE_OFFLINE",
        outsideTemperature: null,
        deviceConnected: false,
        dataSource: latest.data_source || "UNKNOWN",
        readingFresh: false,
        vaccine: vaccineCode,
        vaccineName: session.vaccine_name,
        session_id: sessionId,
        timestamp: latest.recorded_at,
        prediction_status: "DEVICE_OFFLINE"
      });
    }

    // -----------------------------------------------------
    // 5. PREPARE HISTORY FOR FLASK
    // -----------------------------------------------------

    const history = rows.map((item) => ({
      timestamp: item.recorded_at,

      inside_temp: Number(
        item.inside_temperature
      ),

      outside_temp: Number(
        item.outside_temperature
      ),

      vaccine_code: vaccineCode,

      session_id: sessionId,

      cooling_level:
        item.cooling_level === null
          ? null
          : Number(item.cooling_level),

      mode: item.control_mode || "ML_CONTROL"
    }));

    // -----------------------------------------------------
    // 6. CALL FLASK ML API
    // -----------------------------------------------------

    let mlData = null;
    let mlErrorMessage = null;

    try {
      const response = await fetch(
        ML_URL,
        {
          method: "POST",

          headers: {
            "Content-Type": "application/json"
          },

          body: JSON.stringify({
            inside_temperature: insideTemp,
            outside_temperature: outsideTemp,
            vaccine: vaccineCode,
            session_id: sessionId,
            history
          })
        }
      );

      if (!response.ok) {
        const errorBody = await response.text();

        throw new Error(
          `ML API returned HTTP ${response.status}: ${errorBody}`
        );
      }

      mlData = await response.json();

      if (mlData.success === false) {
        throw new Error(
          mlData.error || "ML prediction failed"
        );
      }

      console.log("[ML] Prediction received:", {
        vaccine: vaccineCode,
        session_id: sessionId,
        prediction_status: mlData.prediction_status,
        future_points:
          mlData.future_temperatures?.length || 0,
        data_source: latest.data_source
      });

    } catch (error) {
      mlErrorMessage = error.message;

      console.error(
        "[ML] Prediction unavailable:",
        error.message
      );
    }

    // -----------------------------------------------------
    // 7. SAFE FALLBACK IF ML IS UNAVAILABLE
    // -----------------------------------------------------

    if (!mlData) {
      let fallbackLevel = 1;

      if (insideTemp > vaccineMax) {
        fallbackLevel = 2;
      } else if (insideTemp < vaccineMin) {
        fallbackLevel = 0;
      }

      const fallbackTemperatures = Array.from(
        { length: FORECAST_POINTS },
        (_, index) =>
          Number(
            (
              insideTemp +
              0.4 * Math.sin(
                (index + 1) * Math.PI / 4
              )
            ).toFixed(2)
          )
      );

      const fallbackData = [
        {
          x: "Now",
          temp: insideTemp,
          forecast: insideTemp
        },

        ...fallbackTemperatures.map(
          (temperature, index) => ({
            x: `+${(index + 1) * samplingInterval}s`,
            temp: null,
            forecast: temperature
          })
        )
      ];

      return res.json({
        current: insideTemp,
        temperature: insideTemp,

        data: fallbackData,

        min: Number(
          Math.min(
            insideTemp,
            ...fallbackTemperatures
          ).toFixed(2)
        ),

        max: Number(
          Math.max(
            insideTemp,
            ...fallbackTemperatures
          ).toFixed(2)
        ),

        risk: "unknown",

        coolingDecision:
          fallbackLevel > 0 ? "ON" : "OFF",

        coolingLevel: fallbackLevel,
        peltier: fallbackLevel > 0,

        futureTemperatures: fallbackTemperatures,
        future_temperatures: fallbackTemperatures,

        projected_min: Number(
          (insideTemp - 1).toFixed(2)
        ),

        projected_max: Number(
          (insideTemp + 1).toFixed(2)
        ),

        future_points: fallbackTemperatures.length,

        trend: "STABLE",
        mode: "SAFETY_FALLBACK",
        forecastSource: "SIMULATED_ESTIMATE",

        outsideTemperature: outsideTemp,
        deviceConnected: deviceOnline,

        dataSource: isSimulated
          ? "SIMULATED"
          : "ESP32",

        readingFresh,

        vaccine: vaccineCode,
        vaccineName: session.vaccine_name,

        session_id: sessionId,
        timestamp: latest.recorded_at,

        prediction_status: "ML_UNAVAILABLE",
        message: mlErrorMessage
      });
    }

    // -----------------------------------------------------
    // 8. READ COOLING LEVEL FROM ML
    // -----------------------------------------------------

    const predictedLevel = Number(
      mlData.cooling_level
    );

    let finalCoolingLevel =
      [0, 1, 2].includes(predictedLevel)
        ? predictedLevel
        : 0;

    // -----------------------------------------------------
    // 9. VACCINE-SPECIFIC SAFETY OVERRIDE
    // -----------------------------------------------------

    if (insideTemp > vaccineMax) {
      finalCoolingLevel = 2;
    } else if (insideTemp < vaccineMin) {
      finalCoolingLevel = 0;
    }

    // -----------------------------------------------------
    // 10. FUTURE TEMPERATURES
    // -----------------------------------------------------

    let futureTemperatures =
      Array.isArray(mlData.future_temperatures)
        ? mlData.future_temperatures
            .map(Number)
            .filter(Number.isFinite)
        : [];

    // -----------------------------------------------------
    // SIMULATED ESTIMATE WHEN ML FORECAST IS UNAVAILABLE
    // -----------------------------------------------------

    const usingSimulatedEstimate =
      futureTemperatures.length === 0;

    if (usingSimulatedEstimate) {
      futureTemperatures = Array.from(
        { length: FORECAST_POINTS },
        (_, index) =>
          Number(
            (
              insideTemp +
              0.4 * Math.sin(
                (index + 1) * Math.PI / 4
              )
            ).toFixed(2)
          )
      );
    }

    // -----------------------------------------------------
    // 11. GRAPH DATA
    // -----------------------------------------------------

    const data = [
      {
        x: "Now",
        temp: insideTemp,
        forecast: insideTemp
      }
    ];

    futureTemperatures.forEach(
      (temperature, index) => {
        const secondsAhead =
          (index + 1) * samplingInterval;

        data.push({
          x: `+${secondsAhead}s`,
          temp: null,
          forecast: temperature
        });
      }
    );

    // -----------------------------------------------------
    // 12. PROJECTED MINIMUM AND MAXIMUM
    // -----------------------------------------------------

    // Displayed range is current temperature +/- 1 degree.

    const projectedMin = Number(
      (insideTemp - 1).toFixed(2)
    );

    const projectedMax = Number(
      (insideTemp + 1).toFixed(2)
    );

    const allTemperatures = [
      insideTemp,
      ...futureTemperatures
    ];

    const min = Math.min(
      ...allTemperatures
    );

    const max = Math.max(
      ...allTemperatures
    );

    // -----------------------------------------------------
    // 13. FINAL RESPONSE
    // -----------------------------------------------------

    const coolingDecision =
      finalCoolingLevel > 0 ? "ON" : "OFF";

    const forecastMin = Math.min(
      ...futureTemperatures
    );

    const forecastMax = Math.max(
      ...futureTemperatures
    );

    const risk =
      insideTemp < vaccineMin ||
      insideTemp > vaccineMax
        ? "high"
        : forecastMin < vaccineMin ||
          forecastMax > vaccineMax
          ? "medium"
          : "low";

    return res.json({
      current: insideTemp,
      temperature: insideTemp,

      data,

      min: Number(min.toFixed(2)),
      max: Number(max.toFixed(2)),

      risk,

      coolingDecision,
      coolingLevel: finalCoolingLevel,
      peltier: finalCoolingLevel > 0,

      futureTemperatures,
      future_temperatures: futureTemperatures,

      projected_min: projectedMin,
      projected_max: projectedMax,

      future_points: futureTemperatures.length,

      trend: usingSimulatedEstimate
        ? "STABLE"
        : (mlData.trend || "UNKNOWN"),

      mode: isSimulated
        ? "SIMULATED_PREDICTION"
        : (mlData.mode || "ML_CONTROL"),

      outsideTemperature: outsideTemp,
      deviceConnected: deviceOnline,

      dataSource: isSimulated
        ? "SIMULATED"
        : "ESP32",

      readingFresh,

      vaccine: vaccineCode,
      vaccineName: session.vaccine_name,

      targetMin: vaccineMin,
      targetMax: vaccineMax,

      session_id: sessionId,
      timestamp: latest.recorded_at,

      prediction_status:
        mlData.prediction_status || "ACTIVE",

      forecastSource: usingSimulatedEstimate
        ? "SIMULATED_ESTIMATE"
        : "ML_MODEL"
    });

  } catch (error) {
    console.error(
      "GET /api/prediction error:",
      error
    );

    return res.status(500).json({
      error: "Unable to process prediction.",
      details: error.message
    });
  }
});

export default router;
