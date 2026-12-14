"""Probabilidad de que cada empresa necesite cada producto de Hornetsecurity.

Una regresión logística por producto, con las 5 columnas importantes y tus empresas reales.
La probabilidad de cada empresa la da un modelo que no la ha visto (validación cruzada en 5 partes),
así que también sirve para comprobar el acierto.

Uso:  python probabilidades_hornetsecurity.py gathering.xlsx -o Probabilidades_Hornetsecurity.xlsx
"""
import argparse

import numpy as np
import pandas as pd
from openpyxl.styles import Font
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

PRODUCTOS = {"seguridad_correo": "365 Total Protection / Spam and Malware Protection",
             "herramienta_dmarc": "DMARC Manager",
             "concienciacion": "Security Awareness Service",
             "alguna_proteccion": "Cualquiera de los tres"}
GRUPO = {"Hornetsecurity", "Hornetsecurity (antispameurope)", "Hornetsecurity (marca blanca)", "Spamina", "Vade",
         "Proofpoint", "Proofpoint Essentials", "Proofpoint EFD", "EveryCloud", "Zerospam", "Altaro", "IT-Seal"}
CONCIENCIACION = {"KnowBe4", "Cofense", "SoSafe", "Hoxhunt", "IT-Seal"}
DMARC_GRATIS = {"Cloudflare DMARC", "Postmark", "MxToolbox"}
SAAS_EN_OTRAS = ("Microsoft", "Dynamics 365", "Google Workspace", "Apple", "Jamf")


def lista(x):
    return [t for t in str(x).split("; ") if t and not t.startswith("(+")]


def situacion(marcas):
    """Qué tiene ya la empresa de ese producto, según las marcas visibles."""
    if marcas & GRUPO:
        return "ya es cliente del grupo"
    return f"con la competencia ({', '.join(sorted(marcas))})" if marcas else "sin nada visible"


def empresas(r):
    """Las 5 columnas (en la escala del modelo), las respuestas y la situación de cada empresa."""
    filtro = r["correo_filtro"].map(lambda x: set(lista(x)) - {"ninguno visible"})
    dmarc = r["dmarc_herramienta"].map(lambda x: set(lista(x)) - DMARC_GRATIS)
    conc = (r["competencia"] + "; " + r["cliente_grupo_hornetsecurity"]).map(lambda x: set(lista(x)) & CONCIENCIACION)
    x = pd.DataFrame({
        "web_proteccion_cdn_waf": r["web_proteccion_cdn_waf"] != "",
        "facturacion_miles_eur": np.log10(pd.to_numeric(r["facturacion_miles_eur"], errors="coerce").clip(lower=1)),
        "microsoft_365": r["microsoft_365"] == "sí",
        "n_subdominios_certificados": np.log10(1 + pd.to_numeric(r["n_subdominios_certificados"], errors="coerce")),
        "saas": r["saas"].map(lambda v: len([s for s in lista(v) if not s.startswith(SAAS_EN_OTRAS)])),
    }).astype(float)
    y = pd.DataFrame({"seguridad_correo": filtro.map(bool), "herramienta_dmarc": dmarc.map(bool),
                      "concienciacion": conc.map(bool)}).astype(int)
    y["alguna_proteccion"] = (y.max(axis=1).astype(bool) | (r["cliente_grupo_hornetsecurity"] != "")).astype(int)
    situ = {"seguridad_correo": filtro.map(situacion), "herramienta_dmarc": dmarc.map(situacion),
            "concienciacion": conc.map(situacion)}
    return x, y, situ


def indicios(r):
    """Productos sin respuesta visible: indicio según reglas, no probabilidad."""
    m365 = r["microsoft_365"] == "sí"
    colabora = (r["sharepoint"] == "sí") | (r["teams"] == "sí")
    remoto = r["acceso_remoto"] != ""  # VPN, Citrix o escritorios remotos: servidores propios
    windows_server = (r["exchange_propio"] != "") | r["web_tecnologias"].str.contains("IIS|ASP.NET") | \
        (r["ms_inicio_sesion"] == "Federated")  # Exchange, web o inicio de sesión en Windows Server propio
    nivel = lambda fuerte, debil: np.where(fuerte, "fuerte", np.where(debil, "débil", "ninguno"))  # noqa: E731
    return {"indicio 365 Total Backup / Permission Manager": nivel(m365 & colabora, m365),
            "indicio VM Backup": nivel(remoto & windows_server, remoto | windows_server)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("datos", help="Excel de datos de tus empresas (hoja 'Datos')")
    ap.add_argument("-o", "--salida", default="Probabilidades_Hornetsecurity.xlsx")
    a = ap.parse_args()

    r = pd.read_excel(a.datos, sheet_name="Datos", dtype=str).fillna("")
    r = r[r["estado_dns"] == "ok"].reset_index(drop=True)
    x, y, situ = empresas(r)
    modelo = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                           LogisticRegression(C=0.1, max_iter=3000))

    salida = r[["dominio", "empresa", "sector"]].copy()
    comprobacion = []
    for p, nombre in PRODUCTOS.items():
        partes = StratifiedKFold(5, shuffle=True, random_state=0)
        prob = cross_val_predict(modelo, x, y[p], cv=partes, method="predict_proba")[:, 1]
        salida[f"prob. {nombre}"] = prob
        if p in situ:
            salida[f"situación {nombre}"] = situ[p]
        grupos = pd.qcut(prob, 5, labels=False, duplicates="drop")
        for g in sorted(set(grupos)):
            comprobacion.append({"producto": nombre, "AUC": round(roc_auc_score(y[p], prob), 2),
                                 "Brier": round(brier_score_loss(y[p], prob), 3), "grupo de empresas": g + 1,
                                 "empresas": int((grupos == g).sum()),
                                 "probabilidad media del modelo": prob[grupos == g].mean(),
                                 "% que de verdad lo tiene": y[p][grupos == g].mean()})
    for k, v in indicios(r).items():
        salida[k] = v
    salida = salida.sort_values(f"prob. {PRODUCTOS['alguna_proteccion']}", ascending=False)
    comprobacion = pd.DataFrame(comprobacion)

    with pd.ExcelWriter(a.salida, engine="openpyxl") as xw:
        salida.to_excel(xw, sheet_name="Probabilidades", index=False)
        comprobacion.to_excel(xw, sheet_name="Comprobación", index=False)
        xw.sheets["Comprobación"].cell(len(comprobacion) + 3, 1).value = (
            "AUC: 0,5 = azar, 1 = acierta siempre. Brier: error de las probabilidades (0 = perfecto). En cada producto, "
            "las empresas se reparten en 5 grupos de probabilidad: si el modelo es creíble, la probabilidad media y "
            "el % que de verdad lo tiene se parecen.")
        for hoja in xw.sheets.values():
            for col in hoja.columns:
                hoja.column_dimensions[col[0].column_letter].width = 24
                porcentaje = hoja.title == "Probabilidades" or col[0].value in (
                    "probabilidad media del modelo", "% que de verdad lo tiene")
                for celda in col:
                    celda.font = Font(name="Arial", size=10, bold=celda.font.bold)
                    if porcentaje and isinstance(celda.value, float):
                        celda.number_format = "0%"
    print(f"{len(salida)} empresas -> {a.salida}")
    print(comprobacion.groupby("producto", sort=False)[["AUC", "Brier"]].first().to_string())


if __name__ == "__main__":
    main()
