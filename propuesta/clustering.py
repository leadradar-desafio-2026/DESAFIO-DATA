"""Agrupa las empresas de la muestra con k-means y hace un mapa de calor de grupo vs. producto.

Los grupos se hacen solo con las 8 columnas que salen del dominio (no se usan las respuestas ni las probabilidades).
Después, cada grupo recibe la probabilidad media de cada producto que dio la validación cruzada de
entrenar_modelo.py (hoja "Probabilidades por empresa"), es decir, calculada sin haber visto esas empresas.

Uso:  python mapa_de_calor.py Muestra_200_fiel.xlsx Validacion_modelo.xlsx --grupos 4
"""
import argparse

import pandas as pd
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Font
from sklearn.cluster import KMeans
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from entrenar_modelo import COLUMNAS, PRODUCTOS, numeros

NOMBRE = {"web_proteccion_cdn_waf": "protección web", "facturacion_miles_eur": "facturación",
          "microsoft_365": "Microsoft 365", "n_subdominios_certificados": "subdominios",
          "saas": "herramientas en la nube", "dns_cloudflare": "DNS en Cloudflare", "dns_nube_grande": "DNS en nube grande",
          "gestion_apple": "gestión de Apple", "sharepoint": "SharePoint"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("muestra", help="Excel con las empresas de la muestra (hoja 'Muestra')")
    ap.add_argument("validacion", help="Excel de entrenar_modelo.py (hoja 'Probabilidades por empresa')")
    ap.add_argument("--grupos", type=int, default=4)
    ap.add_argument("-o", "--salida", default="Mapa_de_calor.xlsx")
    a = ap.parse_args()
    m = pd.read_excel(a.muestra, sheet_name="Muestra")
    prob = pd.read_excel(a.validacion, sheet_name="Probabilidades por empresa").set_index("dominio").loc[m["dominio"]]

    # 1. K-means con las 8 columnas, todas en la misma escala (facturación y subdominios en logaritmo)
    Z = pd.DataFrame(make_pipeline(SimpleImputer(strategy="median"), StandardScaler()).fit_transform(numeros(m)),
                     columns=COLUMNAS)
    g = KMeans(a.grupos, n_init=20, random_state=0).fit_predict(Z)

    # 2. Cada grupo: su nombre (las 2 columnas en las que más se aleja de la media), su probabilidad media de cada
    #    producto y cómo son sus empresas
    filas = []
    for c in range(a.grupos):
        dentro, perfil = g == c, Z[g == c].mean()
        nombre = ", ".join(("más " if perfil[col] > 0 else "menos ") + NOMBRE[col]
                           for col in perfil.abs().sort_values(ascending=False).index[:2])
        fila = {"grupo": nombre, "empresas": int(dentro.sum()),
                **{n: prob[n].to_numpy()[dentro].mean() for n in PRODUCTOS.values()},
                "ya tienen algún producto": m["alguna_proteccion"][dentro].mean()}
        for col in COLUMNAS:
            if col in ("facturacion_miles_eur", "n_subdominios_certificados"):
                fila[f"{NOMBRE[col]} (mediana)"] = m[col][dentro].median()
            else:
                fila[f"{NOMBRE[col]} (media)"] = m[col][dentro].mean()
        filas.append(fila)
    mapa = pd.DataFrame(filas).sort_values(PRODUCTOS["alguna_proteccion"], ascending=False)
    mapa["grupo"] = [f"Grupo {i}: {n}" for i, n in enumerate(mapa["grupo"], start=1)]

    # 3. Excel: color de blanco (0 %) a azul (la probabilidad más alta) en las columnas de los productos
    with pd.ExcelWriter(a.salida, engine="openpyxl") as xw:
        mapa.to_excel(xw, sheet_name="Mapa de calor", index=False)
        ws = xw.sheets["Mapa de calor"]
        ws.conditional_formatting.add(f"C2:E{len(mapa) + 1}", ColorScaleRule(
            start_type="num", start_value=0, start_color="FFFFFF", end_type="max", end_color="5B9BD5"))
        for col in ws.columns:
            cabecera = str(col[0].value)
            formato = "#,##0" if "(mediana)" in cabecera else "0.0" if "herramientas" in cabecera else "0%" if (
                cabecera in (*PRODUCTOS.values(), "ya tienen algún producto") or "(media)" in cabecera) else None
            ws.column_dimensions[col[0].column_letter].width = 22
            for celda in col:
                celda.font = Font(name="Arial", size=10, bold=celda.font.bold)
                celda.alignment = Alignment(wrap_text=celda.row == 1, vertical="top")
                if formato and celda.row > 1:
                    celda.number_format = formato
        ws.column_dimensions["A"].width = 50
    print(mapa.iloc[:, :6].round(2).to_string(index=False))
    print("->", a.salida)


if __name__ == "__main__":
    main()
