
import pool from "./src/db/pool.js";

const result = await pool.query(`
  SELECT
    id,
    session_id,
    inside_temperature,
    outside_temperature,
    outside_humidity,
    voltage,
    cooling_level,
    device_connected,
    data_source,
    recorded_at
  FROM sensor_readings
  WHERE session_id = 1
  ORDER BY recorded_at DESC, id DESC
  LIMIT 3
`);

console.table(result.rows);
await pool.end();
