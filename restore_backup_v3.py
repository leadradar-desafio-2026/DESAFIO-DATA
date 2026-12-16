"""
Restaura la base de datos desde un backup .sql
generado por back_up_bd_v4.py.

Solo usa Python (psycopg2): no necesita tener instalados
pg_restore ni psql.

Uso:
    python restore_backup_v3.py                     -> usa el backup más reciente
    python restore_backup_v3.py backup/archivo.sql  -> usa ese backup
"""

import sys
import logging

from pathlib import Path

import psycopg2

from config import (
    get_connection,
    setup_logging,
    crear_base_si_no_existe,
    DB_CONFIG,
    BACKUP_DIR,
    FECHA
)

from validaciones_v4 import (
    validar_bd,
    contar_tablas
)

from back_up_bd_v4 import generar_backup

# ==========================================
# CONFIGURACIÓN
# ==========================================

DB_NAME = DB_CONFIG["dbname"]

# Además de restaurar la base principal, carga el
# backup en una base aparte para poder compararlas.
# Si tu usuario no puede crear bases, ponlo a False.
RESTAURAR_COPIA = True

DB_RESTORED = f"{DB_NAME}_restored"


def elegir_backup():

    if len(sys.argv) > 1:
        return Path(sys.argv[1])

    backups = sorted(BACKUP_DIR.glob(f"{DB_NAME}_*.sql"))

    if not backups:
        raise RuntimeError(
            f"No hay ningún backup .sql en {BACKUP_DIR}/. "
            "Ejecuta antes back_up_bd_v4.py"
        )

    return backups[-1]


def ejecutar_sql(script, dbname=None):
    """
    Ejecuta el backup completo. El propio archivo
    lleva BEGIN y COMMIT: si algo falla, no se
    aplica nada.
    """

    conn = get_connection(dbname)
    conn.autocommit = True

    try:
        with conn.cursor() as cursor:
            cursor.execute(script)
    finally:
        conn.close()

# ==========================================
# PROCESO DE RESTAURACIÓN
# ==========================================

def main():

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    setup_logging("restore", BACKUP_DIR)

    conn = None

    try:

        logging.info("Inicio del proceso de restauración")

        backup_sql = elegir_backup()

        if not backup_sql.exists():
            raise RuntimeError(f"No existe el backup {backup_sql}")

        print(f"Backup a restaurar: {backup_sql}")

        logging.info(f"Backup a restaurar: {backup_sql}")

        script = backup_sql.read_text(encoding="utf-8")

        crear_base_si_no_existe()

        # ----------------------------------
        # COPIA PREVENTIVA DEL ESTADO ACTUAL
        # ----------------------------------

        pre_restore = BACKUP_DIR / f"pre_restore_{FECHA}.sql"

        conn = get_connection()

        try:
            generar_backup(conn, pre_restore)

            logging.info(f"Copia preventiva creada: {pre_restore}")

            print(f"Copia preventiva creada: {pre_restore}")

        except psycopg2.errors.UndefinedTable:

            # Base vacía: no hay nada que guardar
            conn.rollback()

            pre_restore.unlink(missing_ok=True)

            print("La base estaba vacía: no se crea copia preventiva")

        conn.close()
        conn = None

        # ----------------------------------
        # RESTAURACIÓN
        # ----------------------------------

        ejecutar_sql(script)

        logging.info("Base restaurada desde backup .sql")

        print("Base de datos restaurada")

        # ----------------------------------
        # COPIA EN BASE APARTE
        # ----------------------------------

        if RESTAURAR_COPIA:

            crear_base_si_no_existe(DB_RESTORED)

            ejecutar_sql(script, DB_RESTORED)

            logging.info(f"Copia restaurada en {DB_RESTORED}")

            print(f"Copia restaurada también en la base {DB_RESTORED}")

        # ----------------------------------
        # VALIDACIÓN POST-RESTAURACIÓN
        # ----------------------------------

        conn = get_connection()

        with conn.cursor() as cursor:

            conteo = contar_tablas(cursor)

            print("\nVALIDACIÓN DE TABLAS")

            for tabla, total in conteo.items():
                print(f"{tabla}: {total} registros")
                logging.info(f"{tabla}: {total} registros")

            errores = validar_bd(cursor)

        print("\nRESUMEN")
        print(f"COMPANY: {conteo['company']}")
        print(f"EVALUATION: {conteo['evaluation']}")
        print(f"REASON: {conteo['reason']}")

        if errores:

            print("\nRESTAURACIÓN COMPLETADA CON INCIDENCIAS")

            for error in errores:
                print(f"- {error}")
                logging.warning(error)

            if pre_restore.exists():
                print(
                    "\nSi quieres volver al estado anterior: "
                    f"python restore_backup_v3.py {pre_restore}"
                )

        else:

            print(
                "\nTodas las validaciones posteriores "
                "a la restauración han sido superadas."
            )

            logging.info("Validación post-restauración correcta")

    except (psycopg2.Error, RuntimeError, OSError) as e:

        logging.error(f"ERROR CRÍTICO: {e}")

        print("Error durante la restauración. No se ha aplicado ningún cambio.")
        print(str(e))

    finally:

        if conn:
            conn.close()

        logging.info("Proceso de restauración finalizado")


if __name__ == "__main__":
    main()
