
from flask import Flask, request, jsonify
from flask_cors import CORS

from src.main import predict


# =========================================================
# FLASK APPLICATION
# =========================================================

app = Flask(__name__)

CORS(app)


# =========================================================
# HEALTH CHECK
# =========================================================

@app.route("/", methods=["GET"])
def home():

    return jsonify({

        "success": True,

        "service": "Vaccine Cold Chain ML API",

        "status": "running"

    })


@app.route("/health", methods=["GET"])
def health():

    return jsonify({

        "success": True,

        "status": "healthy"

    })


# =========================================================
# ML PREDICTION API
# =========================================================

@app.route("/predict", methods=["POST"])
def predict_route():

    try:

        # -------------------------------------------------
        # GET REQUEST DATA
        # -------------------------------------------------

        data = request.get_json(silent=True) or {}

        inside_temp = data.get(
            "inside_temperature",
            data.get("inside_temp")
        )

        outside_temp = data.get(
            "outside_temperature",
            data.get("outside_temp")
        )

        vaccine = data.get("vaccine")

        session_id = data.get("session_id")

        history = data.get(
            "history",
            []
        )

        # -------------------------------------------------
        # VALIDATE REQUIRED INPUTS
        # -------------------------------------------------

        if inside_temp is None:

            return jsonify({

                "success": False,

                "error": "Inside temperature is required."

            }), 400

        if outside_temp is None:

            return jsonify({

                "success": False,

                "error": "Outside temperature is required."

            }), 400

        if vaccine is None:

            return jsonify({

                "success": False,

                "error": "Vaccine selection is required."

            }), 400

        if not isinstance(history, list):

            return jsonify({

                "success": False,

                "error": "History must be a list."

            }), 400

        # -------------------------------------------------
        # CONVERT TEMPERATURE VALUES
        # -------------------------------------------------

        try:

            inside_temp = float(inside_temp)

            outside_temp = float(outside_temp)

        except (TypeError, ValueError):

            return jsonify({

                "success": False,

                "error": "Invalid temperature values."

            }), 400

        # -------------------------------------------------
        # RUN ML PREDICTION
        # -------------------------------------------------

        result = predict(

            inside_temp=inside_temp,

            outside_temp=outside_temp,

            vaccine=vaccine,

            history=history,

            session_id=session_id

        )

        # -------------------------------------------------
        # RETURN PREDICTION
        # -------------------------------------------------

        return jsonify({

            "success": True,

            **result

        }), 200

    except ValueError as error:

        return jsonify({

            "success": False,

            "error": str(error)

        }), 400

    except Exception as error:

        app.logger.exception(
            "ML prediction failed"
        )

        return jsonify({

            "success": False,

            "error": "ML prediction failed.",

            "details": str(error)

        }), 500


# =========================================================
# LOCAL DEVELOPMENT SERVER
# =========================================================

if __name__ == "__main__":

    app.run(

        host="0.0.0.0",

        port=5000,

        debug=False

    )
