"""
Validaciones de calidad de datos.
Las usan back_up_bd_v4.py (antes del backup)
y restore_backup_v3.py (después de restaurar).
"""

import logging


VALIDACIONES = {

    # ==================================
    # CLAVES ÚNICAS
    # ==================================

    "Duplicados domain": """
        SELECT COUNT(*)
        FROM (
            SELECT domain
            FROM company
            GROUP BY domain
            HAVING COUNT(*) > 1
        )
    """,

    "Duplicados sector": """
        SELECT COUNT(*)
        FROM (
            SELECT sector
            FROM sector
            GROUP BY sector
            HAVING COUNT(*) > 1
        )
    """,

    "Duplicados mail provider": """
        SELECT COUNT(*)
        FROM (
            SELECT mail_provider
            FROM mail_provider
            GROUP BY mail_provider
            HAVING COUNT(*) > 1
        )
    """,

    "Duplicados competidor": """
        SELECT COUNT(*)
        FROM (
            SELECT competitor
            FROM competitor
            GROUP BY competitor
            HAVING COUNT(*) > 1
        )
    """,

    "Duplicados segmento": """
        SELECT COUNT(*)
        FROM (
            SELECT segment
            FROM segment
            GROUP BY segment
            HAVING COUNT(*) > 1
        )
    """,

    "Duplicados plan": """
        SELECT COUNT(*)
        FROM (
            SELECT plan_name
            FROM plan
            GROUP BY plan_name
            HAVING COUNT(*) > 1
        )
    """,

    # ==================================
    # NULOS
    # ==================================

    "Domain nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE domain IS NULL
    """,

    "Domain vacío": """
        SELECT COUNT(*)
        FROM company
        WHERE TRIM(domain) = ''
    """,

    "Name nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE name IS NULL
    """,

    "Province code nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE province_code IS NULL
    """,

    "Sector nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE sector IS NULL
    """,

    "Employees nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE employees IS NULL
    """,

    "Has security team nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE has_security_team IS NULL
    """,

    "Is synthetic nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE is_synthetic IS NULL
    """,

    "Is target nulo": """
        SELECT COUNT(*)
        FROM company
        WHERE is_target IS NULL
    """,

    "Purchase probability nula": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE purchase_probability IS NULL
    """,

    "ARR potencial nulo": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE arr_potential_eur IS NULL
    """,

    "Expected value nulo": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE expected_value_eur IS NULL
    """,

    "Sales tip nulo": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE sales_tip IS NULL
    """,

    "Reason text nulo": """
        SELECT COUNT(*)
        FROM reason
        WHERE reason_text IS NULL
    """,

    "Reason text vacío": """
        SELECT COUNT(*)
        FROM reason
        WHERE TRIM(reason_text) = ''
    """,

    # ==================================
    # RANGOS
    # ==================================

    "Employees negativos": """
        SELECT COUNT(*)
        FROM company
        WHERE employees < 0
    """,

    "Purchase probability fuera de rango": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE purchase_probability < 0
           OR purchase_probability > 1
    """,

    "ARR negativo": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE arr_potential_eur < 0
    """,

    "Expected value negativo": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE expected_value_eur < 0
    """,

    "Expected value superior al ARR": """
        SELECT COUNT(*)
        FROM evaluation
        WHERE expected_value_eur > arr_potential_eur
    """,

    # ==================================
    # INTEGRIDAD REFERENCIAL
    # ==================================

    "Empresas sin evaluación": """
        SELECT COUNT(*)
        FROM company c
        LEFT JOIN evaluation e
            ON c.domain = e.domain
        WHERE e.domain IS NULL
    """,

    "Evaluaciones sin motivos": """
        SELECT COUNT(*)
        FROM evaluation e
        LEFT JOIN reason r
            ON e.domain = r.domain
        WHERE r.domain IS NULL
    """,

    "Pocas razones comerciales": """
        SELECT COUNT(*)
        FROM (
            SELECT
                domain,
                COUNT(*) AS total_reasons
            FROM reason
            GROUP BY domain
            HAVING COUNT(*) < 2
        )
    """,

    "Razones duplicadas": """
        SELECT COUNT(*)
        FROM (
            SELECT
                domain,
                reason_text,
                COUNT(*) AS total
            FROM reason
            GROUP BY domain, reason_text
            HAVING COUNT(*) > 1
        )
    """,

    "Provincia inexistente": """
        SELECT COUNT(*)
        FROM company c
        LEFT JOIN province p
            ON c.province_code = p.province_code
        WHERE p.province_code IS NULL
    """,

    "Sector inexistente": """
        SELECT COUNT(*)
        FROM company c
        LEFT JOIN sector s
            ON c.sector = s.sector
        WHERE s.sector IS NULL
    """,

    "Mail provider inexistente": """
        SELECT COUNT(*)
        FROM company c
        LEFT JOIN mail_provider mp
            ON c.mail_provider = mp.mail_provider
        WHERE c.mail_provider IS NOT NULL
        AND mp.mail_provider IS NULL
    """,

    "Competidor inexistente": """
        SELECT COUNT(*)
        FROM company c
        LEFT JOIN competitor cp
            ON c.competitor = cp.competitor
        WHERE c.competitor IS NOT NULL
        AND cp.competitor IS NULL
    """,

    "Segmento inexistente": """
        SELECT COUNT(*)
        FROM company c
        LEFT JOIN segment sg
            ON c.segment = sg.segment
        WHERE c.segment IS NOT NULL
        AND sg.segment IS NULL
    """,

    "Plan inexistente": """
        SELECT COUNT(*)
        FROM evaluation e
        LEFT JOIN plan p
            ON e.recommended_plan = p.plan_name
        WHERE e.recommended_plan IS NOT NULL
        AND p.plan_name IS NULL
    """
}


def validar_bd(cursor):
    """Devuelve la lista de validaciones que fallan."""

    errores = []

    for nombre, query in VALIDACIONES.items():

        cursor.execute(query)

        resultado = cursor.fetchone()[0]

        if resultado > 0:

            errores.append(f"{nombre}: {resultado} registros")

            logging.error(f"{nombre}: {resultado} registros")

    return errores


TABLAS = [
    "province",
    "sector",
    "mail_provider",
    "competitor",
    "segment",
    "plan",
    "company",
    "evaluation",
    "reason",
]


def contar_tablas(cursor):
    """Devuelve {tabla: número de filas}."""

    conteo = {}

    for tabla in TABLAS:
        cursor.execute(f"SELECT COUNT(*) FROM {tabla}")
        conteo[tabla] = cursor.fetchone()[0]

    return conteo
