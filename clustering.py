"""Grupos de empresas parecidas (k-means) y su probabilidad media de cada producto: el mapa de calor.
Lo usa leadradar.py, que lo pinta en la hoja "Mapa de calor" del Excel final."""
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from training import COLUMNAS, numeros

NOMBRE = {"web_proteccion_cdn_waf": "protección web", "facturacion_miles_eur": "facturación",
          "microsoft_365": "Microsoft 365", "n_subdominios_certificados": "subdominios",
          "saas": "herramientas en la nube", "dns_cloudflare": "DNS en Cloudflare", "dns_nube_grande": "DNS en nube grande",
          "gestion_apple": "gestión de Apple", "sharepoint": "SharePoint"}


def mapa_de_calor(m, prob, k=4):
    """Agrupa las empresas de la muestra m con k-means, solo con sus 8 columnas (no se usan las respuestas), y da para
    cada grupo su probabilidad media de cada producto (prob: {nombre del producto: probabilidad de cada empresa})
    y cómo son sus empresas. El nombre del grupo son las 2 columnas en las que más se aleja de la media."""
    Z = pd.DataFrame(make_pipeline(SimpleImputer(strategy="median"), StandardScaler()).fit_transform(numeros(m)),
                     columns=COLUMNAS)
    g = KMeans(k, n_init=20, random_state=0).fit_predict(Z)
    filas = []
    for c in range(k):
        dentro, perfil = g == c, Z[g == c].mean()
        nombre = ", ".join(("más " if perfil[col] > 0 else "menos ") + NOMBRE[col]
                           for col in perfil.abs().sort_values(ascending=False).index[:2])
        fila = {"grupo": nombre, "empresas": int(dentro.sum()), **{n: q[dentro].mean() for n, q in prob.items()},
                "ya tienen algún producto": m["alguna_proteccion"][dentro].mean()}
        for col in COLUMNAS:
            if col in ("facturacion_miles_eur", "n_subdominios_certificados"):
                fila[f"{NOMBRE[col]} (mediana)"] = m[col][dentro].median()
            else:
                fila[f"{NOMBRE[col]} (media)"] = m[col][dentro].mean()
        filas.append(fila)
    mapa = pd.DataFrame(filas).sort_values(list(prob)[-1], ascending=False)
    mapa["grupo"] = [f"Grupo {i}: {n}" for i, n in enumerate(mapa["grupo"], start=1)]
    return mapa
