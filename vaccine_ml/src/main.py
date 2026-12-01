
import os
from datetime import datetime, timezone

import pandas as pd

from src.config import (
    MIN_HISTORY_READINGS,
    VACCINES,
    TEMPERATURE_MODEL_PATHS
)

from src.data.preprocessing import create_features

from src.models.temperature_model import (
    FEATURES,
    load_temperature_model,
    predict_future_temperature
)

from src.control.controller import (
    cooling_action,
    determine_vaccine_cooling_level,
    determine_trend
)

from src.auto_trainer import maybe_retrain


# =========================================================
# NORMALIZE VACCINE
# =========================================================

def normalize_vaccine(vaccine):

    if vaccine is None:
        raise ValueError("Please select a vaccine.")

    vaccine = str(vaccine).strip().upper()

    vaccine = vaccine.replace(" ", "_").replace("-", "_")

    aliases = {
        "HEPATITISB": "HEPATITIS_B",
        "HEPATITIS_B": "HEPATITIS_B",
        "PENTA": "PENTAVALENT"
    }

    vaccine = aliases.get(vaccine, vaccine)

    if vaccine not in VACCINES:
        raise ValueError(
            f"Unsupported vaccine: {vaccine}"
        )

    return vaccine


# =========================================================
# PREPARE HISTORY
# =========================================================

def prepare_history(
    history,
    vaccine,
    session_id=None
):

    history_rows = []

    for item in history:

        try:

            # ---------------------------------------------
            # VACCINE FILTER
            # ---------------------------------------------

            item_vaccine = (
                item.get("vaccine_code")
                or item.get("vaccine")
                or item.get("vaccine_id")
            )

            if item_vaccine is None:
                continue

            try:
                item_vaccine = normalize_vaccine(
                    item_vaccine
                )

            except ValueError:
                continue

            if item_vaccine != vaccine:
                continue

            # ---------------------------------------------
            # SESSION FILTER
            # ---------------------------------------------

            item_session = item.get("session_id")

            if session_id is not None:

                if item_session is None:
                    continue

                if str(item_session) != str(session_id):
                    continue

            # ---------------------------------------------
            # TIMESTAMP
            # ---------------------------------------------

            timestamp_value = (
                item.get("timestamp")
                or item.get("recorded_at")
            )

            timestamp = pd.to_datetime(
                timestamp_value,
                errors="coerce",
                utc=True
            )

            if pd.isna(timestamp):
                continue

            timestamp = timestamp.tz_localize(None)

            # ---------------------------------------------
            # TEMPERATURE VALUES
            # ---------------------------------------------

            inside_value = float(
                item.get(
                    "inside_temp",
                    item.get("inside_temperature")
                )
            )

            outside_value = float(
                item.get(
                    "outside_temp",
                    item.get("outside_temperature")
                )
            )

            if not (
                pd.notna(inside_value)
                and pd.notna(outside_value)
            ):
                continue

            history_rows.append({

                "timestamp": timestamp,

                "inside_temp": inside_value,

                "outside_temp": outside_value,

                "mode": "ML_CONTROL"

            })

        except (
            TypeError,
            ValueError
        ):

            continue

    return history_rows


# =========================================================
# CREATE STANDARD RESPONSE
# =========================================================

def make_response(
    inside_temp,
    outside_temp,
    vaccine,
    history_count,
    status,
    future_temperatures=None,
    message=None
):

    if future_temperatures is None:
        future_temperatures = []

    # ---------------------------------------------
    # VACCINE-SPECIFIC COOLING DECISION
    # ---------------------------------------------

    level = determine_vaccine_cooling_level(
        inside_temp,
        future_temperatures,
        vaccine
    )

    action = cooling_action(level)

    # ---------------------------------------------
    # TEMPERATURE TREND
    # ---------------------------------------------

    trend = determine_trend(
        inside_temp,
        future_temperatures
    )

    # ---------------------------------------------
    # RISK
    # ---------------------------------------------

    if level == 0:
        risk = "low"

    elif level == 1:
        risk = "medium"

    else:
        risk = "high"

    # ---------------------------------------------
    # FORECAST MINIMUM AND MAXIMUM
    # ---------------------------------------------

    if future_temperatures:

        forecast_min = min(
            future_temperatures
        )

        forecast_max = max(
            future_temperatures
        )

    else:

        forecast_min = None
        forecast_max = None

    # ---------------------------------------------
    # FINAL RESPONSE
    # ---------------------------------------------

    response = {

        "vaccine": vaccine,

        "target_min": VACCINES[vaccine]["min_temperature"],
        "target_max": VACCINES[vaccine]["max_temperature"],

        "inside_temperature": inside_temp,

        "outside_temperature": outside_temp,

        "mode": "ML_CONTROL",

        "prediction_status": status,

        "history_count": history_count,

        "cooling_level": int(level),

        "cooling_decision": action["cooling_decision"],

        "peltier": action["peltier"],

        "fan": action["fan"],

        "risk": risk,

        "future_temperatures": future_temperatures,

        "trend": trend,

        "forecast_min": (
            round(forecast_min, 2)
            if forecast_min is not None
            else None
        ),

        "forecast_max": (
            round(forecast_max, 2)
            if forecast_max is not None
            else None
        ),

        "future_points": len(
            future_temperatures
        ),

        "forecast_minutes": len(
            future_temperatures
        ) * 10

    }

    if message:
        response["message"] = message

    return response


# =========================================================
# MAIN PREDICTION FUNCTION
# =========================================================

def predict(
    inside_temp,
    outside_temp,
    vaccine,
    history=None,
    session_id=None
):

    # =====================================================
    # NORMALIZE INPUT
    # =====================================================

    if history is None:
        history = []

    inside_temp = float(inside_temp)

    outside_temp = float(outside_temp)

    vaccine = normalize_vaccine(vaccine)

    # =====================================================
    # AUTOMATIC TRAINING
    # =====================================================

    try:

        maybe_retrain(
            history,
            vaccine
        )

    except Exception as e:

        print(
            "[AUTO TRAIN] Trigger error:",
            str(e)
        )

    # =====================================================
    # PREPARE VACCINE AND SESSION HISTORY
    # =====================================================

    history_rows = prepare_history(
        history,
        vaccine,
        session_id
    )

    # =====================================================
    # ADD CURRENT READING
    # =====================================================

    current_timestamp = datetime.now(
        timezone.utc
    ).replace(
        tzinfo=None
    )

    current = pd.DataFrame([{

        "timestamp": current_timestamp,

        "inside_temp": inside_temp,

        "outside_temp": outside_temp,

        "mode": "ML_CONTROL"

    }])

    # =====================================================
    # COMBINE HISTORY AND CURRENT READING
    # =====================================================

    if history_rows:

        history_df = pd.DataFrame(
            history_rows
        )

        full_history = pd.concat(
            [
                history_df,
                current
            ],
            ignore_index=True
        )

    else:

        full_history = current.copy()

    full_history = (
        full_history
        .sort_values("timestamp")
        .reset_index(drop=True)
    )

    history_count = len(full_history)

    # =====================================================
    # CHECK HISTORY
    # =====================================================

    if history_count < MIN_HISTORY_READINGS:

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "COLLECTING_HISTORY",
            message=(
                "Collecting sensor readings before "
                "starting temperature prediction."
            )
        )

    # =====================================================
    # CHECK VACCINE-SPECIFIC MODEL
    # =====================================================

    temperature_model_path = (
        TEMPERATURE_MODEL_PATHS[vaccine]
    )

    temperature_model_valid = (

        os.path.isfile(
            temperature_model_path
        )

        and

        os.path.getsize(
            temperature_model_path
        ) > 0

    )

    if not temperature_model_valid:

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "MODEL_NOT_TRAINED",
            message=(
                f"The temperature model for {vaccine} "
                "has not been trained yet."
            )
        )

    # =====================================================
    # CREATE FEATURES
    # =====================================================

    try:

        feature_history = create_features(
            full_history
        )

    except Exception as e:

        print(
            "[ML] Feature generation failed:",
            str(e)
        )

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "FEATURE_ERROR",
            message=str(e)
        )

    # =====================================================
    # CHECK REQUIRED FEATURES
    # =====================================================

    missing_features = [

        feature

        for feature in FEATURES

        if feature not in feature_history.columns

    ]

    if missing_features:

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "FEATURE_ERROR",
            message=(
                "Missing ML features: "
                + ", ".join(missing_features)
            )
        )

    # =====================================================
    # REMOVE ROWS WITH MISSING FEATURES
    # =====================================================

    feature_history = feature_history.dropna(
        subset=FEATURES
    )

    if feature_history.empty:

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "COLLECTING_HISTORY",
            message=(
                "Not enough valid readings to generate "
                "ML features."
            )
        )

    # =====================================================
    # GET LATEST FEATURE ROW
    # =====================================================

    latest = feature_history.iloc[-1:]

    X = latest[FEATURES]

    # =====================================================
    # LOAD VACCINE-SPECIFIC TEMPERATURE MODEL
    # =====================================================

    try:

        temperature_model = load_temperature_model(
            vaccine
        )

    except Exception as e:

        print(
            "[ML] Temperature model load failed:",
            str(e)
        )

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "MODEL_LOAD_ERROR",
            message=str(e)
        )

    # =====================================================
    # PREDICT FUTURE TEMPERATURES
    # =====================================================

    try:

        future_temperatures = predict_future_temperature(
            temperature_model,
            X
        )

    except Exception as e:

        print(
            "[ML] Future prediction failed:",
            str(e)
        )

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "PREDICTION_ERROR",
            message=str(e)
        )

    # =====================================================
    # CLEAN FUTURE PREDICTIONS
    # =====================================================

    cleaned_predictions = []

    for value in future_temperatures:

        try:

            value = float(value)

            if pd.isna(value):
                continue

            cleaned_predictions.append(
                round(value, 2)
            )

        except (
            TypeError,
            ValueError
        ):

            continue

    if not cleaned_predictions:

        return make_response(
            inside_temp,
            outside_temp,
            vaccine,
            history_count,
            "PREDICTION_ERROR",
            message="The model returned no valid predictions."
        )

    # =====================================================
    # FINAL RESPONSE
    # =====================================================

    return make_response(
        inside_temp,
        outside_temp,
        vaccine,
        history_count,
        "ACTIVE",
        cleaned_predictions
    )
