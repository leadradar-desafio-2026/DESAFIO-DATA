"""
Configuración común para todos los scripts.

Los datos de conexión se leen de variables de entorno
(o de un archivo .env si está instalado python-dotenv),
así la misma base de código sirve en local y en el
servidor donde se despliega la API.
"""

import os
import sys
import logging

from datetime import datetime
from pathlib import Path

# ==========================================
# VERSIÓN DE PYTHON
# ==========================================

PYTHON_MINIMO = (3, 10)

if sys.version_info < PYTHON_MINIMO:
    sys.exit(
        f"Este proyecto necesita Python "
        f"{PYTHON_MINIMO[0]}.{PYTHON_MINIMO[1]} o superior. "
        f"Tienes Python {sys.version.split()[0]}."
    )

import psycopg2

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ==========================================
# CONEXIÓN
# ==========================================

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "dbname": os.getenv("DB_NAME", "cybersecurity"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
}

# ==========================================
# RUTAS
# ==========================================

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "backup"))
LOG_DIR = Path(os.getenv("LOG_DIR", "logs"))
SQL_DIR = Path(__file__).resolve().parent

CSV_FILE = DATA_DIR / "empresas.csv"

FECHA = datetime.now().strftime("%Y%m%d_%H%M%S")


def get_connection(dbname=None):
    """Abre una conexión a PostgreSQL."""

    config = dict(DB_CONFIG)

    if dbname:
        config["dbname"] = dbname

    return psycopg2.connect(**config)


def crear_base_si_no_existe(dbname=None):
    """
    Crea la base de datos si todavía no existe,
    conectándose a la base de mantenimiento 'postgres'.
    Devuelve True si la ha creado.
    """

    dbname = dbname or DB_CONFIG["dbname"]

    admin = get_connection("postgres")
    admin.autocommit = True

    try:
        with admin.cursor() as cursor:

            cursor.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                (dbname,)
            )

            if cursor.fetchone():
                return False

            cursor.execute(
                f'CREATE DATABASE "{dbname}"'
            )

            return True

    finally:
        admin.close()


def setup_logging(nombre, directorio=LOG_DIR):
    """Crea el log del script con fecha y hora."""

    directorio.mkdir(parents=True, exist_ok=True)

    log_file = directorio / f"{nombre}_log_{FECHA}.log"

    logging.basicConfig(
        filename=log_file,
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s"
    )

    return log_file


def split_sql(script):
    """
    Separa un script SQL en sentencias, quitando los
    comentarios de línea. Devuelve una lista de
    (seccion, sentencia), donde la sección es el título
    del último bloque de comentarios encontrado.
    """

    sentencias = []
    seccion = "Sin sección"
    buffer = []
    en_comillas = False
    tras_separador = False
    esperando_cierre = False

    for linea in script.splitlines():

        texto = linea.strip()

        if not en_comillas and texto.startswith("--"):

            contenido = texto.lstrip("-").strip()

            # El título es la línea entre dos "-- ====="
            if contenido.startswith("="):
                if esperando_cierre:
                    esperando_cierre = False
                    tras_separador = False
                else:
                    tras_separador = True
            else:
                if tras_separador and contenido and not buffer:
                    seccion = contenido
                    esperando_cierre = True
                tras_separador = False

            continue

        tras_separador = False

        if not texto and not buffer:
            continue

        buffer.append(linea)

        en_comillas ^= linea.count("'") % 2 == 1

        if not en_comillas and texto.endswith(";"):

            sentencias.append(
                (seccion, "\n".join(buffer).strip())
            )

            buffer = []

    if "".join(buffer).strip():
        sentencias.append((seccion, "\n".join(buffer).strip()))

    return sentencias
