import os
import psycopg2
import psycopg2.extras
import hmac
from flask import Flask, jsonify, request, send_file
from flask_swagger_ui import get_swaggerui_blueprint

app = Flask(__name__)
app.register_blueprint(get_swaggerui_blueprint("/docs", "/openapi.yaml"))
API_KEY = os.environ["API_KEY"]


if not API_KEY:
    raise RuntimeError("API_KEY esta vacia: definila en el .env")

@app.get("/openapi.yaml")
def openapi():
    return send_file("openapi.yaml")

@app.before_request
def check_api_key():
    ruta = request.path
    if ruta in ("/v1/health", "/openapi.yaml", "/docs") or ruta.startswith("/docs/"):
        return None
    clave_enviada = request.headers.get("X-API-Key", "")
    if not hmac.compare_digest(clave_enviada.encode(), API_KEY.encode()):
        return jsonify(error="Falta la API key o es incorrecta"), 401


@app.get("/v1/health")
def health():
    return jsonify(status="ok")

COLUMNS = """domain, name, province_code, sector, employees, has_security_team,
    is_synthetic, mail_provider, competitor, segment, is_target, purchase_probability,
    recommended_plan, arr_potential_eur, expected_value_eur, top_reasons, sales_tip"""


def query(sql, params=()):
    conn = psycopg2.connect(
        host=os.environ.get("POSTGRES_HOST", "db"),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
    )
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


def to_json(row):
    row = dict(row)
    row["purchase_probability"] = float(row["purchase_probability"])
    return row


@app.get("/v1/companies")
def list_companies():
    rows = query(f"SELECT {COLUMNS} FROM companies ORDER BY expected_value_eur DESC")
    return jsonify(total=len(rows), items=[to_json(r) for r in rows])


@app.get("/v1/companies/<domain>")
def get_company(domain):
    rows = query(f"SELECT {COLUMNS} FROM companies WHERE domain = %s", (domain.lower(),))
    if not rows:
        return jsonify(error="Empresa no encontrada"), 404
    return jsonify(to_json(rows[0]))

@app.errorhandler(404)
def not_found(e):
    return jsonify(error="No encontrado"), 404

@app.errorhandler(500)
def internal_error(e):
    return jsonify(error="Error interno de la API"), 500


if __name__ == "__main__":
    app.run(host = "0.0.0.0", port = 8000)