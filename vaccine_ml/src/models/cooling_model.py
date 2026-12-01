
import os
import joblib
import pandas as pd

from xgboost import XGBClassifier
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import train_test_split

from src.config import (
    VACCINES,
    PROCESSED_DATA_DIR,
    COOLING_MODEL_PATHS,
)


# =========================================================
# FEATURE COLUMNS
# =========================================================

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

TARGET = "cooling_level"


# =========================================================
# TRAIN VACCINE-SPECIFIC COOLING MODEL
# =========================================================

def train_cooling_model(vaccine, df=None):

    vaccine = vaccine.upper()

    if vaccine not in VACCINES:
        raise ValueError(
            f"Unknown vaccine: {vaccine}"
        )

    print("\n" + "=" * 60)
    print(f" TRAINING COOLING MODEL: {vaccine}")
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
            f"{vaccine}: Training dataset is empty."
        )

    # -----------------------------------------------------
    # VALIDATE COLUMNS
    # -----------------------------------------------------

    required_columns = FEATURES + [TARGET]

    missing = [
        col for col in required_columns
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"{vaccine}: Missing columns: {missing}"
        )

    # -----------------------------------------------------
    # CLEAN DATA
    # -----------------------------------------------------

    df = df.copy()

    for column in required_columns:
        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    df = df.dropna(
        subset=required_columns
    )

    df = df[
        df[TARGET].isin([0, 1, 2])
    ].copy()

    if len(df) < 30:
        raise ValueError(
            f"{vaccine}: Need at least 30 usable rows. "
            f"Available: {len(df)}"
        )

    df[TARGET] = df[TARGET].astype(int)

    # -----------------------------------------------------
    # CHECK CLASS DISTRIBUTION
    # -----------------------------------------------------

    class_counts = df[TARGET].value_counts().sort_index()

    print("\nCooling-level distribution:")
    print(class_counts)

    if df[TARGET].nunique() < 2:
        raise ValueError(
            f"{vaccine}: At least two cooling classes "
            "are required for training."
        )

    # -----------------------------------------------------
    # CHRONOLOGICAL TRAIN-TEST SPLIT
    # -----------------------------------------------------

    if "timestamp" in df.columns:

        df["timestamp"] = pd.to_datetime(
            df["timestamp"],
            errors="coerce",
            utc=True
        )

        df = df.dropna(
            subset=["timestamp"]
        ).sort_values("timestamp")

    split_index = int(len(df) * 0.8)

    train_df = df.iloc[:split_index]
    test_df = df.iloc[split_index:]

    if train_df[TARGET].nunique() < 2:
        raise ValueError(
            f"{vaccine}: Training portion contains "
            "fewer than two cooling classes. "
            "Collect more representative data."
        )

    if test_df.empty:
        raise ValueError(
            f"{vaccine}: Test dataset is empty."
        )

    X_train = train_df[FEATURES]
    y_train = train_df[TARGET]

    X_test = test_df[FEATURES]
    y_test = test_df[TARGET]

    # -----------------------------------------------------
    # CREATE MODEL
    # -----------------------------------------------------

    model = XGBClassifier(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        objective="multi:softprob",
        num_class=3,
        eval_metric="mlogloss",
        random_state=42,
    )

    # -----------------------------------------------------
    # TRAIN
    # -----------------------------------------------------

    print("\nTraining model...")

    model.fit(
        X_train,
        y_train
    )

    # -----------------------------------------------------
    # EVALUATE
    # -----------------------------------------------------

    predictions = model.predict(X_test)

    accuracy = accuracy_score(
        y_test,
        predictions
    )

    print(
        f"\n{vaccine} Accuracy: {accuracy * 100:.2f}%"
    )

    print("\nClassification Report:")

    print(
        classification_report(
            y_test,
            predictions,
            labels=[0, 1, 2],
            target_names=[
                "OFF",
                "LOW",
                "HIGH"
            ],
            zero_division=0
        )
    )

    # -----------------------------------------------------
    # SAVE MODEL
    # -----------------------------------------------------

    model_path = COOLING_MODEL_PATHS[vaccine]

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
# LOAD VACCINE-SPECIFIC MODEL
# =========================================================

def load_cooling_model(vaccine):

    vaccine = vaccine.upper()

    if vaccine not in VACCINES:
        raise ValueError(
            f"Unknown vaccine: {vaccine}"
        )

    model_path = COOLING_MODEL_PATHS[vaccine]

    if not os.path.exists(model_path):
        raise FileNotFoundError(
            f"Cooling model not found: {model_path}"
        )

    return joblib.load(model_path)


# =========================================================
# PREDICT COOLING LEVEL
# =========================================================

def predict_cooling_level(model, feature_data):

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

    prediction = model.predict(feature_data)

    return int(prediction[0])
