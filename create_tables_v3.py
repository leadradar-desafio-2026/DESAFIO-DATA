import logging

import psycopg2

from config import (
    get_connection,
    setup_logging,
    crear_base_si_no_existe,
    SQL_DIR,
    DB_CONFIG
)

# ==========================================
# CONFIGURACIÓN
# ==========================================

SQL_FILE = SQL_DIR / "create_tables_v3.sql"

setup_logging("create_tables")

# ==========================================
# CREACIÓN DEL MODELO
# ==========================================

conn = None

try:

    logging.info("Inicio de la creación de tablas")

    sql_script = SQL_FILE.read_text(encoding="utf-8")

    # Crea la base de datos si todavía no existe
    if crear_base_si_no_existe():
        print(f"Base de datos '{DB_CONFIG['dbname']}' creada")
        logging.info(f"Base de datos {DB_CONFIG['dbname']} creada")

    conn = get_connection()

    # Todo el script en una sola transacción:
    # si algo falla, no se queda a medias.
    with conn:
        with conn.cursor() as cursor:
            cursor.execute(sql_script)

    # ======================================
    # VERIFICACIÓN
    # ======================================

    with conn.cursor() as cursor:

        cursor.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
            AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """)

        tablas = [fila[0] for fila in cursor.fetchall()]

    print(
        f"Base de datos '{DB_CONFIG['dbname']}' lista. "
        f"Tablas:"
    )

    for tabla in tablas:
        print(f"- {tabla}")
        logging.info(f"Tabla disponible: {tabla}")

    logging.info("Creación de tablas finalizada correctamente")

except FileNotFoundError:

    mensaje = f"No se encuentra el archivo {SQL_FILE}"
    logging.error(mensaje)
    print(mensaje)

except psycopg2.Error as e:

    mensaje = f"Error de PostgreSQL: {e}"
    logging.error(mensaje)
    print(mensaje)

finally:

    if conn:
        conn.close()
