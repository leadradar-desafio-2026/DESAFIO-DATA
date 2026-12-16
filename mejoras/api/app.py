import argparse
import ipaddress
import os
import re
import sys
import time
from pathlib import Path

from flask import Flask, jsonify, request, send_file
from flask_swagger_ui import get_swaggerui_blueprint
import psycopg2
import psycopg2.extras
import hmac

app = Flask(__name__)
app.register_blueprint(get_swaggerui_blueprint("/docs", "/openapi.yaml"))
API_KEY = os.environ["API_KEY"]

if not API_KEY:
    raise RuntimeError("API_KEY esta vacia: definila en el .env")

# El modelo (mejoras/models/modelo_hornetsecurity.joblib) se carga una sola vez, al arrancar. Si falta, la API sigue
# sirviendo la base de datos y solo responde 503 cuando hace falta el modelo (un dominio que no está en la base).
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # el código del modelo está en la raíz del repo
try:
    import joblib
    import testing  # testing.py: consulta los datos públicos de un dominio y aplica el modelo
    MODELO = joblib.load(testing.MODELO)
except Exception as e:  # noqa: BLE001
    MODELO = None
    print(f"Modelo no disponible ({e}): la API solo sirve la base de datos")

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
    return jsonify(status="ok", model="ok" if MODELO else "no disponible")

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
    """Si el dominio está en la base de datos, devuelve sus datos. Si no, usa el modelo para predecirlo."""
    dominio = domain.lower().strip().removeprefix("www.")
    rows = query(f"SELECT {COLUMNS} FROM companies WHERE domain = %s", (dominio,))
    if rows:
        return jsonify(source="database", **to_json(rows[0]))
    return prediccion(dominio)

DOMINIO = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$")
_resolver = None


def resolver():
    """Resolvedor DNS del modelo, creado una sola vez. Si el servidor no puede hacer consultas DNS, sale SystemExit."""
    global _resolver
    if _resolver is None:
        _resolver = testing.datos.make_resolver(argparse.Namespace(system_resolver=False, resolver=None, dns_port=53,
                                                                   dns_check="example.com"))
    return _resolver


def solo_ips_publicas(dominio, R):
    """La API no consulta máquinas internas: todas las IP del dominio y de www tienen que ser públicas."""
    ips = []
    for nombre in (dominio, "www." + dominio):
        for tipo in ("A", "AAAA"):
            estado, valores, _ = R.query(nombre, tipo)
            ips += valores if estado == "ok" else []
    return all(ipaddress.ip_address(ip).is_global for ip in ips)


CACHE, CACHE_HORAS = {}, 24  # predicciones ya hechas: si se repiten, la respuesta es inmediata


def prediccion(dominio):
    """El modelo, para un dominio que no está en la base de datos: consulta en directo sus datos públicos (DNS,
    Microsoft, su web y crt.sh; como mucho unos 25 segundos) y devuelve la empresa con los mismos campos que la base
    de datos. Opcionales: ?employees= (para el plan, el ARR y el valor esperado) y ?facturacion_miles_eur=."""
    if MODELO is None:
        return jsonify(error="El modelo no esta disponible"), 503
    if not DOMINIO.match(dominio):
        return jsonify(error="Dominio no valido"), 400
    try:
        empleados = int(request.args["employees"]) if request.args.get("employees") else None
        facturacion = float(request.args["facturacion_miles_eur"]) if request.args.get("facturacion_miles_eur") else None
    except ValueError:
        return jsonify(error="employees y facturacion_miles_eur tienen que ser numeros"), 400
    if empleados is not None and empleados <= 0:
        return jsonify(error="employees tiene que ser mayor que 0"), 400
    clave = (dominio, empleados, facturacion)
    if clave in CACHE and time.time() - CACHE[clave][0] < CACHE_HORAS * 3600:
        return jsonify(CACHE[clave][1])
    try:
        R = resolver()
    except SystemExit:
        return jsonify(error="El servidor no puede hacer consultas DNS"), 503
    if not solo_ips_publicas(dominio, R):
        return jsonify(error="El dominio apunta a una direccion interna"), 400
    try:
        empresa = testing.ficha(dominio, MODELO, R, facturacion, empleados)
    except ValueError:
        return jsonify(error="El dominio no existe o no responde en el DNS"), 404
    except Exception:
        return jsonify(error="No se pudieron consultar los datos publicos del dominio"), 502
    respuesta = {"source": "model", **empresa}
    CACHE[clave] = (time.time(), respuesta)
    return jsonify(respuesta)


@app.errorhandler(404)
def not_found(e):
    return jsonify(error="No encontrado"), 404

@app.errorhandler(500)
def internal_error(e):
    return jsonify(error="Error interno de la API"), 500


if __name__ == "__main__":
    app.run(host = "0.0.0.0", port = 8000)