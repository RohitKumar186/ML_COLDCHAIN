
import { Router } from "express";
import pool from "../db/pool.js";

const router = Router();

const DEVICE_CODE =
  process.env.DEVICE_CODE || "VFR-2/8-Unit-A";

// GET /api/sessions/active
router.get("/active", async (req, res) => {
  try {
    const result = await pool.query(
      `SELECT
         s.id,
         s.status,
         s.started_at,
         v.id AS vaccine_id,
         v.code AS vaccine_code,
         v.name AS vaccine_name,
         v.min_temperature_c,
         v.max_temperature_c,
         d.device_code
       FROM monitoring_sessions s
       JOIN vaccine_profiles v ON v.id = s.vaccine_id
       JOIN devices d ON d.id = s.device_id
       WHERE d.device_code = $1
         AND s.status = 'active'
       LIMIT 1`,
      [DEVICE_CODE]
    );

    res.json({ activeSession: result.rows[0] || null });
  } catch (error) {
    console.error("Get active session:", error.message);
    res.status(500).json({ error: "Failed to fetch active session" });
  }
});

// POST /api/sessions/start
router.post("/start", async (req, res) => {
  const { vaccineId, vaccineCode } = req.body;

  if (!vaccineId && !vaccineCode) {
    return res.status(400).json({
      error: "Provide vaccineId or vaccineCode"
    });
  }

  const client = await pool.connect();

  try {
    await client.query("BEGIN");

    const deviceResult = await client.query(
      `SELECT id, device_code
       FROM devices
       WHERE device_code = $1 AND is_active = TRUE`,
      [DEVICE_CODE]
    );

    if (!deviceResult.rowCount) {
      await client.query("ROLLBACK");
      return res.status(404).json({ error: "Device not found or inactive" });
    }

    const vaccineResult = await client.query(
      `SELECT id, code, name, min_temperature_c, max_temperature_c
       FROM vaccine_profiles
       WHERE is_active = TRUE
         AND (
           ($1::bigint IS NOT NULL AND id = $1)
           OR
           ($2::text IS NOT NULL AND UPPER(code) = UPPER($2))
         )
       LIMIT 1`,
      [vaccineId ? Number(vaccineId) : null, vaccineCode || null]
    );

    if (!vaccineResult.rowCount) {
      await client.query("ROLLBACK");
      return res.status(404).json({ error: "Vaccine profile not found" });
    }

    const device = deviceResult.rows[0];
    const vaccine = vaccineResult.rows[0];

    const existing = await client.query(
      `SELECT id, vaccine_id, status, started_at
       FROM monitoring_sessions
       WHERE device_id = $1 AND status = 'active'
       FOR UPDATE`,
      [device.id]
    );

    if (existing.rowCount) {
      const active = existing.rows[0];

      if (Number(active.vaccine_id) === Number(vaccine.id)) {
        await client.query("COMMIT");
        return res.json({
          message: "This vaccine already has an active session",
          session: active
        });
      }

      await client.query("ROLLBACK");
      return res.status(409).json({
        error: "Another vaccine monitoring session is already active. Stop it first."
      });
    }

    const result = await client.query(
      `INSERT INTO monitoring_sessions (device_id, vaccine_id)
       VALUES ($1, $2)
       RETURNING id, device_id, vaccine_id, status, started_at`,
      [device.id, vaccine.id]
    );

    await client.query("COMMIT");

    return res.status(201).json({
      message: "Monitoring session started",
      session: {
        ...result.rows[0],
        vaccine
      }
    });
  } catch (error) {
    await client.query("ROLLBACK");
    console.error("Start session:", error.message);

    if (error.code === "23505") {
      return res.status(409).json({
        error: "An active monitoring session already exists for this device"
      });
    }

    res.status(500).json({ error: "Failed to start monitoring session" });
  } finally {
    client.release();
  }
});

// POST /api/sessions/:id/stop
router.post("/:id/stop", async (req, res) => {
  try {
    const result = await pool.query(
      `UPDATE monitoring_sessions s
       SET status = 'completed', ended_at = NOW()
       FROM devices d
       WHERE s.device_id = d.id
         AND d.device_code = $1
         AND s.id = $2
         AND s.status = 'active'
       RETURNING s.id, s.status, s.started_at, s.ended_at`,
      [DEVICE_CODE, req.params.id]
    );

    if (!result.rowCount) {
      return res.status(404).json({
        error: "Active monitoring session not found"
      });
    }

    res.json({
      message: "Monitoring session stopped",
      session: result.rows[0]
    });
  } catch (error) {
    console.error("Stop session:", error.message);
    res.status(500).json({ error: "Failed to stop monitoring session" });
  }
});

export default router;
