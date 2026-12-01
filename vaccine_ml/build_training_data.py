
import pandas as pd

from src.config import (
    RAW_DATA_PATH,
    VACCINES,
)

from src.data.preprocessing import create_cooling_dataset


def build_training_data():

    print("\n========== ML TRAINING DATA BUILDER ==========")

    # ------------------------------------------
    # 1. CHECK RAW DATA FILE
    # ------------------------------------------

    try:
        df = pd.read_csv(RAW_DATA_PATH)
    except FileNotFoundError:
        print("Raw sensor data file not found.")
        return

    if df.empty:
        print("No sensor readings available.")
        return

    print(f"Total imported readings: {len(df)}")

    # ------------------------------------------
    # 2. CHECK REQUIRED COLUMNS
    # ------------------------------------------

    required_columns = [
        "timestamp",
        "session_id",
        "vaccine_id",
        "vaccine_code",
        "inside_temp",
        "outside_temp",
        "cooling_level",
        "data_source",
        "source_verified",
        "ml_eligible",
    ]

    missing_columns = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Missing required columns: {missing_columns}"
        )

    # ------------------------------------------
    # 3. NORMALIZE DATA
    # ------------------------------------------

    df["data_source"] = (
        df["data_source"]
        .fillna("UNVERIFIED")
        .astype(str)
        .str.strip()
        .str.upper()
    )

    df["source_verified"] = (
        df["source_verified"]
        .fillna(False)
        .astype(bool)
    )

    df["ml_eligible"] = (
        df["ml_eligible"]
        .fillna(False)
        .astype(bool)
    )

    df["vaccine_code"] = (
        df["vaccine_code"]
        .astype(str)
        .str.strip()
        .str.upper()
    )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        errors="coerce",
    )

    # ------------------------------------------
    # 4. FILTER VERIFIED READINGS ONLY
    # ------------------------------------------

    eligible_df = df[
        (df["data_source"] == "VERIFIED") &
        (df["source_verified"] == True) &
        (df["ml_eligible"] == True)
    ].copy()

    print(
        f"Eligible readings: {len(eligible_df)}"
    )

    rejected_count = len(df) - len(eligible_df)

    print(
        f"Excluded readings: {rejected_count}"
    )

    if eligible_df.empty:
        print("\nNo verified readings available.")
        print(
            "Training-data generation skipped safely."
        )
        return

    # ------------------------------------------
    # 5. VALIDATE VACCINE TYPES
    # ------------------------------------------

    eligible_df = eligible_df[
        eligible_df["vaccine_code"].isin(VACCINES.keys())
    ].copy()

    if eligible_df.empty:
        print("No supported vaccine readings found.")
        return

    # ------------------------------------------
    # 6. VALIDATE SENSOR VALUES
    # ------------------------------------------

    numeric_columns = [
        "inside_temp",
        "outside_temp",
        "cooling_level",
    ]

    for column in numeric_columns:
        eligible_df[column] = pd.to_numeric(
            eligible_df[column],
            errors="coerce",
        )

    eligible_df = eligible_df.dropna(
        subset=[
            "timestamp",
            "session_id",
            "vaccine_id",
            "inside_temp",
            "outside_temp",
            "cooling_level",
        ]
    )

    eligible_df = eligible_df[
        eligible_df["cooling_level"].isin([0, 1, 2])
    ].copy()

    if eligible_df.empty:
        print("No valid readings remain after validation.")
        return

    # ------------------------------------------
    # 7. PREPARE DATA FOR EACH VACCINE
    # ------------------------------------------

    for vaccine in VACCINES.keys():

        vaccine_df = eligible_df[
            eligible_df["vaccine_code"] == vaccine
        ].copy()

        print(f"\nProcessing vaccine: {vaccine}")
        print(f"Eligible readings: {len(vaccine_df)}")

        if vaccine_df.empty:
            print("No readings available. Skipping.")
            continue

        # Keep vaccine and session information separate.
        # Do not discard temperature excursions.
        try:
            create_cooling_dataset(vaccine_df)
            print(
                f"Feature dataset preparation completed for {vaccine}."
            )

        except Exception as error:
            print(
                f"Could not prepare {vaccine} dataset: {error}"
            )

    print("\n========== DATA PREPARATION FINISHED ==========")


if __name__ == "__main__":
    build_training_data()
