
import { Router } from "express";
import pool from "../db/pool.js";

const router = Router();

// GET /api/inventory - Fetch all inventory transactions
router.get("/", async (req, res) => {
  try {
    const result = await pool.query(
      `SELECT
         id,
         vaccine_id AS "vaccineId",
         vaccine,
         quantity AS qty,
         transaction_type AS type,
         date_time AS time,
         device_id AS device
       FROM inventory_transactions
       ORDER BY date_time DESC, id DESC`
    );

    return res.json({
      success: true,
      count: result.rowCount,
      inventory: result.rows,
    });
  } catch (error) {
    console.error("GET inventory error:", error);
    return res.status(500).json({
      error: "Unable to fetch inventory.",
    });
  }
});

// POST /api/inventory - Add stock-in or stock-out transaction
router.post("/", async (req, res) => {
  const { vaccineId, vaccine, qty, type } = req.body;
  const quantity = Number(qty);

  if (!Number.isSafeInteger(quantity) || quantity <= 0) {
    return res.status(400).json({
      error: "Quantity must be a positive whole number.",
    });
  }

  if (!["in", "out"].includes(type)) {
    return res.status(400).json({
      error: "Transaction type must be 'in' or 'out'.",
    });
  }

  if (!vaccineId && !vaccine) {
    return res.status(400).json({
      error: "A vaccine ID or vaccine name is required.",
    });
  }

  const client = await pool.connect();

  try {
    await client.query("BEGIN");

    // Find and lock the vaccine profile
    const vaccineResult = await client.query(
      `SELECT id, name
       FROM vaccine_profiles
       WHERE is_active = TRUE
         AND (
           ($1::bigint IS NOT NULL AND id = $1)
           OR
           ($2::text IS NOT NULL AND
             (LOWER(name) = LOWER($2) OR LOWER(code) = LOWER($2)))
         )
       LIMIT 1
       FOR UPDATE`,
      [
        vaccineId ? Number(vaccineId) : null,
        vaccine || null,
      ]
    );

    if (!vaccineResult.rowCount) {
      await client.query("ROLLBACK");

      return res.status(404).json({
        error: "Vaccine profile not found.",
      });
    }

    const selected = vaccineResult.rows[0];

    // Calculate current available stock
    const stockResult = await client.query(
      `SELECT COALESCE(
         SUM(
           CASE
             WHEN transaction_type = 'in' THEN quantity
             WHEN transaction_type = 'out' THEN -quantity
           END
         ),
         0
       ) AS available
       FROM inventory_transactions
       WHERE vaccine_id = $1`,
      [selected.id]
    );

    const available = Number(stockResult.rows[0].available);

    // Prevent stock from becoming negative
    if (type === "out" && quantity > available) {
      await client.query("ROLLBACK");

      return res.status(400).json({
        success: false,
        error: `Insufficient stock. Only ${available} doses are available.`,
      });
    }

    // Save transaction
    const result = await client.query(
      `INSERT INTO inventory_transactions
         (vaccine_id, vaccine, transaction_type, quantity)
       VALUES ($1, $2, $3, $4)
       RETURNING
         id,
         vaccine_id AS "vaccineId",
         vaccine,
         quantity AS qty,
         transaction_type AS type,
         date_time AS time,
         device_id AS device`,
      [selected.id, selected.name, type, quantity]
    );

    await client.query("COMMIT");

    return res.status(201).json({
      success: true,
      transaction: result.rows[0],
    });
  } catch (error) {
    await client.query("ROLLBACK");
    console.error("POST inventory error:", error);

    return res.status(500).json({
      error: "Unable to save inventory transaction.",
    });
  } finally {
    client.release();
  }
});

// DELETE /api/inventory/:id - Delete an inventory transaction
router.delete("/:id", async (req, res) => {
  const id = Number(req.params.id);

  if (!Number.isSafeInteger(id) || id <= 0) {
    return res.status(400).json({
      error: "Invalid inventory record ID.",
    });
  }

  try {
    const result = await pool.query(
      `DELETE FROM inventory_transactions
       WHERE id = $1
       RETURNING id`,
      [id]
    );

    if (!result.rowCount) {
      return res.status(404).json({
        error: "Inventory record not found.",
      });
    }

    return res.json({
      success: true,
      deletedId: result.rows[0].id,
    });
  } catch (error) {
    console.error("DELETE inventory error:", error);

    return res.status(500).json({
      error: "Unable to delete inventory record.",
    });
  }
});

export default router;
