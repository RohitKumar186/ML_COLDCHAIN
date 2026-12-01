
import os

# =========================================================
# BASE DIRECTORIES
# =========================================================

BASE_DIR = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)

DATA_DIR = os.path.join(BASE_DIR, "data")
RAW_DATA_DIR = os.path.join(DATA_DIR, "raw")
PROCESSED_DATA_DIR = os.path.join(DATA_DIR, "processed")
MODELS_DIR = os.path.join(BASE_DIR, "models")

# =========================================================
# VACCINE CONFIGURATION
# =========================================================

VACCINES = {
    "BCG": {
        "min_temperature": 2.0,
        "max_temperature": 8.0,
    },
    "OPV": {
        "min_temperature": 5.0,
        "max_temperature": 10.0,
    },
    "HEPATITIS_B": {
        "min_temperature": 8.0,
        "max_temperature": 12.0,
    },
    "PENTAVALENT": {
        "min_temperature": 0.0,
        "max_temperature": 6.0,
    },
}

# =========================================================
# DATA PATHS
# =========================================================

RAW_DATA_PATH = os.path.join(
    RAW_DATA_DIR,
    "sensor_data.csv"
)

PROCESSED_DATA_PATH = os.path.join(
    PROCESSED_DATA_DIR,
    "training_data.csv"
)

# =========================================================
# MODEL TRAINING SETTINGS
# =========================================================

PRE_COOLING_THRESHOLD = 12.0

MIN_HISTORY_READINGS = 10

FUTURE_POINTS = 20

STABLE_THRESHOLD = 0.2

LAG_VALUES = [1, 5]

# =========================================================
# VACCINE-SPECIFIC MODEL PATHS
# =========================================================

COOLING_MODEL_PATHS = {
    vaccine: os.path.join(
        MODELS_DIR,
        f"{vaccine.lower()}_cooling_model.pkl"
    )
    for vaccine in VACCINES
}

TEMPERATURE_MODEL_PATHS = {
    vaccine: os.path.join(
        MODELS_DIR,
        f"{vaccine.lower()}_temperature_model.pkl"
    )
    for vaccine in VACCINES
}

# =========================================================
# LEGACY MODEL PATHS
# Temporary compatibility with existing code.
# These will be removed after updating all imports.
# =========================================================

COOLING_MODEL_PATH = os.path.join(
    MODELS_DIR,
    "cooling_model.pkl"
)

TEMPERATURE_MODEL_PATH = os.path.join(
    MODELS_DIR,
    "temperature_model.pkl"
)

# =========================================================
# CREATE REQUIRED DIRECTORIES
# =========================================================

for directory in [
    RAW_DATA_DIR,
    PROCESSED_DATA_DIR,
    MODELS_DIR
]:
    os.makedirs(directory, exist_ok=True)
