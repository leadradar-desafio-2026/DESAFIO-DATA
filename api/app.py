import os
from flask import Flask, jsonify, request

app = Flask(__name__)
API_KEY = os.environ["API_KEY"]

@app.before_request
def check_api_key():
    if request.headers.get("X-API-Key") != API_KEY:
        return jsonify(error="Falta la API key o es incorrecta"), 401


@app.get("/v1/health")
def health():
    return jsonify(status="ok")

@app.errorhandler(404)
def not_found(e):
    return jsonify(error="No encontrado"), 404

@app.errorhandler(500)
def internal_error(e):
    return jsonify(error="Error interno de la API"), 500


if __name__ == "__main__":
    app.run(host = "0.0.0.0", port = 8000)