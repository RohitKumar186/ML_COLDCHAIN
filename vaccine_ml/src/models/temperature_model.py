
import os
import joblib
import pandas as pd

from xgboost import XGBRegressor
from sklearn.multioutput import MultiOutputRegressor
from sklearn.metrics import mean_absolute_error

from src.config import (
    VACCINES,
    PROCESSED_DATA_DIR,
    TEMPERATURE_MODEL_PATHS,
    FUTURE_POINTS,
)

from src.data.preprocessing import FEATURES


# =========================================================
# TARGET COLUMNS
# =========================================================

TARGETS = [
    f"future_{i}"
    for i in range(1, FUTURE_POINTS + 1)
]


# =========================================================
# TRAIN VACCINE-SPECIFIC TEMPERATURE MODEL
# =========================================================

def train_temperature_model(vaccine, df=None):

    vaccine = vaccine.upper()

    if vaccine not in VACCINES:
        raise ValueError(
            f"Unknown vaccine: {vaccine}"
        )

    print("\n" + "=" * 60)
    print(f" TRAINING TEMPERATURE MODEL: {vaccine}")
    print("=" * 60)

    # -----------------------------------------------------
    # LOAD DATASET
    # -----------------------------------------------------

    if df is None:

        data_path = os.path.join(
            PROCESSED_DATA_DIR,
            f"{vaccine.lower()}_training_data.csv"
        )

        if not os.path.exists(data_path):
            raise FileNotFoundError(
                f"Training dataset not found: {data_path}"
            )

        df = pd.read_csv(data_path)

    if df.empty:
        raise ValueError(
            f"{vaccine}: Dataset is empty."
        )

    df = df.copy()

    # -----------------------------------------------------
    # VALIDATE FEATURES
    # -----------------------------------------------------

    missing_features = [
        col for col in FEATURES
        if col not in df.columns
    ]

    if missing_features:
        raise ValueError(
            f"{vaccine}: Missing features: {missing_features}"
        )

    # -----------------------------------------------------
    # CREATE FUTURE TARGETS
    #
    # Generate targets separately for each session
    # and continuous time segment.
    # -----------------------------------------------------

    if "session_id" not in df.columns:
        raise ValueError(
            "session_id is required to prevent "
            "forecast targets crossing sessions."
        )

    if "timestamp" not in df.columns:
        raise ValueError(
            "timestamp is required for chronological training."
        )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        errors="coerce",
        utc=True
    )

    df = df.dropna(
        subset=["timestamp"]
    )

    df = df.sort_values(
        ["session_id", "timestamp"]
    ).reset_index(drop=True)

    target_groups = []

    for _, session in df.groupby(
        "session_id",
        sort=False
    ):

        session = session.copy()

        gaps = session["timestamp"].diff()

        session["_segment"] = (
            gaps > pd.Timedelta(seconds=30)
        ).cumsum()

        for _, segment in session.groupby(
            "_segment",
            sort=False
        ):

            segment = segment.copy()

            for i in range(1, FUTURE_POINTS + 1):

                segment[f"future_{i}"] = (
                    segment["inside_temp"].shift(-i)
                )

            target_groups.append(segment)

    if not target_groups:
        raise ValueError(
            f"{vaccine}: No continuous training segments found."
        )

    df = pd.concat(
        target_groups,
        ignore_index=True
    )

    # -----------------------------------------------------
    # CLEAN DATA
    # -----------------------------------------------------

    required_columns = FEATURES + TARGETS

    for column in required_columns:
        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    df = df.dropna(
        subset=required_columns
    )

    if len(df) < 30:
        raise ValueError(
            f"{vaccine}: Need at least 30 complete "
            f"forecast samples. Available: {len(df)}"
        )

    # -----------------------------------------------------
    # CHRONOLOGICAL TRAIN-TEST SPLIT
    # -----------------------------------------------------

    split_index = int(len(df) * 0.8)

    train_df = df.iloc[:split_index]
    test_df = df.iloc[split_index:]

    if train_df.empty or test_df.empty:
        raise ValueError(
            f"{vaccine}: Insufficient data for train-test split."
        )

    X_train = train_df[FEATURES]
    y_train = train_df[TARGETS]

    X_test = test_df[FEATURES]
    y_test = test_df[TARGETS]

    # -----------------------------------------------------
    # CREATE MODEL
    # -----------------------------------------------------

    base_model = XGBRegressor(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        objective="reg:squarederror",
        random_state=42,
    )

    model = MultiOutputRegressor(
        base_model
    )

    # -----------------------------------------------------
    # TRAIN
    # -----------------------------------------------------

    print("\nTraining temperature forecasting model...")

    model.fit(
        X_train,
        y_train
    )

    # -----------------------------------------------------
    # EVALUATE
    # -----------------------------------------------------

    predictions = model.predict(X_test)

    mae = mean_absolute_error(
        y_test,
        predictions
    )

    print(
        f"\n{vaccine} Forecast MAE: {mae:.4f} °C"
    )

    # -----------------------------------------------------
    # SAVE MODEL
    # -----------------------------------------------------

    model_path = TEMPERATURE_MODEL_PATHS[vaccine]

    os.makedirs(
        os.path.dirname(model_path),
        exist_ok=True
    )

    joblib.dump(
        model,
        model_path
    )

    print(
        f"\nModel saved: {model_path}"
    )

    print("=" * 60)

    return model


# =========================================================
# LOAD VACCINE-SPECIFIC TEMPERATURE MODEL
# =========================================================

def load_temperature_model(vaccine):

    vaccine = vaccine.upper()

    if vaccine not in VACCINES:
        raise ValueError(
            f"Unknown vaccine: {vaccine}"
        )

    model_path = TEMPERATURE_MODEL_PATHS[vaccine]

    if not os.path.exists(model_path):
        raise FileNotFoundError(
            f"Temperature model not found: {model_path}"
        )

    return joblib.load(model_path)


# =========================================================
# PREDICT FUTURE TEMPERATURE
# =========================================================

def predict_future_temperature(model, feature_data):

    if not isinstance(feature_data, pd.DataFrame):
        feature_data = pd.DataFrame(
            feature_data,
            columns=FEATURES
        )

    missing = [
        col for col in FEATURES
        if col not in feature_data.columns
    ]

    if missing:
        raise ValueError(
            f"Missing prediction features: {missing}"
        )

    feature_data = feature_data[FEATURES]

    predictions = model.predict(
        feature_data
    )

    return predictions[0].tolist()
