"""LeadRadar · Data: último paso del proyecto. Lo guarda todo al final en un único Excel con varias hojas.

Parte del Excel de datos (gathering.py) y del estudio de columnas
(importance.py), cuyas hojas se copian al Excel final.
1. Inventa datos sintéticos a partir de las empresas reales del Excel de datos (synthesize.py).
2. Valida el modelo con validación cruzada dentro de la muestra y entrena el modelo final: una regresión logística
   entrenada con los sintéticos (training.py).
3. Agrupa las empresas con k-means para el mapa de calor (clustering.py).
4. Inventa las empresas con las columnas exactas del contrato y comprueba el contrato y los KPIs (contract.py).
5. Escribe el Excel final (data/LeadRadar_resultados.xlsx), el resultado final en data/empresas.csv (el formato que
   carga scripts/cargar_empresas.py) y el modelo en mejoras/models/modelo_hornetsecurity.joblib (lo usa testing.py).

Uso (desde la raíz del repo):
    python leadradar.py data/Datos_empresas.xlsx --importancia data/Importancia_columnas.xlsx
                                  --muestra data/muestra_inicial.xlsx
"""
import argparse
import csv
import datetime
import json
from copy import copy
from pathlib import Path

import joblib
import openpyxl
import pandas as pd
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font
from scipy.stats import binomtest

from synthesize import COLUMNAS as DESCRIPCION, parecido, resumen, sintetizar
from training import PRODUCTOS, columnas, entrenar, numeros, validar
from contract import (CAMPOS, EXPLICACION_CAMPOS, PERFIL_MIN_EMPLEADOS, a_contrato, base_contrato, comprobaciones,
                      errores_contrato, inventar)
from clustering import mapa_de_calor

PORCENTAJE = ("probabilidad media del modelo", "% que de verdad lo tiene", "ya tienen algún producto",
              "% de las marcadas que no compran", "% de las compradoras no detectadas", *PRODUCTOS.values())


def formatear(ws, color=None):
    """Letra Arial, cabecera en negrita, anchos, porcentajes y euros; color de mapa de calor en las columnas 'color'."""
    for col in ws.columns:
        cabecera = str(col[0].value)
        media_mapa = ws.title == "Mapa de calor" and cabecera.endswith("(media)")
        formato = ("0%" if cabecera in PORCENTAJE or media_mapa and "herramientas" not in cabecera
                   else "0.00" if cabecera == "purchase_probability" or media_mapa
                   else "#,##0" if cabecera.endswith(("_eur", "(mediana)"))
                   else "0.000000" if cabecera.startswith("p-valor") else None)
        ws.column_dimensions[col[0].column_letter].width = 60 if cabecera in ("explicación", "top_reasons", "sales_tip") else 22
        for celda in col:
            celda.font = Font(name="Arial", size=10, bold=celda.row == 1)
            celda.alignment = Alignment(wrap_text=celda.row == 1 or cabecera == "explicación", vertical="top")
            if formato and celda.row > 1 and isinstance(celda.value, (int, float)) and not isinstance(celda.value, bool):
                celda.number_format = formato
    if color:
        ws.conditional_formatting.add(color, ColorScaleRule(start_type="num", start_value=0, start_color="FFFFFF",
                                                            end_type="max", end_color="5B9BD5"))


def copiar(xw, archivo, posicion, solo=None, nombres={}):
    """Copia hojas de otro Excel (valores y formato) al Excel final, a partir de la posición dada."""
    for i, ws0 in enumerate(w for w in openpyxl.load_workbook(archivo).worksheets if solo is None or w.title in solo):
        ws = xw.book.create_sheet(nombres.get(ws0.title, ws0.title), posicion + i)
        for fila in ws0.iter_rows():
            for c0 in fila:
                c = ws.cell(c0.row, c0.column, c0.value)
                c.font, c.fill, c.alignment = copy(c0.font), copy(c0.fill), copy(c0.alignment)
                c.number_format = c0.number_format
        for letra, dim in ws0.column_dimensions.items():
            ws.column_dimensions[letra].width = dim.width


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("datos", help="Excel de datos de las empresas (hoja 'Datos'), de gathering.py")
    ap.add_argument("--importancia", help="Excel del estudio de columnas, para copiar sus hojas al Excel final")
    ap.add_argument("--muestra", help="la muestra inicial (muestra_inicial.xlsx), para copiarla al Excel final")
    ap.add_argument("--empresas", type=int, default=5000, help="cuántas empresas inventar para el contrato")
    ap.add_argument("--repeticiones", type=int, default=10, help="repeticiones de la validación cruzada")
    ap.add_argument("--grupos", type=int, default=4, help="grupos del mapa de calor")
    ap.add_argument("-o", "--salida", default="data/LeadRadar_resultados.xlsx", help="Excel final con todas las hojas")
    ap.add_argument("--csv", default="data/empresas.csv", help="resultado final para scripts/cargar_empresas.py")
    ap.add_argument("--modelo", default=str(Path(__file__).resolve().parent / "mejoras" / "models" / "modelo_hornetsecurity.joblib"),
                    help="dónde guardar el modelo")
    a = ap.parse_args()

    # 1-2. Sintéticos, validación y modelo final
    r = pd.read_excel(a.datos, sheet_name="Datos", dtype=str).fillna("")
    r = r[r["estado_dns"] == "ok"].reset_index(drop=True)
    m = columnas(r).reset_index(drop=True)
    sinteticos = sintetizar(m, 5000, semilla=0)
    acierto, calibracion, prob = validar(m, sintetizar, a.repeticiones)
    modelo = {"modelos": entrenar(sinteticos, len(m)), "productos": PRODUCTOS}

    # Errores por umbral: ¿qué es más probable, no detectar a una compradora o marcar una que no compra?
    y, q = m["alguna_proteccion"].to_numpy() == 1, prob["alguna_proteccion"]
    umbrales = pd.DataFrame([{"umbral": u, "empresas marcadas": int((q >= u).sum()), "aciertos": int(((q >= u) & y).sum()),
                              "marcadas que no compran": int(((q >= u) & ~y).sum()),
                              "compradoras no detectadas": int(((q < u) & y).sum())} for u in (0.5, 0.4, 0.3, 0.2)])
    umbrales.insert(4, "% de las marcadas que no compran",
                    umbrales["marcadas que no compran"] / umbrales["empresas marcadas"].replace(0, float("nan")))
    umbrales["% de las compradoras no detectadas"] = umbrales["compradoras no detectadas"] / y.sum()
    # Intervalos de confianza al 95 % (Wilson) y test de McNemar exacto (binomial sobre los errores)
    ic = lambda k, n: "{:.0%} a {:.0%}".format(*binomtest(int(k), int(n)).proportion_ci(method="wilson")) if n else ""  # noqa: E731
    nd, nc = umbrales["compradoras no detectadas"], umbrales["marcadas que no compran"]
    umbrales.insert(5, "intervalo 95 % (marcadas que no compran)", [ic(k, n) for k, n in zip(nc, umbrales["empresas marcadas"])])
    umbrales["intervalo 95 % (compradoras no detectadas)"] = [ic(k, y.sum()) for k in nd]
    umbrales["p-valor (McNemar)"] = [binomtest(int(i), int(i + j)).pvalue for i, j in zip(nd, nc)]
    umbrales["conclusión"] = ["sin diferencia clara" if p >= 0.05 else "más probable no detectar a una compradora"
                              if i > j else "más probable marcar a una que no compra"
                              for p, i, j in zip(umbrales["p-valor (McNemar)"], nd, nc)]
    u5 = umbrales.iloc[0]
    explicacion_umbral = [
        "Qué se mide: con las probabilidades de la validación (cada empresa con un modelo que no la vio al entrenar), "
        "cuántas empresas de la muestra se marcarían como compradoras con cada umbral y cuántos errores de cada tipo "
        "hay. Compradora = ya tiene algún producto de seguridad, que es lo que se usa para estimar quién compraría.",
        f"Método: validación cruzada estratificada en 5 partes, repetida {a.repeticiones} veces. En cada repetición las "
        f"{len(m)} empresas se reparten en 5 partes con la misma proporción de compradoras; el modelo se entrena con 4 "
        "partes (con datos sintéticos inventados solo con esas 4) y calcula la probabilidad de las empresas de la "
        "quinta, que no ha visto. Cada empresa recibe así una probabilidad por repetición, y se usa la media. Después, "
        "para cada umbral: marcadas = probabilidad igual o mayor que el umbral; % de las marcadas que no compran = "
        "marcadas sin producto / marcadas (1 - precisión); % de las compradoras no detectadas = compradoras por debajo "
        "del umbral / empresas con producto (1 - sensibilidad o recall).",
        "Dos tipos de error: compradoras no detectadas (tienen producto pero su probabilidad no llega al umbral) y "
        "marcadas que no compran (pasan el umbral pero no tienen producto).",
        f"Con el umbral de los KPIs (0,5): de las {int(y.sum())} empresas que tienen producto, el modelo no detecta "
        f"{int(u5['compradoras no detectadas'])} ({u5['% de las compradoras no detectadas']:.0%}); de las "
        f"{int(u5['empresas marcadas'])} que marca, {int(u5['marcadas que no compran'])} no lo tienen "
        f"({u5['% de las marcadas que no compran']:.0%}). Es más probable no detectar a una compradora que marcar como "
        "compradora a una que no lo es.",
        f"Por qué: el modelo es prudente. Solo el {y.mean():.0%} de las empresas tiene algún producto, así que las "
        f"probabilidades salen bajas (media {q.mean():.2f}) y pocas pasan de 0,5. Además, una empresa solo cuenta como "
        "compradora si su producto deja rastro público; productos como las copias de seguridad no lo dejan, así que "
        "seguramente hay aún más compradoras sin detectar.",
        "Intervalos de confianza al 95 % (método de Wilson): entre qué valores estaría cada porcentaje con un 95 % de "
        f"confianza. Con {len(m)} empresas son anchos; si los de los dos errores no se tocan, la diferencia es clara.",
        "Contraste de hipótesis (test de McNemar exacto). Hipótesis nula: cuando el modelo se equivoca, es igual de "
        "probable que sea por no detectar a una compradora que por marcar a una que no compra (50 % y 50 %). Se cuentan "
        "los errores de cada tipo y se hace un test binomial exacto. Comparar los dos porcentajes equivale a comparar el "
        "número de errores de cada tipo, porque los aciertos están en los dos denominadores; por eso no sirve el test "
        "habitual de dos proporciones, que pide muestras independientes. p-valor menor que 0,05 = diferencia "
        "significativa (columna 'conclusión').",
        "Límites del test: trata las empresas como independientes, pero sus probabilidades salen de modelos de la "
        "validación cruzada entrenados con datos que se solapan, así que el p-valor es aproximado (algo optimista). Dice "
        "qué error es más frecuente con cada umbral, no qué umbral usar.",
        "Bajar el umbral detecta más compradoras a cambio de marcar más empresas que no compran. Si perder una "
        "compradora cuesta más que una llamada de más, conviene un umbral más bajo (por ejemplo 0,3). Es una decisión "
        "de negocio.",
        f"Son {len(m)} empresas: cada una cuenta mucho y los porcentajes son aproximados.",
    ]

    # 3. Mapa de calor
    mapa = mapa_de_calor(m, {PRODUCTOS[p]: prob[p] for p in PRODUCTOS}, a.grupos)

    # 4. Empresas del contrato y comprobaciones
    base = base_contrato(r)
    inventadas = inventar(base, a.empresas, semilla=0)
    # Probabilidad media de las inventadas: con ella se eligen los motivos, también en la API para empresas reales
    modelo["media"] = float(modelo["modelos"]["alguna_proteccion"].predict_proba(numeros(inventadas))[:, 1].mean())
    for ruta in (a.modelo, a.salida, a.csv):
        Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(modelo, a.modelo)
    empresas = [e for e in a_contrato(inventadas, modelo, modelo["media"])
                if e["employees"] > PERFIL_MIN_EMPLEADOS]  # el estudio es de empresas de más de 25 empleados
    malas = {e["domain"]: errores_contrato(e) for e in empresas if errores_contrato(e)}
    if malas:
        raise SystemExit(f"{len(malas)} empresas no cumplen el contrato, por ejemplo: {list(malas.items())[:3]}")
    comprob = comprobaciones(empresas)
    contrato = pd.DataFrame(empresas)
    contrato["top_reasons"] = contrato["top_reasons"].map(lambda x: json.dumps(x, ensure_ascii=False))

    # 5. Excel
    comparacion = pd.DataFrame([{"columna": c, f"muestra ({len(m)})": resumen(m, c),
                                 f"sintéticos ({len(sinteticos)})": resumen(sinteticos, c),
                                 "parecido": f"{100 * parecido(sinteticos[c], m[c]):.0f} %"} for c in m.columns])
    auc = "; ".join(f"{f.producto}: {f._2:.2f}" for f in acierto.itertuples())
    hojas = [
        ("Empresas (contrato)", f"Las {len(contrato)} empresas inventadas, con las columnas exactas del contrato en su orden: "
                                "es la hoja para montar la API. top_reasons es una lista en formato JSON; las celdas "
                                "vacías son null; province_code es texto de 2 dígitos."),
        ("Cómo se calcula cada columna", "De dónde sale y cómo se calcula cada columna de 'Empresas (contrato)'."),
        ("Comprobaciones", "Apartado 1 del documento de KPIs (v0.2) y formato del contrato: "
                           + ("todas correctas." if (comprob["empresas con error"] == 0).all() else "HAY ERRORES.")),
        *([("Muestra inicial", "Las empresas reales de la muestra inicial (muestra_inicial.xlsx) con las que empieza el "
                               "proyecto.")] if a.muestra else []),
        ("Columnas de los datos", "Qué es y de dónde sale cada columna de los datos de las empresas (paso 1, "
                                  "gathering.py)."),
        *([("Columnas - resumen y siguientes", "Estudio de columnas (importance.py) con las empresas de la muestra: "
                                              "qué columnas ayudan a predecir cada producto. El modelo usa siempre sus "
                                              "8 columnas, elegidas con un estudio anterior con más empresas; con pocas "
                                              "empresas el estudio es más débil y su lista puede ser distinta.")]
          if a.importancia else []),
        ("Validación", f"Acierto (AUC) del modelo con validación cruzada en 5 partes dentro de la muestra, repetida "
                       f"{a.repeticiones} veces, entrenando con sintéticos generados solo con la parte de entrenamiento. "
                       f"AUC: 0,5 = azar, 1 = acierta siempre. {auc}."),
        ("Calibración", "Si las probabilidades son creíbles: en 5 grupos de empresas, probabilidad media del modelo "
                        "frente al % que de verdad tiene el producto."),
        ("Errores por umbral", "Qué es más probable: no detectar a una compradora o marcar como compradora a una que "
                               "no lo es, según el umbral de probabilidad. Con su explicación."),
        ("Mapa de calor", f"{a.grupos} grupos de empresas parecidas (k-means) y su probabilidad media de cada producto."),
        ("Datos sintéticos", f"Las {len(sinteticos)} filas inventadas con las que se entrena el modelo final (cuentan como "
                             f"{len(m)} empresas)."),
        ("Sintéticos vs muestra", "Cuánto se parece cada columna de los sintéticos a la muestra real."),
    ]
    explicacion = pd.DataFrame(
        [("Qué es", f"Resultados de Data para LeadRadar, generados con leadradar.py el "
                    f"{datetime.date.today():%d/%m/%Y}.")]
        + [(f"Hoja '{h}'", d) for h, d in hojas]
        + [("Modelo", "Regresión logística por producto con 8 columnas fijas, elegidas con un estudio anterior con "
                      "más empresas: protección web CDN/WAF, facturación, Microsoft 365, subdominios con certificado, "
                      "herramientas en la nube, proveedor de DNS (Cloudflare o nube grande), gestión de Apple y "
                      "SharePoint. purchase_probability es su probabilidad de 'cualquier producto de seguridad'."),
           ("Empresas inventadas", f"A partir de {len(base)} empresas reales del perfil del cliente: hasta 300 "
                                   "empleados, sin sector IT y sin el correo protegido por Hornetsecurity o Proofpoint. "
                                   "Se quitan las inventadas con 25 empleados o menos. Todas llevan is_synthetic = true "
                                   "y un dominio .example, que nunca es una web real."),
           ("Pendiente de confirmar", "Reglas de recommended_plan (provisionales hasta saber qué incluye cada plan); "
                                      "has_security_team = true si se ven ofertas de ciberseguridad o una certificación "
                                      "de seguridad; los sectores sin equivalente en el contrato van al más parecido.")]
        + [(f"Columna {c}", d) for c, d in DESCRIPCION.items() if c in m.columns],
        columns=["apartado", "explicación"])

    with pd.ExcelWriter(a.salida, engine="openpyxl") as xw:
        campos = pd.DataFrame(EXPLICACION_CAMPOS, columns=["columna", "explicación"])
        for nombre, tabla in [("Empresas (contrato)", contrato), ("Cómo se calcula cada columna", campos),
                              ("Resumen", explicacion), ("Comprobaciones", comprob), ("Validación", acierto),
                              ("Calibración", calibracion), ("Errores por umbral", umbrales), ("Mapa de calor", mapa), ("Datos sintéticos", sinteticos),
                              ("Sintéticos vs muestra", comparacion)]:
            tabla.to_excel(xw, sheet_name=nombre, index=False)
            formatear(xw.sheets[nombre], f"C2:E{len(mapa) + 1}" if nombre == "Mapa de calor" else None)
        ws = xw.sheets["Errores por umbral"]  # la explicación, debajo de la tabla
        for i, texto in enumerate(["Explicación", *explicacion_umbral], start=len(umbrales) + 3):
            ws.cell(i, 1, texto).font = Font(name="Arial", size=10, bold=texto == "Explicación")
            ws.cell(i, 1).alignment = Alignment(wrap_text=True, vertical="top")
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=len(umbrales.columns))
            ws.row_dimensions[i].height = 13 * (len(texto) // 170 + 1)
        # Hojas de los pasos anteriores, tal cual, detrás de Comprobaciones
        n = 4
        if a.muestra:
            copiar(xw, a.muestra, n, solo=["Muestra inicial"])
            n += 1
        copiar(xw, a.datos, n, solo=["Leyenda"], nombres={"Leyenda": "Columnas de los datos"})
        if a.importancia:
            copiar(xw, a.importancia, n + 1, nombres={"Resumen": "Columnas - resumen"})
    print(comprob[["comprobación", "resultado"]].to_string(index=False))
    # El resultado final, en el formato que carga scripts/cargar_empresas.py: true/false, null = vacío, listas en JSON
    texto = lambda v: ("" if v is None else str(v).lower() if isinstance(v, bool)  # noqa: E731
                       else json.dumps(v, ensure_ascii=False) if isinstance(v, list) else str(v))
    with open(a.csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CAMPOS)
        w.writerows([texto(e[c]) for c in CAMPOS] for e in empresas)
    print(f"-> {a.salida}, {a.csv} ({len(empresas)} empresas) y {a.modelo}")


if __name__ == "__main__":
    main()
