import logging

import pandas as pd
import psycopg2

from config import (
    get_connection,
    setup_logging,
    split_sql,
    SQL_DIR
)

# ==========================================
# CONFIGURACIÓN
# ==========================================

SQL_FILE = SQL_DIR / "queries_v4.sql"

setup_logging("queries")

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)

# ==========================================
# EJECUCIÓN
# ==========================================

conn = None

try:

    logging.info("Inicio de la ejecución de consultas")

    consultas = split_sql(
        SQL_FILE.read_text(encoding="utf-8")
    )

    conn = get_connection()

    seccion_actual = None

    for seccion, consulta in consultas:

        if seccion != seccion_actual:

            print("\n" + "=" * 60)
            print(seccion)
            print("=" * 60)

            seccion_actual = seccion

        try:

            with conn.cursor() as cursor:

                cursor.execute(consulta)

                if cursor.description:

                    # Consulta que devuelve filas (SELECT)
                    columnas = [c.name for c in cursor.description]

                    df = pd.DataFrame(
                        cursor.fetchall(),
                        columns=columnas
                    )

                    if df.empty:
                        print("\n(sin resultados)")
                    else:
                        # Los NULL se muestran en blanco
                        # (por ejemplo, evaluaciones sin plan)
                        print()
                        print(df.to_string(index=False, na_rep=""))

                    logging.info(
                        f"[{seccion}] {len(df)} filas devueltas"
                    )

                else:

                    # INSERT / UPDATE / DELETE
                    print(
                        f"\nFilas afectadas: {cursor.rowcount}"
                    )

                    logging.info(
                        f"[{seccion}] {cursor.rowcount} filas afectadas"
                    )

            conn.commit()

        except psycopg2.Error as e:

            # Sin rollback, PostgreSQL bloquea la
            # transacción y fallarían las siguientes.
            conn.rollback()

            print(f"\nError en la consulta: {e}")

            logging.error(
                f"[{seccion}] Error: {e}\n{consulta}"
            )

    logging.info("Ejecución de consultas finalizada")

    print("\nConsultas ejecutadas.")

except FileNotFoundError:

    mensaje = f"No se encuentra el archivo {SQL_FILE}"
    logging.error(mensaje)
    print(mensaje)

except psycopg2.Error as e:

    mensaje = f"Error de conexión con PostgreSQL: {e}"
    logging.error(mensaje)
    print(mensaje)

finally:

    if conn:
        conn.close()
