"""Genera una tabla sintética (inventada) a partir de la muestra de 200 empresas (Muestra_200_empresas.xlsx),
con las 5 columnas importantes y la respuesta de cada producto. La hoja "Explicación" cuenta cómo se hace.

Uso:  python datos_sinteticos.py Muestra_200_empresas.xlsx -n 5000 -o Datos_sinteticos.xlsx
"""
import argparse

import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font
from scipy.stats import ks_2samp
from sklearn.tree import DecisionTreeRegressor

COLUMNAS = {
    "web_proteccion_cdn_waf": "1 = su web tiene protección (CDN o WAF), 0 = no.",
    "facturacion_miles_eur": "Facturación en miles de euros.",
    "microsoft_365": "1 = usa Microsoft 365, 0 = no.",
    "n_subdominios_certificados": "Número de subdominios con certificado. Vacío = crt.sh no respondió.",
    "saas": "Número de herramientas en la nube, sin contar las de Microsoft, Google y Apple.",
    "seguridad_correo": "Respuesta: 1 = ya tiene filtro de correo.",
    "herramienta_dmarc": "Respuesta: 1 = ya tiene herramienta DMARC de pago.",
    "concienciacion": "Respuesta: 1 = ya tiene formación en concienciación (pocas empresas: orientativo).",
    "cliente_grupo": "Respuesta: 1 = ya es cliente del grupo Hornetsecurity.",
    "alguna_proteccion": "Respuesta: 1 = tiene alguna de las cuatro anteriores.",
}
PRODUCTOS = ["seguridad_correo", "herramienta_dmarc", "concienciacion", "cliente_grupo"]


def sintetizar(t, n, semilla=0, min_hoja=10):
    """Rellena las filas nuevas columna a columna. La primera se sortea entre los valores reales. Cada columna
    siguiente se sortea entre las empresas reales que se parecen en las columnas anteriores: un árbol de
    decisión agrupa a las empresas parecidas (al menos 10 por grupo) y se elige al azar el valor de una de ellas."""
    rng = np.random.default_rng(semilla)
    cols = [c for c in COLUMNAS if c != "alguna_proteccion"]
    s = pd.DataFrame({cols[0]: rng.choice(t[cols[0]].to_numpy(), n)})
    for j, c in enumerate(cols[1:], start=1):
        antes_real, antes_nueva = t[cols[:j]].fillna(-1), s[cols[:j]].fillna(-1)  # -1 = vacío
        arbol = DecisionTreeRegressor(min_samples_leaf=min_hoja, random_state=semilla).fit(antes_real, t[c].fillna(-1))
        hoja_real, hoja_nueva = arbol.apply(antes_real), arbol.apply(antes_nueva)
        valores = t[c].to_numpy()
        grupos = {h: valores[hoja_real == h] for h in np.unique(hoja_real)}
        s[c] = [rng.choice(grupos[h]) for h in hoja_nueva]
    # La facturación se mueve un poco (unos ±5 %) para que ninguna fila lleve la cifra exacta de una empresa real
    s["facturacion_miles_eur"] = (s["facturacion_miles_eur"] * np.exp(rng.normal(0, 0.05, n))).round()
    s["alguna_proteccion"] = s[PRODUCTOS].max(axis=1)
    return s


def parecido(a, b):
    """1 - la mayor diferencia entre las dos distribuciones (Kolmogórov-Smirnov). Los vacíos cuentan como -1."""
    return 1 - ks_2samp(a.fillna(-1), b.fillna(-1)).statistic


def resumen(d, c):
    """Mediana, media o porcentaje, con números a la española (41.584 y 30,2)."""
    if c in ("facturacion_miles_eur", "n_subdominios_certificados"):
        x = f"{d[c].median():,.0f} (mediana)"
    else:
        x = f"{d[c].mean():.2f} (media)" if c == "saas" else f"{100 * d[c].mean():.1f} %"
    return x.replace(",", "_").replace(".", ",").replace("_", ".")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("muestra", help="Excel con la muestra (hoja 'Muestra')")
    ap.add_argument("-n", "--filas", type=int, default=5000)
    ap.add_argument("-o", "--salida", default="Datos_sinteticos.xlsx")
    a = ap.parse_args()
    m = pd.read_excel(a.muestra, sheet_name="Muestra")[list(COLUMNAS)]
    s = sintetizar(m, a.filas)

    texto = pd.DataFrame([
        ("Qué es", f"Una tabla inventada de {len(s)} filas que copia los patrones de la muestra de {len(m)} empresas "
                   f"reales ({a.muestra}). Ninguna fila es una empresa real."),
        *[(f"Columna {c}", d) for c, d in COLUMNAS.items()],
        ("Cómo se inventa cada fila", "Columna a columna. Cada valor se sortea entre las empresas de la muestra que se "
                                      "parecen en las columnas ya rellenadas: un árbol de decisión las agrupa (al "
                                      "menos 10 por grupo). Es el método CART del paquete synthpop. La facturación "
                                      "se mueve un poco (unos ±5 %) para no repetir la cifra exacta de ninguna empresa."),
        ("Cómo se mide el parecido", "1 menos la mayor diferencia entre las dos distribuciones (prueba de "
                                     "Kolmogórov-Smirnov). En una columna de sí/no es 1 menos la diferencia de "
                                     "porcentajes: un 16 % frente a un 14 % da un 98 %."),
        ("Cuidado", "No añaden información nueva: solo más filas con los patrones de la muestra. No los uses para "
                    "medir el acierto final del modelo. Como salen de datos de SABI, solo sirven para el proyecto "
                    "del bootcamp."),
    ], columns=["apartado", "explicación"])
    comparacion = pd.DataFrame([{"columna": c, f"muestra ({len(m)})": resumen(m, c), f"sintéticos ({len(s)})": resumen(s, c),
                                 "parecido": f"{100 * parecido(s[c], m[c]):.0f} %"} for c in COLUMNAS])

    with pd.ExcelWriter(a.salida, engine="openpyxl") as xw:
        s.to_excel(xw, sheet_name="Datos sintéticos", index=False)
        texto.to_excel(xw, sheet_name="Explicación", index=False)
        comparacion.to_excel(xw, sheet_name="Explicación", index=False, startrow=len(texto) + 3)
        for hoja in xw.sheets.values():
            for celda in (c for f in hoja.iter_rows() for c in f):
                celda.font = Font(name="Arial", size=10, bold=celda.font.bold)
                celda.alignment = Alignment(wrap_text=True, vertical="top")
            for col in "ABCDEFGHIJ":
                hoja.column_dimensions[col].width = 22
        ws = xw.sheets["Explicación"]
        ws.column_dimensions["B"].width = 90
        ws.cell(len(texto) + 3, 1).value = "Parecido de los sintéticos con la muestra"
        ws.cell(len(texto) + 3, 1).font = Font(name="Arial", size=10, bold=True)
    print(f"{len(s)} filas inventadas a partir de {len(m)} empresas -> {a.salida}")


if __name__ == "__main__":
    main()
