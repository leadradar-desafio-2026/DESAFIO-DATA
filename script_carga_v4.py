import json
import logging

import pandas as pd
import psycopg2

from psycopg2.extras import execute_values

from config import (
    get_connection,
    setup_logging,
    CSV_FILE
)

# ==========================================
# CONFIGURACIÓN
# ==========================================

setup_logging("carga")

UMBRAL_PRIORITARIO = 0.80

# Proveedores que se marcan como Microsoft
PALABRAS_MICROSOFT = (
    "microsoft",
    "m365",
    "outlook",
    "office365",
    "office 365",
    "exchange",
    "hotmail",
)

# ==========================================
# UTILIDADES
# ==========================================

def valor(v):
    """
    Convierte un valor de pandas a un tipo que entiende
    psycopg2: NaN pasa a None y los tipos de numpy
    (int64, float64, bool_) pasan a tipos de Python.
    """

    if v is None:
        return None

    if isinstance(v, (list, dict)):
        return v

    if pd.isna(v):
        return None

    if hasattr(v, "item"):
        return v.item()

    return v


def booleano(v, por_defecto=None):
    """Acepta True/False, 1/0, 'true', 'sí', 'yes'..."""

    v = valor(v)

    if v is None:
        return por_defecto

    if isinstance(v, bool):
        return v

    if isinstance(v, (int, float)):
        return bool(v)

    texto = str(v).strip().lower()

    if texto in ("true", "t", "1", "si", "sí", "s", "yes", "y"):
        return True

    if texto in ("false", "f", "0", "no", "n"):
        return False

    raise ValueError(f"Valor booleano no válido: {v!r}")


def entero(v):
    v = valor(v)
    return None if v is None else int(round(float(v)))


def es_microsoft(proveedor):
    texto = str(proveedor).lower()
    return any(p in texto for p in PALABRAS_MICROSOFT)


def unicos(columna):
    return [
        valor(v)
        for v in df[columna].dropna().unique()
    ]


def insertar(cursor, tabla, columnas, filas, conflicto):
    """Inserta en bloque e ignora los duplicados."""

    if not filas:
        return 0

    sql = (
        f"INSERT INTO {tabla} ({', '.join(columnas)}) "
        f"VALUES %s "
        f"ON CONFLICT ({conflicto}) DO NOTHING"
    )

    execute_values(cursor, sql, filas, page_size=1000)

    logging.info(f"{tabla}: {len(filas)} filas enviadas")

    return len(filas)

# ==========================================
# DATASET
# ==========================================

# province_code como texto: si no, "08" se
# leería como el número 8 y se perdería el cero.
df = pd.read_csv(
    CSV_FILE,
    dtype={"province_code": str}
)

df["province_code"] = df["province_code"].str.strip().str.zfill(2)

df["domain"] = df["domain"].str.strip().str.lower()

# ==========================================
# CARGA (una sola transacción)
# ==========================================

conn = None

try:

    logging.info(f"Inicio de la carga desde {CSV_FILE}")

    conn = get_connection()

    with conn:
        with conn.cursor() as cursor:

            # ------------------------------
            # LOOKUP TABLES
            # ------------------------------

            insertar(
                cursor, "province", ["province_code"],
                [(v,) for v in unicos("province_code")],
                "province_code"
            )

            insertar(
                cursor, "sector", ["sector"],
                [(v,) for v in unicos("sector")],
                "sector"
            )

            insertar(
                cursor, "mail_provider",
                ["mail_provider", "is_microsoft"],
                [(v, es_microsoft(v)) for v in unicos("mail_provider")],
                "mail_provider"
            )

            insertar(
                cursor, "competitor", ["competitor"],
                [(v,) for v in unicos("competitor")],
                "competitor"
            )

            insertar(
                cursor, "segment", ["segment"],
                [(v,) for v in unicos("segment")],
                "segment"
            )

            planes = {
                p.strip()
                for p in unicos("recommended_plan")
                if str(p).strip()
            }

            insertar(
                cursor, "plan", ["plan_name"],
                [(v,) for v in sorted(planes)],
                "plan_name"
            )

            # ------------------------------
            # COMPANY
            # ------------------------------

            filas_company = []

            for _, row in df.iterrows():

                filas_company.append((
                    row["domain"],
                    valor(row["name"]),
                    row["province_code"],
                    valor(row["sector"]),
                    entero(row["employees"]),
                    booleano(row["has_security_team"]),
                    booleano(row.get("is_synthetic"), False),
                    valor(row.get("mail_provider")),
                    valor(row.get("competitor")),
                    valor(row.get("segment")),
                    booleano(row["is_target"]),
                ))

            insertar(
                cursor, "company",
                [
                    "domain", "name", "province_code",
                    "sector", "employees",
                    "has_security_team", "is_synthetic",
                    "mail_provider", "competitor",
                    "segment", "is_target"
                ],
                filas_company,
                "domain"
            )

            # ------------------------------
            # EVALUATION
            # ------------------------------

            filas_evaluation = []

            sin_plan_prioritarias = 0

            for _, row in df.iterrows():

                probabilidad = valor(row["purchase_probability"])

                plan = valor(row["recommended_plan"])

                # Sin plan recomendado: se guarda NULL
                # (en blanco). Un texto vacío o con
                # espacios también cuenta como sin plan,
                # porque '' rompería la clave foránea.
                if plan is not None and not str(plan).strip():
                    plan = None
                elif plan is not None:
                    plan = str(plan).strip()

                if (
                    plan is None
                    and probabilidad is not None
                    and probabilidad >= UMBRAL_PRIORITARIO
                ):
                    sin_plan_prioritarias += 1

                filas_evaluation.append((
                    row["domain"],
                    probabilidad,
                    plan,
                    entero(row["arr_potential_eur"]),
                    entero(row["expected_value_eur"]),
                    valor(row["sales_tip"]),
                ))

            insertar(
                cursor, "evaluation",
                [
                    "domain", "purchase_probability",
                    "recommended_plan", "arr_potential_eur",
                    "expected_value_eur", "sales_tip"
                ],
                filas_evaluation,
                "domain"
            )

            logging.info(
                "Oportunidades prioritarias sin plan "
                f"(se dejan en blanco): {sin_plan_prioritarias}"
            )

            # ------------------------------
            # REASON
            # ------------------------------

            filas_reason = []

            for _, row in df.iterrows():

                if pd.isna(row["top_reasons"]):
                    continue

                razones = json.loads(row["top_reasons"])

                for razon in razones:

                    razon = str(razon).strip()

                    if razon:
                        filas_reason.append((row["domain"], razon))

            insertar(
                cursor, "reason",
                ["domain", "reason_text"],
                filas_reason,
                "domain, reason_text"
            )

    # Al salir del "with conn" se hace COMMIT;
    # si hubo cualquier error, ROLLBACK de todo.

    logging.info("Carga finalizada correctamente")

    print("Datos cargados correctamente.")
    print(f"- Empresas en el CSV: {len(filas_company)}")
    print(f"- Motivos comerciales: {len(filas_reason)}")
    print(
        f"- Oportunidades prioritarias (>= {UMBRAL_PRIORITARIO}) "
        f"sin plan, en blanco: {sin_plan_prioritarias}"
    )

except (psycopg2.Error, ValueError, KeyError) as e:

    mensaje = f"Carga cancelada, no se ha guardado nada: {e}"
    logging.error(mensaje)
    print(mensaje)

finally:

    if conn:
        conn.close()
