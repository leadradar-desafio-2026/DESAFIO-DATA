"""Entrena el modelo final con datos sintéticos y lo valida usando solo las 200 empresas reales de la muestra.

8 columnas que salen del dominio (más la facturación, que es opcional). Una regresión logística por producto.

Validación cruzada dentro de la muestra, repetida 10 veces: se aparta 1/5 de las empresas reales, se generan
sintéticos solo con las otras 4/5, se entrena con esos sintéticos y se mide con las apartadas. Así ninguna
empresa con la que se mide ha servido para inventar los datos con los que se entrenó.
El modelo final se entrena con los sintéticos de la muestra entera.
Los sintéticos cuentan como las empresas reales de las que salen (200), no como 5.000 filas distintas.

Uso:  python entrenar_modelo.py Muestra_200_fiel.xlsx Datos_sinteticos_fiel.xlsx
Guarda el modelo en modelo_hornetsecurity.joblib y la validación en Validacion_modelo.xlsx.
"""
import argparse

import joblib
import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from datos_sinteticos import sintetizar

COLUMNAS = ["web_proteccion_cdn_waf", "facturacion_miles_eur", "microsoft_365", "n_subdominios_certificados", "saas",
            "dns_cloudflare", "dns_nube_grande", "gestion_apple", "sharepoint"]
# Concienciación no se entrena: en la muestra de 200 solo la tienen 5 empresas
PRODUCTOS = {"seguridad_correo": "365 Total Protection / Spam and Malware Protection",
             "herramienta_dmarc": "DMARC Manager",
             "alguna_proteccion": "Cualquier producto de seguridad"}
SAAS_EN_OTRAS = ("Microsoft", "Dynamics 365", "Google Workspace", "Apple", "Jamf")


def lista(x):
    return [t for t in str(x).split("; ") if t and not t.startswith("(+")]


def columnas(r):
    """Columnas del modelo y respuestas, a partir de filas con el formato del Excel de datos (lo usa predecir.py)."""
    competencia = r["competencia"].map(lambda x: set(lista(x)))
    t = pd.DataFrame({
        "web_proteccion_cdn_waf": r["web_proteccion_cdn_waf"] != "",
        "facturacion_miles_eur": pd.to_numeric(r["facturacion_miles_eur"], errors="coerce"),
        "microsoft_365": r["microsoft_365"] == "sí",
        "n_subdominios_certificados": pd.to_numeric(r["n_subdominios_certificados"], errors="coerce"),
        "saas": r["saas"].map(lambda x: len([s for s in lista(x) if not s.startswith(SAAS_EN_OTRAS)])),
        "dns_cloudflare": r["dns_proveedor"].str.contains("Cloudflare"),
        "dns_nube_grande": r["dns_proveedor"].str.contains("AWS|Azure|Google Cloud|UltraDNS|Akamai|NS1|CSC|MarkMonitor"),
        "gestion_apple": r["gestion_apple"] == "sí",
        "sharepoint": r["sharepoint"] == "sí",
        "seguridad_correo": r["correo_filtro"] != "ninguno visible",
        "herramienta_dmarc": r["dmarc_herramienta"].map(
            lambda x: any(s not in {"Cloudflare DMARC", "Postmark", "MxToolbox"} for s in lista(x))),
        "concienciacion": competencia.map(lambda s: bool(s & {"KnowBe4", "Cofense", "SoSafe", "Hoxhunt"})),
        "cliente_grupo": r["cliente_grupo_hornetsecurity"] != "",
    }).astype(float)
    t["alguna_proteccion"] = t[["seguridad_correo", "herramienta_dmarc", "concienciacion", "cliente_grupo"]].max(axis=1)
    return t.reset_index(drop=True)


def numeros(d):
    """Las columnas en la escala del modelo: facturación y subdominios, en logaritmo."""
    d = d[COLUMNAS].astype(float).copy()
    d["facturacion_miles_eur"] = np.log10(d["facturacion_miles_eur"].clip(lower=1))
    d["n_subdominios_certificados"] = np.log10(1 + d["n_subdominios_certificados"])
    return d


def entrenar(s, n_reales):
    """Una regresión por producto con los sintéticos s, que valen como n_reales empresas."""
    peso = np.full(len(s), n_reales / len(s))
    return {p: make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                             LogisticRegression(C=0.1, max_iter=3000))
            .fit(numeros(s), s[p], logisticregression__sample_weight=peso) for p in PRODUCTOS}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("muestra", help="Excel con las empresas reales de la muestra (hoja 'Muestra')")
    ap.add_argument("sinteticos", help="Excel de datos sintéticos generados con toda la muestra")
    ap.add_argument("-o", "--modelo", default="modelo_hornetsecurity.joblib")
    ap.add_argument("--validacion", default="Validacion_modelo.xlsx")
    ap.add_argument("--repeticiones", type=int, default=10)
    a = ap.parse_args()
    muestra = pd.read_excel(a.muestra, sheet_name="Muestra")
    m = muestra.drop(columns=["dominio", "empresa"])
    s = pd.read_excel(a.sinteticos, sheet_name="Datos sintéticos")

    # 1. Validación cruzada dentro de la muestra
    filas, pred = [], {p: [] for p in PRODUCTOS}
    for rep in range(a.repeticiones):
        q = {p: np.zeros(len(m)) for p in PRODUCTOS}
        q_sin = {p: np.zeros(len(m)) for p in PRODUCTOS}
        for k, (tr, te) in enumerate(StratifiedKFold(5, shuffle=True, random_state=rep).split(m, m["alguna_proteccion"])):
            modelos = entrenar(sintetizar(m.iloc[tr], 5000, semilla=rep * 5 + k), len(tr))
            x = numeros(m.iloc[te])
            for p in PRODUCTOS:
                q[p][te] = modelos[p].predict_proba(x)[:, 1]
                q_sin[p][te] = modelos[p].predict_proba(x.assign(facturacion_miles_eur=np.nan))[:, 1]
        for p in PRODUCTOS:
            filas.append({"producto": PRODUCTOS[p], "AUC": roc_auc_score(m[p], q[p]),
                          "AUC solo dominio": roc_auc_score(m[p], q_sin[p]), "Brier": brier_score_loss(m[p], q[p])})
            pred[p].append(q[p])
        print(f"repetición {rep + 1} de {a.repeticiones}", flush=True)
    v = pd.DataFrame(filas).groupby("producto", sort=False)
    resumen = pd.concat([v.mean().add_suffix(" (media)"), v.min()[["AUC"]].add_suffix(" (mínimo)"),
                         v.max()[["AUC"]].add_suffix(" (máximo)")], axis=1).round(3).reset_index()
    grupos = []
    for p, nombre in PRODUCTOS.items():
        q, y = np.concatenate(pred[p]), np.tile(m[p].to_numpy(), a.repeticiones)
        g = pd.qcut(q, 5, labels=False, duplicates="drop")
        grupos += [{"producto": nombre, "grupo": k + 1, "probabilidad media del modelo": q[g == k].mean(),
                    "% que de verdad lo tiene": y[g == k].mean()} for k in sorted(set(g))]
    grupos = pd.DataFrame(grupos)
    # Probabilidad de cada empresa en la validación (media de las repeticiones; el modelo nunca la había visto).
    # La usa mapa_de_calor.py
    por_empresa = muestra[["dominio", "empresa"]].assign(**{n: np.mean(pred[p], axis=0) for p, n in PRODUCTOS.items()})

    # 2. Modelo final, con los sintéticos de toda la muestra
    joblib.dump({"modelos": entrenar(s, len(m)), "productos": PRODUCTOS}, a.modelo)

    with pd.ExcelWriter(a.validacion, engine="openpyxl") as xw:
        resumen.to_excel(xw, sheet_name="Resumen", index=False)
        grupos.to_excel(xw, sheet_name="Por grupos", index=False)
        por_empresa.to_excel(xw, sheet_name="Probabilidades por empresa", index=False)
        xw.sheets["Resumen"].cell(len(resumen) + 3, 1).value = (
            f"Validación cruzada en 5 partes dentro de las {len(m)} empresas de la muestra, repetida {a.repeticiones} "
            "veces. En cada parte, los sintéticos se generan solo con las empresas de entrenamiento y se mide con las "
            "apartadas. AUC: 0,5 = azar, 1 = acierta siempre. Brier: error de las probabilidades (0 = perfecto). "
            "'Solo dominio' = sin dar la facturación. Mínimo y máximo: la peor y la mejor repetición.")
        for hoja in xw.sheets.values():
            for col in hoja.columns:
                hoja.column_dimensions[col[0].column_letter].width = 22
                formato = "0%" if col[0].value in ("probabilidad media del modelo", "% que de verdad lo tiene",
                                                   *PRODUCTOS.values()) else None
                for celda in col:
                    celda.font = Font(name="Arial", size=10, bold=celda.font.bold)
                    if celda.row == 1:
                        celda.alignment = Alignment(wrap_text=True, vertical="top")
                    if formato and celda.row > 1 and isinstance(celda.value, (int, float)):
                        celda.number_format = formato
    print(resumen.to_string(index=False))
    print(f"Modelo -> {a.modelo}   Validación -> {a.validacion}")


if __name__ == "__main__":
    main()
