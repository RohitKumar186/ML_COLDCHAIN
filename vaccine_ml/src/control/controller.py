
# =========================================================
# VACCINE COLD-CHAIN ML CONTROLLER
# =========================================================

from src.config import VACCINES


# =========================================================
# DEFAULT CONFIGURATION
# =========================================================

WATCH_MARGIN = 1.0
TREND_TOLERANCE = 0.20


# =========================================================
# MODE
# =========================================================

def determine_mode(inside_temp):

    return "ML_CONTROL"


# =========================================================
# HISTORY CHECK
# =========================================================

def has_enough_history(history_count):

    return history_count >= 10


# =========================================================
# PRE-COOLING ACTION
# =========================================================

def pre_cooling_action():

    return {
        "cooling_level": 2,
        "cooling_decision": "HIGH",
        "peltier": "ON",
        "fan": "ON"
    }


# =========================================================
# COOLING ACTION
# =========================================================

def cooling_action(level):

    try:
        level = int(level)

    except (TypeError, ValueError):
        level = 0

    if level <= 0:

        return {
            "cooling_level": 0,
            "cooling_decision": "OFF",
            "peltier": "OFF",
            "fan": "OFF"
        }

    if level == 1:

        return {
            "cooling_level": 1,
            "cooling_decision": "LOW",
            "peltier": "ON",
            "fan": "ON"
        }

    return {
        "cooling_level": 2,
        "cooling_decision": "HIGH",
        "peltier": "ON",
        "fan": "ON"
    }


# =========================================================
# GET VACCINE TEMPERATURE RANGE
# =========================================================

def get_temperature_range(vaccine):
    """
    Get the configured temperature range for a vaccine.
    """
    vaccine = str(vaccine).upper().strip()

    if vaccine not in VACCINES:
        raise ValueError(f"Unknown vaccine: {vaccine}")

    minimum = float(VACCINES[vaccine]["min_temperature"])
    maximum = float(VACCINES[vaccine]["max_temperature"])

    return minimum, maximum

# =========================================================
# ML COOLING LEVEL
# =========================================================

def determine_ml_cooling_level(
    inside_temp,
    future_temperatures,
    target_min,
    target_max
):

    try:
        current = float(inside_temp)
        target_min = float(target_min)
        target_max = float(target_max)

    except (TypeError, ValueError):
        return 0

    if target_min >= target_max:
        return 0

    # -----------------------------------------------------
    # HARD LOWER-TEMPERATURE SAFETY
    # -----------------------------------------------------

    if current < target_min:
        return 0

    # -----------------------------------------------------
    # HARD UPPER-TEMPERATURE SAFETY
    # -----------------------------------------------------

    if current > target_max:
        return 2

    # -----------------------------------------------------
    # CLEAN FUTURE PREDICTIONS
    # -----------------------------------------------------

    future = []

    for value in future_temperatures or []:

        try:
            value = float(value)

            if value != value:
                continue

            future.append(value)

        except (TypeError, ValueError):
            continue

    # -----------------------------------------------------
    # NO FORECAST
    # -----------------------------------------------------

    if not future:
        return 1

    forecast_min = min(future)
    forecast_max = max(future)
    final_prediction = future[-1]

    final_change = final_prediction - current

    rising = final_change > TREND_TOLERANCE

    watch_temp = target_max - WATCH_MARGIN

    # -----------------------------------------------------
    # SCENARIO 1: FORECAST BELOW MINIMUM
    # -----------------------------------------------------

    if forecast_min < target_min:

        # Peltier cannot warm the refrigerator.
        # Switch cooling OFF and raise an alert upstream.
        return 0

    # -----------------------------------------------------
    # SCENARIO 2: FORECAST EXCEEDS MAXIMUM
    # -----------------------------------------------------

    if forecast_max > target_max:
        return 2

    # -----------------------------------------------------
    # SCENARIO 3: RISING TOWARDS UPPER LIMIT
    # -----------------------------------------------------

    if rising and forecast_max >= watch_temp:
        return 2

    # -----------------------------------------------------
    # SCENARIO 4: NORMAL OPERATING RANGE
    # -----------------------------------------------------

    return 1


# =========================================================
# VACCINE-AWARE COOLING LEVEL
# =========================================================

def determine_vaccine_cooling_level(
    inside_temp,
    future_temperatures,
    vaccine
):

    minimum, maximum = get_temperature_range(vaccine)

    return determine_ml_cooling_level(
        inside_temp,
        future_temperatures,
        minimum,
        maximum
    )


# =========================================================
# TEMPERATURE TREND
# =========================================================

def determine_trend(
    inside_temp,
    future_temperatures
):

    try:
        current = float(inside_temp)

    except (TypeError, ValueError):
        return "STABLE"

    if not future_temperatures:
        return "STABLE"

    future = []

    for value in future_temperatures:

        try:
            value = float(value)

            if value != value:
                continue

            future.append(value)

        except (TypeError, ValueError):
            continue

    if not future:
        return "STABLE"

    change = future[-1] - current

    if change > TREND_TOLERANCE:
        return "UP"

    if change < -TREND_TOLERANCE:
        return "DOWN"

    return "STABLE"
