
import os
import pandas as pd
import psycopg2

from pathlib import Path
from dotenv import load_dotenv
from src.config import RAW_DATA_PATH


# --------------------------------------------------
# 1. LOAD BACKEND DATABASE ENVIRONMENT VARIABLES
# --------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent.parent
BACKEND_ENV_PATH = PROJECT_DIR / "backend" / ".env"

load_dotenv(BACKEND_ENV_PATH)


# --------------------------------------------------
# 2. VACCINE NAME NORMALIZATION
# --------------------------------------------------

VACCINE_MAPPING = {
    "BCG": "BCG",
    "OPV": "OPV",
    "HEPATITIS B": "HEPATITIS_B",
    "HEPATITIS_B": "HEPATITIS_B",
    "PENTAVALENT": "PENTAVALENT",
}


def normalize_vaccine_name(name):
    if pd.isna(name):
        return None

    normalized = str(name).strip().upper()

    return VACCINE_MAPPING.get(normalized)


# --------------------------------------------------
# 3. CONNECT TO POSTGRESQL
# --------------------------------------------------

def get_db_connection():

    required_variables = [
        "DB_HOST",
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
        "DB_PORT",
    ]

    missing = [
        variable
        for variable in required_variables
        if not os.getenv(variable)
    ]

    if missing:
        raise ValueError(
            f"Missing database environment variables: {missing}"
        )

    connection = psycopg2.connect(
        host=os.getenv("DB_HOST"),
        database=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        port=os.getenv("DB_PORT"),
        sslmode=os.getenv("DB_SSLMODE", "require"),
    )

    return connection


# --------------------------------------------------
# 4. EXPORT SENSOR READINGS
# --------------------------------------------------

def export_sensor_data():

    print("\nConnecting to PostgreSQL database...")

    connection = None

    try:
        connection = get_db_connection()

        query = """
        SELECT
            sr.id AS reading_id,
            sr.recorded_at AS timestamp,
            sr.session_id,
            sr.device_id,

            s.vaccine_id,
            vp.name AS vaccine_name,

            sr.inside_temperature AS inside_temp,
            sr.outside_temperature AS outside_temp,

            sr.cooling_level,
            sr.control_mode,

            sr.device_connected,
            sr.sensor_status,

            sr.data_source,
            sr.source_verified

        FROM sensor_readings sr

        JOIN monitoring_sessions s
            ON sr.session_id = s.id

        JOIN vaccine_profiles vp
            ON s.vaccine_id = vp.id

        JOIN devices d
            ON sr.device_id = d.id

        ORDER BY sr.recorded_at ASC;
        """

        print("Fetching sensor readings...")

        df = pd.read_sql_query(query, connection)

        if df.empty:
            print("No sensor readings found.")
            return

        print(f"Total database readings: {len(df)}")

        # ------------------------------------------
        # 5. NORMALIZE VACCINE INFORMATION
        # ------------------------------------------

        df["vaccine_code"] = df["vaccine_name"].apply(
            normalize_vaccine_name
        )

        # ------------------------------------------
        # 6. NORMALIZE TIMESTAMPS
        # ------------------------------------------

        df["timestamp"] = pd.to_datetime(
            df["timestamp"],
            errors="coerce",
            utc=True
        )

        # Convert to timezone-naive UTC timestamps.
        df["timestamp"] = (
            df["timestamp"].dt.tz_convert(None)
        )

        # ------------------------------------------
        # 7. VALIDATE NUMERIC SENSOR VALUES
        # ------------------------------------------

        numeric_columns = [
            "inside_temp",
            "outside_temp",
            "cooling_level",
        ]

        for column in numeric_columns:
            df[column] = pd.to_numeric(
                df[column],
                errors="coerce"
            )

        df["source_verified"] = (
            df["source_verified"]
            .fillna(False)
            .astype(bool)
        )

        df["data_source"] = (
            df["data_source"]
            .fillna("UNVERIFIED")
            .astype(str)
            .str.strip()
            .str.upper()
        )

        # ------------------------------------------
        # 8. VALIDATE REQUIRED FIELDS
        # ------------------------------------------

        required_columns = [
            "timestamp",
            "inside_temp",
            "cooling_level",
            "vaccine_id",
            "session_id",
            "vaccine_code",
        ]

        df = df.dropna(subset=required_columns)

        # Only valid cooling levels are accepted.
        df = df[df["cooling_level"].isin([0, 1, 2])]

        # Only recognized vaccine types are accepted.
        valid_vaccines = list(VACCINE_MAPPING.values())

        df = df[
            df["vaccine_code"].isin(valid_vaccines)
        ]

        # ------------------------------------------
        # 9. DETERMINE ML TRAINING ELIGIBILITY
        # ------------------------------------------

        df["ml_eligible"] = (
            (df["data_source"] == "VERIFIED") &
            (df["source_verified"] == True)
        )

        # IMPORTANT:
        # Do not change SIMULATED or UNVERIFIED records
        # into VERIFIED records here.
        #
        # All records remain in the exported CSV.
        # Only eligible records can enter ML training.

        # ------------------------------------------
        # 10. PREPARE FINAL EXPORT
        # ------------------------------------------

        export_columns = [
            "reading_id",
            "timestamp",
            "session_id",
            "device_id",
            "vaccine_id",
            "vaccine_name",
            "vaccine_code",
            "inside_temp",
            "outside_temp",
            "cooling_level",
            "control_mode",
            "device_connected",
            "sensor_status",
            "data_source",
            "source_verified",
            "ml_eligible",
        ]

        df = df[export_columns]

        # ------------------------------------------
        # 11. EXPORT CSV
        # ------------------------------------------

        os.makedirs(
            os.path.dirname(RAW_DATA_PATH),
            exist_ok=True
        )

        df.to_csv(
            RAW_DATA_PATH,
            index=False
        )

        # ------------------------------------------
        # 12. DISPLAY EXPORT SUMMARY
        # ------------------------------------------

        print("\n========== EXPORT SUMMARY ==========")

        print(f"Total exported readings: {len(df)}")

        print("\nData source distribution:")
        print(df["data_source"].value_counts())

        print("\nSource verification:")
        print(df["source_verified"].value_counts())

        print("\nML eligibility:")
        print(df["ml_eligible"].value_counts())

        print("\nVaccine distribution:")
        print(df["vaccine_code"].value_counts())

        print("\nExport location:")
        print(RAW_DATA_PATH)

        print("\nExport completed successfully!")

    except Exception as error:

        print("\nERROR exporting sensor data:")
        print(error)

        raise

    finally:

        if connection is not None:
            connection.close()

            print("\nDatabase connection closed.")


# --------------------------------------------------
# 13. MAIN
# --------------------------------------------------

if __name__ == "__main__":
    export_sensor_data()
