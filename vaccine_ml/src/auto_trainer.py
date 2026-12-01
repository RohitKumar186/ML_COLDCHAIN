
import threading
import pandas as pd

from src.config import VACCINES
from src.data.preprocessing import create_cooling_dataset
from src.models.temperature_model import train_temperature_model


# =========================================================
# AUTO TRAINING SETTINGS
# =========================================================

MIN_TRAINING_ROWS = 50
RETRAIN_EVERY = 20

_training_lock = threading.Lock()
_last_trained_counts = {vaccine: 0 for vaccine in VACCINES}


# =========================================================
# NORMALIZE INPUT
# =========================================================

def normalize_history(history):

    if history is None:
        return pd.DataFrame()

    if isinstance(history, pd.DataFrame):
        return history.copy()

    if isinstance(history, list):
        if not history:
            return pd.DataFrame()

        return pd.DataFrame(history)

    raise TypeError(
        "History must be a DataFrame, list of dictionaries, or None."
    )


# =========================================================
# FILTER VERIFIED READINGS
# =========================================================

def filter_eligible_readings(history):

    df = normalize_history(history)

    if df.empty:
        return df

    # Support API and CSV column names.
    aliases = {
        "inside_temp": "inside_temperature",
        "outside_temp": "outside_temperature",
    }

    for target, source in aliases.items():

        if target not in df.columns and source in df.columns:
            df[target] = df[source]

    required = [
        "timestamp",
        "session_id",
        "vaccine_id",
        "inside_temp",
        "outside_temp",
        "cooling_level",
        "data_source",
        "source_verified",
        "ml_eligible",
    ]

    missing = [
        col for col in required
        if col not in df.columns
    ]

    if missing:
        print(
            f"[AUTO TRAIN] Missing columns: {missing}"
        )
        return pd.DataFrame()

    # Only genuinely verified readings are accepted.
    verified = (
        df["data_source"]
        .astype(str)
        .str.upper()
        .eq("VERIFIED")
    )

    source_verified = (
        df["source_verified"]
        .astype(str)
        .str.lower()
        .isin(["true", "1"])
    )

    ml_eligible = (
        df["ml_eligible"]
        .astype(str)
        .str.lower()
        .isin(["true", "1"])
    )

    df = df[
        verified & source_verified & ml_eligible
    ].copy()

    if df.empty:
        print(
            "[AUTO TRAIN] No verified readings available."
        )
        return df

    # Convert numeric fields.
    for column in [
        "inside_temp",
        "outside_temp",
        "cooling_level",
    ]:
        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        errors="coerce",
        utc=True
    )

    df = df.dropna(
        subset=[
            "timestamp",
            "session_id",
            "vaccine_id",
            "inside_temp",
            "outside_temp",
            "cooling_level",
        ]
    )

    # Broad sensor plausibility checks.
    df = df[
        df["inside_temp"].between(-20, 60)
        & df["outside_temp"].between(-20, 70)
        & df["cooling_level"].isin([0, 1, 2])
    ].copy()

    return df.reset_index(drop=True)


# =========================================================
# TRAIN ONE VACCINE MODEL
# =========================================================

def train_vaccine_model(vaccine, vaccine_df):

    vaccine = vaccine.upper()

    if vaccine not in VACCINES:
        print(
            f"[AUTO TRAIN] Unknown vaccine: {vaccine}"
        )
        return False

    if len(vaccine_df) < MIN_TRAINING_ROWS:
        print(
            f"[AUTO TRAIN] {vaccine}: "
            f"Need {MIN_TRAINING_ROWS} feature rows. "
            f"Available: {len(vaccine_df)}"
        )
        return False

    try:

        print(
            f"\n[AUTO TRAIN] Preparing {vaccine} model..."
        )

        train_temperature_model(
            vaccine,
            vaccine_df.copy()
        )

        print(
            f"[AUTO TRAIN] {vaccine} model trained successfully."
        )

        return True

    except Exception as error:

        print(
            f"[AUTO TRAIN] {vaccine} training skipped: {error}"
        )

        return False


# =========================================================
# MAIN AUTO TRAINING FUNCTION
# =========================================================

def auto_train(history):

    if not _training_lock.acquire(blocking=False):
        print(
            "[AUTO TRAIN] Another training process is running."
        )
        return

    try:

        print("\n" + "=" * 55)
        print(" AUTOMATIC VACCINE ML TRAINING ")
        print("=" * 55)

        raw_df = normalize_history(history)

        eligible_df = filter_eligible_readings(raw_df)

        print(
            f"[AUTO TRAIN] Total readings: {len(raw_df)}"
        )

        print(
            f"[AUTO TRAIN] Eligible readings: {len(eligible_df)}"
        )

        if eligible_df.empty:
            print(
                "[AUTO TRAIN] Training skipped safely."
            )
            return

        # Create features separately for each vaccine.
        processed = create_cooling_dataset(
            eligible_df,
            save=True
        )

        trained_any = False

        for vaccine in VACCINES:

            vaccine_df = processed[
                processed["vaccine_id"] == vaccine
            ].copy()

            if vaccine_df.empty:
                print(
                    f"[AUTO TRAIN] {vaccine}: No eligible feature rows."
                )
                continue

            current_count = len(vaccine_df)
            previous_count = _last_trained_counts[vaccine]

            # Avoid unnecessary repeated training.
            if (
                previous_count > 0
                and current_count - previous_count < RETRAIN_EVERY
            ):
                print(
                    f"[AUTO TRAIN] {vaccine}: "
                    "No retraining threshold reached."
                )
                continue

            success = train_vaccine_model(
                vaccine,
                vaccine_df
            )

            if success:
                _last_trained_counts[vaccine] = current_count
                trained_any = True

        if not trained_any:
            print(
                "\n[AUTO TRAIN] No models were trained."
            )

        print(
            "\n[AUTO TRAIN] Process completed."
        )

        print("=" * 55)

    except Exception as error:

        print(
            f"[AUTO TRAIN] Pipeline error: {error}"
        )

    finally:
        _training_lock.release()


# =========================================================
# BACKGROUND RETRAINING
# =========================================================

def maybe_retrain(history):

    thread = threading.Thread(
        target=auto_train,
        args=(history,),
        daemon=True
    )

    thread.start()

    return thread
