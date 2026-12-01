
import { Router } from "express";
import pool from "../db/pool.js";

const router = Router();

const DEVICE_CODE =
  process.env.DEVICE_CODE || "VFR-2/8-Unit-A";

// GET /api/history
router.get("/", async (req, res) => {
  try {
    const sessionId = req.query.sessionId;

    // Find requested session or latest session
    const sessionResult = await pool.query(
      `SELECT
         s.id,
         s.vaccine_id
       FROM monitoring_sessions s
       JOIN devices d ON d.id = s.device_id
       WHERE d.device_code = $1
         AND ($2::bigint IS NULL OR s.id = $2::bigint)
       ORDER BY s.started_at DESC
       LIMIT 1`,
      [
        DEVICE_CODE,
        sessionId ? String(sessionId) : null,
      ]
    );

    if (!sessionResult.rowCount) {
      return res.json({
        sessionId: null,
        vaccineId: null,
        data: [],
        trainingData: [],
        events: [],
      });
    }

    const activeSession = sessionResult.rows[0];
    const activeSessionId = activeSession.id;
    const vaccineId = activeSession.vaccine_id;

    // Fetch sensor readings with ML provenance
    const readingsResult = await pool.query(
      `SELECT
         id,
         session_id,
         recorded_at,
         inside_temperature,
         outside_temperature,
         outside_humidity,
         voltage,
         cooling_level,
         door_open,
         data_source,
         source_verified
       FROM sensor_readings
       WHERE session_id = $1
       ORDER BY recorded_at ASC, id ASC`,
      [activeSessionId]
    );

    // Preserve existing frontend fields and add ML fields
    const data = readingsResult.rows.map((row) => {
      const verified =
        row.data_source === "VERIFIED" &&
        row.source_verified === true;

      return {
        time: new Date(row.recorded_at).toLocaleTimeString(
          "en-IN",
          {
            hour: "2-digit",
            minute: "2-digit",
          }
        ),

        temp: Number(row.inside_temperature),

        rh: row.outside_humidity == null
          ? null
          : Number(row.outside_humidity),

        voltage: row.voltage == null
          ? null
          : Number(row.voltage),

        // ML and training information
        timestamp: row.recorded_at,
        session_id: row.session_id,
        vaccine_id: vaccineId,

        inside_temperature: Number(row.inside_temperature),

        outside_temperature: row.outside_temperature == null
          ? null
          : Number(row.outside_temperature),

        cooling_level: row.cooling_level == null
          ? null
          : Number(row.cooling_level),

        data_source: row.data_source,
        source_verified: row.source_verified === true,
        ml_eligible: verified,
      };
    });

    // Only verified readings are exposed as eligible training candidates.
    // Additional quality and completeness checks remain necessary.
    const trainingData = data.filter(
      (row) => row.ml_eligible
    );

    // Fetch device events
    const eventsResult = await pool.query(
      `SELECT
         event_type,
         severity,
         message,
         occurred_at
       FROM device_events
       WHERE session_id = $1
       ORDER BY occurred_at DESC
       LIMIT 100`,
      [activeSessionId]
    );

    const events = eventsResult.rows.map((row) => ({
      time: new Date(row.occurred_at).toLocaleTimeString(
        "en-IN",
        {
          hour: "2-digit",
          minute: "2-digit",
        }
      ),
      title: row.event_type,
      detail: row.message || row.severity,
    }));

    return res.json({
      sessionId: activeSessionId,
      vaccineId,
      data,
      trainingData,
      events,
    });

  } catch (error) {
    console.error("GET /api/history error:", error);

    return res.status(500).json({
      error: "Unable to fetch monitoring history.",
    });
  }
});

export default router;
