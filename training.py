"""Modelo de probabilidades: una regresión logística por producto, con 8 columnas que salen del dominio (más la
facturación, que es opcional). Lo usan leadradar.py (entrenar y validar) y testing.py (aplicarlo a un dominio).

Solo se entrena una regresión logística: los sintéticos se inventan con árboles de decisión, y un modelo de árboles
aprendería la forma de inventar del generador en lugar de la realidad.
Los sintéticos cuentan como las empresas reales de las que salen, no como 5.000 filas distintas.
"""
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


COLUMNAS = ["web_proteccion_cdn_waf", "facturacion_miles_eur", "microsoft_365", "n_subdominios_certificados", "saas",
            "dns_cloudflare", "dns_nube_grande", "gestion_apple", "sharepoint"]
# Concienciación no se entrena: en la muestra de 200 solo la tienen 5 empresas
PRODUCTOS = {"seguridad_correo": "365 Total Protection / Spam and Malware Protection",
             "herramienta_dmarc": "DMARC Manager",
             "alguna_proteccion": "Cualquier producto de seguridad"}
SAAS_EN_OTRAS = ("Microsoft", "Dynamics 365", "Google Workspace", "Apple", "Jamf")
# Marcas del grupo Hornetsecurity (Proofpoint es dueña de Hornetsecurity): no cuentan como competencia
GRUPO = {"Hornetsecurity", "Hornetsecurity (antispameurope)", "Hornetsecurity (marca blanca)", "Spamina", "Vade",
         "Proofpoint", "Proofpoint Essentials", "Proofpoint EFD", "EveryCloud", "Zerospam", "Altaro", "IT-Seal"}


def lista(x):
    return [t for t in str(x).split("; ") if t and not t.startswith("(+")]


def columnas(r):
    """Columnas del modelo y respuestas, a partir de filas con el formato del Excel de datos (lo usa testing.py)."""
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
    """Una regresión logística por producto con los datos s (reales o sintéticos), que valen como n_reales empresas."""
    peso = np.full(len(s), n_reales / len(s))
    return {p: make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                             LogisticRegression(C=0.1, max_iter=3000))
            .fit(numeros(s), s[p], logisticregression__sample_weight=peso) for p in PRODUCTOS}


def validar(m, generar=None, repeticiones=10):
    """Validación cruzada en 5 partes dentro de la muestra m, repetida. Si se da generar, en cada parte se entrena con
    sintéticos inventados solo con las empresas de entrenamiento. Devuelve el acierto por producto, la calibración
    (5 grupos de probabilidad) y la probabilidad de cada empresa (media de las repeticiones, sin haberla visto)."""
    filas, pred = [], {p: [] for p in PRODUCTOS}
    for rep in range(repeticiones):
        q = {p: np.zeros(len(m)) for p in PRODUCTOS}
        q_sin = {p: np.zeros(len(m)) for p in PRODUCTOS}
        for k, (tr, te) in enumerate(StratifiedKFold(5, shuffle=True, random_state=rep).split(m, m["alguna_proteccion"])):
            datos = generar(m.iloc[tr], 5000, semilla=rep * 5 + k) if generar else m.iloc[tr]
            modelos = entrenar(datos, len(tr))
            x = numeros(m.iloc[te])
            for p in PRODUCTOS:
                q[p][te] = modelos[p].predict_proba(x)[:, 1]
                q_sin[p][te] = modelos[p].predict_proba(x.assign(facturacion_miles_eur=np.nan))[:, 1]
        for p in PRODUCTOS:
            filas.append({"producto": PRODUCTOS[p], "AUC": roc_auc_score(m[p], q[p]),
                          "AUC solo dominio": roc_auc_score(m[p], q_sin[p]), "Brier": brier_score_loss(m[p], q[p])})
            pred[p].append(q[p])
        print(f"validación: repetición {rep + 1} de {repeticiones}", flush=True)
    v = pd.DataFrame(filas).groupby("producto", sort=False)
    acierto = pd.concat([v.mean().add_suffix(" (media)"), v.min()[["AUC"]].add_suffix(" (mínimo)"),
                         v.max()[["AUC"]].add_suffix(" (máximo)")], axis=1).round(3).reset_index()
    calibracion = []
    for p, nombre in PRODUCTOS.items():
        q, y = np.concatenate(pred[p]), np.tile(m[p].to_numpy(), repeticiones)
        g = pd.qcut(q, 5, labels=False, duplicates="drop")
        calibracion += [{"producto": nombre, "grupo": k + 1, "probabilidad media del modelo": q[g == k].mean(),
                         "% que de verdad lo tiene": y[g == k].mean()} for k in sorted(set(g))]
    return acierto, pd.DataFrame(calibracion), {p: np.mean(pred[p], axis=0) for p in PRODUCTOS}
