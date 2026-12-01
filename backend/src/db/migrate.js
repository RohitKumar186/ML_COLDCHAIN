
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import pool from "./pool.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const runMigration = async () => {
  const client = await pool.connect();

  try {
    console.log("Connecting to PostgreSQL...");

    const schemaPath = path.join(__dirname, "schema.sql");
    const schema = fs.readFileSync(schemaPath, "utf8");

    await client.query("BEGIN");

    await client.query(schema);

    await client.query("COMMIT");

    console.log("Database schema created successfully!");
    console.log("Four vaccine profiles and eight model registrations are ready.");

  } catch (error) {
    await client.query("ROLLBACK");

    console.error("Database migration failed:", error.message);
    process.exitCode = 1;

  } finally {
    client.release();
    await pool.end();
  }
};

runMigration();
