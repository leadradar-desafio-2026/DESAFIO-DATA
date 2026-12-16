"""
Backup de la base de datos en un archivo .sql.

Solo usa Python (psycopg2): no necesita tener instalados
pg_dump ni psql. El archivo generado contiene la
estructura (create_tables_v3.sql) y todos los datos, y se
puede restaurar con restore_backup_v3.py.
"""

import logging

import psycopg2

from config import (
    get_connection,
    setup_logging,
    DB_CONFIG,
    BACKUP_DIR,
    SQL_DIR,
    FECHA
)

from validaciones_v4 import (
    validar_bd,
    TABLAS
)

# ==========================================
# CONFIGURACIÓN
# ==========================================

DB_NAME = DB_CONFIG["dbname"]

SCHEMA_FILE = SQL_DIR / "create_tables_v3.sql"

FILAS_POR_INSERT = 500

# Tablas con columna IDENTITY: hay que insertar su id
# tal cual y después ajustar el contador.
IDENTITY = {"reason": "reason_id"}

# ==========================================
# GENERACIÓN DEL BACKUP
# ==========================================

def generar_backup(conn, ruta):
    """
    Escribe en `ruta` un .sql con la estructura y los
    datos de todas las tablas. Devuelve {tabla: filas}.
    """

    esquema = SCHEMA_FILE.read_text(encoding="utf-8")

    conteo = {}

    with conn.cursor() as cursor, open(
        ruta, "w", encoding="utf-8", newline="\n"
    ) as f:

        f.write(
            f"-- Backup de la base '{DB_NAME}'\n"
            f"-- Generado: {FECHA}\n"
            f"-- Restaurar con: python restore_backup_v3.py\n\n"
            "BEGIN;\n\n"
        )

        # Borrar las tablas en orden inverso
        # (primero las que tienen claves foráneas)
        f.write(
            "DROP TABLE IF EXISTS "
            + ", ".join(reversed(TABLAS))
            + " CASCADE;\n\n"
        )

        f.write(esquema)
        f.write("\n\n")

        for tabla in TABLAS:

            cursor.execute(f"SELECT * FROM {tabla} ORDER BY 1")

            columnas = [c.name for c in cursor.description]

            filas = cursor.fetchall()

            conteo[tabla] = len(filas)

            f.write(f"-- {tabla}: {len(filas)} filas\n")

            if not filas:
                f.write("\n")
                continue

            override = (
                " OVERRIDING SYSTEM VALUE"
                if tabla in IDENTITY else ""
            )

            plantilla = "(" + ", ".join(["%s"] * len(columnas)) + ")"

            for i in range(0, len(filas), FILAS_POR_INSERT):

                bloque = filas[i:i + FILAS_POR_INSERT]

                valores = ",\n".join(
                    cursor.mogrify(plantilla, fila).decode("utf-8")
                    for fila in bloque
                )

                f.write(
                    f"INSERT INTO {tabla} ({', '.join(columnas)})"
                    f"{override} VALUES\n{valores};\n"
                )

            if tabla in IDENTITY:

                columna = IDENTITY[tabla]

                f.write(
                    f"SELECT setval("
                    f"pg_get_serial_sequence('{tabla}', '{columna}'), "
                    f"(SELECT MAX({columna}) FROM {tabla}));\n"
                )

            f.write("\n")

        f.write("COMMIT;\n")

    return conteo


# ==========================================
# PROCESO DE BACKUP
# ==========================================

def main():

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    setup_logging("backup", BACKUP_DIR)

    conn = None

    try:

        logging.info("Inicio del proceso de backup")

        conn = get_connection()

        # ----------------------------------
        # VALIDACIONES DE CALIDAD
        # ----------------------------------

        with conn.cursor() as cursor:
            errores = validar_bd(cursor)

        if errores:

            logging.error("Validación fallida")

            print(
                "Backup cancelado. Errores encontrados: "
                f"{len(errores)}"
            )

            for error in errores:
                print(f"- {error}")

            return

        logging.info("Todas las validaciones superadas")

        # ----------------------------------
        # BACKUP .SQL
        # ----------------------------------

        backup_sql = BACKUP_DIR / f"{DB_NAME}_{FECHA}.sql"

        conteo = generar_backup(conn, backup_sql)

        for tabla, total in conteo.items():
            logging.info(f"{tabla}: {total} filas")

        logging.info(f"Backup SQL generado: {backup_sql}")

        logging.info("Proceso finalizado correctamente")

        print("Backup completado con éxito.")
        print(f"- {backup_sql}")
        print(
            f"- {conteo['company']} empresas, "
            f"{conteo['evaluation']} evaluaciones, "
            f"{conteo['reason']} motivos"
        )

    except (psycopg2.Error, OSError) as e:

        logging.error(f"ERROR CRÍTICO: {e}")

        print("Backup cancelado.")
        print(str(e))

    finally:

        if conn:
            conn.close()


if __name__ == "__main__":
    main()
