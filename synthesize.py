"""Datos sintéticos: inventa filas que copian los patrones de las empresas reales de la muestra (método CART de
synthpop, con árboles de decisión). Lo usan leadradar.py y contract.py."""
import numpy as np
import pandas as pd
from scipy.stats import ks_2samp
from sklearn.tree import DecisionTreeRegressor

COLUMNAS = {
    "web_proteccion_cdn_waf": "1 = su web tiene protección (CDN o WAF), 0 = no.",
    "facturacion_miles_eur": "Facturación en miles de euros.",
    "microsoft_365": "1 = usa Microsoft 365, 0 = no.",
    "n_subdominios_certificados": "Número de subdominios con certificado. Vacío = crt.sh no respondió.",
    "saas": "Número de herramientas en la nube, sin contar las de Microsoft, Google y Apple.",
    "dns_cloudflare": "1 = su DNS está en Cloudflare, 0 = no.",
    "dns_nube_grande": "1 = su DNS está en un proveedor grande (AWS, Azure, Google Cloud, Akamai...), 0 = no.",
    "gestion_apple": "1 = gestiona Mac o iPhone de empresa (Apple Business Manager, Jamf), 0 = no.",
    "sharepoint": "1 = se comprueba que tiene SharePoint, 0 = no o no se sabe.",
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
    cols = [c for c in t.columns if c != "alguna_proteccion"]  # en el orden de la tabla
    s = pd.DataFrame({cols[0]: rng.choice(t[cols[0]].to_numpy(), n)})
    for j, c in enumerate(cols[1:], start=1):
        antes_real, antes_nueva = t[cols[:j]].fillna(-1), s[cols[:j]].fillna(-1)  # -1 = vacío
        arbol = DecisionTreeRegressor(min_samples_leaf=min_hoja, random_state=semilla).fit(antes_real, t[c].fillna(-1))
        hoja_real, hoja_nueva = arbol.apply(antes_real), arbol.apply(antes_nueva)
        valores = t[c].to_numpy()
        grupos = {h: valores[hoja_real == h] for h in np.unique(hoja_real)}
        s[c] = [rng.choice(grupos[h]) for h in hoja_nueva]
    # La facturación y los empleados se mueven un poco (unos ±5 %) para no repetir la cifra exacta de una empresa real
    for c in ("facturacion_miles_eur", "empleados"):
        if c in s:
            s[c] = (s[c] * np.exp(rng.normal(0, 0.05, n))).round()
    if set(PRODUCTOS) <= set(s.columns):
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
