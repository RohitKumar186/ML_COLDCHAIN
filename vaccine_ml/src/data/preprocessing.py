
import os
import pandas as pd

from src.config import (
    VACCINES,
    PROCESSED_DATA_DIR,
)

FEATURES = [
    "inside_temp",
    "outside_temp",
    "inside_lag_1",
    "inside_lag_2",
    "inside_lag_5",
    "inside_lag_10",
    "outside_lag_1",
    "outside_lag_5",
    "inside_change_1",
    "inside_change_5",
    "outside_change_1",
    "outside_change_5",
    "hour",
    "minute",
]


def normalize_vaccine_id(value):
    """Convert numeric database vaccine IDs to configured codes."""

    mapping = {
        "1": "BCG",
        "2": "OPV",
        "3": "HEPATITIS_B",
        "4": "PENTAVALENT",
    }

    value = str(value).strip().upper()

    return mapping.get(value, value)


def create_features(df):

    df = df.copy()

    if df.empty:
        return df

    required = [
        "timestamp",
        "inside_temp",
        "outside_temp",
    ]

    missing = [
        col for col in required
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Missing required columns: {missing}"
        )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        errors="coerce",
        utc=True
    ).dt.tz_localize(None)

    df["inside_temp"] = pd.to_numeric(
        df["inside_temp"],
        errors="coerce"
    )

    df["outside_temp"] = pd.to_numeric(
        df["outside_temp"],
        errors="coerce"
    )

    df = df.dropna(
        subset=required
    )

    df = df.sort_values(
        "timestamp"
    ).reset_index(drop=True)

    df["inside_lag_1"] = df["inside_temp"].shift(1)
    df["inside_lag_2"] = df["inside_temp"].shift(2)
    df["inside_lag_5"] = df["inside_temp"].shift(5)
    df["inside_lag_10"] = df["inside_temp"].shift(10)

    df["outside_lag_1"] = df["outside_temp"].shift(1)
    df["outside_lag_5"] = df["outside_temp"].shift(5)

    df["inside_change_1"] = df["inside_temp"].diff(1)
    df["inside_change_5"] = df["inside_temp"].diff(5)

    df["outside_change_1"] = df["outside_temp"].diff(1)
    df["outside_change_5"] = df["outside_temp"].diff(5)

    df["hour"] = df["timestamp"].dt.hour
    df["minute"] = df["timestamp"].dt.minute

    return df


def create_cooling_dataset(df, save=True):

    df = df.copy()

    if df.empty:
        raise ValueError("Input dataset is empty.")

    # Accept both API and CSV column names.
    aliases = {
        "inside_temp": "inside_temperature",
        "outside_temp": "outside_temperature",
    }

    for target, source in aliases.items():
        if target not in df.columns and source in df.columns:
            df[target] = df[source]

    required = [
        "timestamp",
        "inside_temp",
        "outside_temp",
        "cooling_level",
        "vaccine_id",
        "session_id",
    ]

    missing = [
        col for col in required
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Missing required columns: {missing}"
        )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        errors="coerce",
        utc=True
    ).dt.tz_localize(None)

    for col in [
        "inside_temp",
        "outside_temp",
        "cooling_level",
    ]:
        df[col] = pd.to_numeric(
            df[col],
            errors="coerce"
        )

    df = df.dropna(
        subset=required
    )

    if df.empty:
        raise ValueError("No valid sensor readings.")

    if not df["cooling_level"].isin([0, 1, 2]).all():
        raise ValueError("Cooling level must be 0, 1 or 2.")

    df["vaccine_id"] = (
        df["vaccine_id"]
        .apply(normalize_vaccine_id)
    )

    df = df[
        df["vaccine_id"].isin(VACCINES.keys())
    ].copy()

    if df.empty:
        raise ValueError(
            "No readings match configured vaccines."
        )

    processed_groups = []

    for (_, _), group in df.groupby(
        ["vaccine_id", "session_id"],
        sort=False
    ):

        group = group.sort_values(
            "timestamp"
        ).reset_index(drop=True)

        gaps = group["timestamp"].diff()

        group["_segment"] = (
            gaps > pd.Timedelta(seconds=30)
        ).cumsum()

        for _, segment in group.groupby(
            "_segment",
            sort=False
        ):

            featured = create_features(segment)

            processed_groups.append(featured)

    if not processed_groups:
        raise ValueError(
            "Unable to generate training features."
        )

    processed = pd.concat(
        processed_groups,
        ignore_index=True
    )

    # Keep temperature excursions. They are important for
    # forecasting abnormal temperature conditions.
    processed = processed.dropna(
        subset=FEATURES + ["cooling_level"]
    )

    if processed.empty:
        raise ValueError(
            "Not enough consecutive readings for features."
        )

    if save:

        os.makedirs(
            PROCESSED_DATA_DIR,
            exist_ok=True
        )

        for vaccine in VACCINES:

            vaccine_data = processed[
                processed["vaccine_id"] == vaccine
            ]

            if vaccine_data.empty:
                continue

            output_path = os.path.join(
                PROCESSED_DATA_DIR,
                f"{vaccine.lower()}_training_data.csv"
            )

            vaccine_data.to_csv(
                output_path,
                index=False
            )

            print(
                f"{vaccine}: {len(vaccine_data)} feature rows saved."
            )

    return processed


def create_future_targets(df, future_points=20):

    df = df.copy()

    if df.empty:
        return df

    for i in range(1, future_points + 1):
        df[f"future_{i}"] = (
            df["inside_temp"].shift(-i)
        )

    return df


def load_vaccine_dataset(vaccine):

    vaccine = normalize_vaccine_id(vaccine)

    if vaccine not in VACCINES:
        raise ValueError(
            f"Unknown vaccine: {vaccine}"
        )

    path = os.path.join(
        PROCESSED_DATA_DIR,
        f"{vaccine.lower()}_training_data.csv"
    )

    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Training dataset not found: {path}"
        )

    return pd.read_csv(path)
