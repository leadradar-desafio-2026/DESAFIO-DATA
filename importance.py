"""Feature importance definitiva para el Excel de datos de Hornetsecurity (hoja "Datos").

Pasos:
  1. Quita las columnas que, por cómo se calculan, repiten un dato que ya está en otra
     (explicado en la hoja "Columnas parecidas" del Excel de salida).
  2. Convierte en números las columnas que pueden servir para el modelo.
  3. Cinco métodos eligen columnas usando solo el 80 % de las empresas. Se repite 10 veces (5 partes x 2).
  4. Mide el acierto (AUC) con el 20 % de empresas que no se usaron para elegir.

Una columna la "elige un método" si la elige en al menos 6 de las 10 repeticiones para algún producto.
La lista para el modelo son las columnas que eligen al menos 4 de los 5 métodos.

Uso:  python importancia_columnas_hornetsecurity.py gathering.xlsx -o Importancia_columnas_Hornetsecurity.xlsx
Necesita: pip install pandas openpyxl scikit-learn shap
"""
import argparse
import warnings

import numpy as np
import pandas as pd
import shap
from openpyxl.styles import Alignment, Font, PatternFill
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_selection import mutual_info_classif
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import mutual_info_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")

UMBRAL_AUC = 0.005     # caída mínima de acierto para que una columna cuente (permutación y drop-column)
FRECUENCIA = 0.6       # elegida en al menos 6 de las 10 repeticiones
METODOS = {"permutacion": "Permutación", "drop_column": "Drop-column", "l1": "L1 (Lasso)",
           "shap": "SHAP (árboles)", "info_mutua": "Información mutua"}
# Productos con suficientes empresas que ya lo tienen. Concienciación (pocas empresas) solo se usa para medir.
FIABLES = ["seguridad_correo", "herramienta_dmarc", "cliente_grupo", "alguna_proteccion"]
NOMBRE_PRODUCTO = {"seguridad_correo": "Filtro de correo (365 Total Protection / Spam and Malware Protection)",
                   "herramienta_dmarc": "Herramienta DMARC (DMARC Manager)",
                   "concienciacion": "Concienciación (Security Awareness Service), orientativo: pocas empresas",
                   "cliente_grupo": "Ya es cliente del grupo Hornetsecurity",
                   "alguna_proteccion": "Alguna de las anteriores (total)"}

# Partes de "saas" que ya tienen su propia columna
SAAS_EN_OTRAS = ("Microsoft", "Dynamics 365", "Google Workspace", "Apple", "Jamf")

# ---------------------------------------------------------------------------------------------------------
# 1. Columnas que se quitan por ser parecidas POR DEFINICIÓN a otra que se queda
#    (se quita, se queda, por qué se parecen, por qué se queda la otra)
# ---------------------------------------------------------------------------------------------------------
PARECIDAS = [
    ("onedrive", "sharepoint",
     "Las dos se comprueban con el mismo nombre de tenant de Microsoft (tenant.sharepoint.com y "
     "tenant-my.sharepoint.com). Microsoft crea las dos a la vez, así que casi siempre dan lo mismo.",
     "SharePoint es lo que protegen 365 Total Backup y 365 Permission Manager, y tiene dato en alguna empresa más."),
    ("entra_registro_dispositivos", "intune",
     "Son dos registros DNS (enterpriseregistration y enterpriseenrollment) que Microsoft pide crear juntos "
     "para dar de alta los ordenadores de la empresa.",
     "Intune dice además que la empresa gestiona sus equipos Windows con Microsoft, lo más cercano a los productos de backup."),
    ("emisores_certificados", "n_subdominios_certificados",
     "Las dos salen de la misma consulta a crt.sh (los certificados de la empresa): cuantos más subdominios "
     "con certificado, más emisores distintos.",
     "El número de subdominios da más detalle (de 0 a cientos) que el número de emisores (de 1 a 4)."),
    ("dora", "sector",
     "DORA se decide solo por el código de actividad: le aplica al sector financiero (salvo sociedades de cartera).",
     "El sector incluye esa información y también la de todos los demás sectores."),
    ("nis2_sector", "nis2",
     "Sale de la misma regla que nis2: es el sector de la Directiva NIS2 que hace que la empresa sea esencial "
     "o importante.",
     "nis2 resume lo que importa (esencial, importante o no) en pocas categorías con muchas empresas cada una."),
    ("ms_proveedor_identidad", "ms_inicio_sesion",
     "Sale de la misma respuesta de Microsoft que ms_inicio_sesion y solo tiene valor cuando esta es "
     "Federated: es el nombre del sistema que hace el inicio de sesión.",
     "ms_inicio_sesion tiene dato para todas las empresas con Microsoft 365, no solo para unas pocas."),
    ("acceso_remoto_tecnologia", "acceso_remoto",
     "Sale de los mismos subdominios que acceso_remoto: es el fabricante, cuando se reconoce.",
     "acceso_remoto tiene dato en muchas más empresas; el fabricante solo se reconoce en unas pocas."),
    ("cnae", "sector",
     "El sector es el CNAE agrupado en grandes actividades.",
     "Con cientos de códigos distintos y menos de 900 empresas, el modelo no puede aprender de cada código."),
    ("actividad", "sector",
     "Es la descripción en texto del mismo código CNAE.",
     "Un texto libre no se puede usar directamente en el modelo; el sector dice lo mismo agrupado."),
    ("provincia", "comunidad_autonoma",
     "La comunidad autónoma es la provincia agrupada.",
     "Hay muchas provincias con muy pocas empresas; agrupadas en comunidades sí se puede aprender algo."),
    ("pais_matriz", "pertenece_a_grupo",
     "pertenece_a_grupo ya dice si la empresa es filial de un grupo español o extranjero, con el país de la matriz.",
     "pertenece_a_grupo dice además si es independiente o cabecera de grupo."),
    ("matriz_global", "pertenece_a_grupo",
     "Es el nombre de la matriz, que ya aparece dentro de pertenece_a_grupo.",
     "Un nombre propio no sirve para predecir; lo útil es saber si tiene matriz y de qué país."),
    ("ms_nombre_tenant", "microsoft_365",
     "Solo tiene valor si la empresa tiene Microsoft 365: es el nombre con el que aparece en Microsoft.",
     "Un nombre propio no sirve para predecir; lo útil es saber si usa Microsoft 365."),
    ("saas (solo la parte de Microsoft, Google y Apple)", "microsoft_365, google_workspace y gestion_apple",
     "La lista de saas incluía Microsoft 365, Dynamics 365, Google Workspace, Apple Business Manager y Jamf, "
     "que salen de los mismos registros que esas tres columnas. Así, una empresa con Microsoft contaba dos veces.",
     "Esas tres columnas dicen exactamente qué usa la empresa. saas se queda, pero contando solo las demás "
     "herramientas en la nube (Atlassian, Salesforce, DocuSign...). Las empresas con Google Workspace en saas "
     "pasan a tener google_workspace = sí."),
]
QUITADAS = {p[0] for p in PARECIDAS}

# Parecidas en los datos, pero NO por definición: se dejan las dos y deciden los métodos
SE_DEJAN = [
    ("intune", "microsoft_365", "Intune solo existe en empresas con Microsoft 365.",
     "Aporta un dato nuevo: no todas las empresas con Microsoft 365 gestionan sus equipos con Intune."),
    ("teams", "microsoft_365", "Teams solo existe en empresas con Microsoft 365.",
     "Aporta un dato nuevo: no todas las empresas con Microsoft 365 tienen Teams publicado."),
    ("sharepoint", "microsoft_365", "SharePoint solo existe en empresas con Microsoft 365.",
     "Aporta un dato nuevo: si la empresa publica el nombre de su tenant, se puede comprobar su SharePoint."),
    ("nis2", "sector", "nis2 se calcula con el código CNAE exacto y el tamaño.",
     "El modelo usa el sector agrupado, no el CNAE exacto, así que nis2 aporta información que no tiene."),
    ("datos_del_grupo_entero", "pertenece_a_grupo", "Las dos hablan de grupos de empresas.",
     "Miden cosas distintas: una dice si las cifras son del grupo entero; la otra, si la empresa tiene matriz."),
    ("dns_proveedor", "web_proteccion_cdn_waf", "Cloudflare da DNS y también protección de la web.",
     "Son servicios distintos: hay empresas con uno y sin el otro."),
    ("empleados", "facturacion_miles_eur", "Las dos miden el tamaño de la empresa.",
     "Se parecen poco en tus datos, porque la mayoría de las empresas tiene un número de empleados parecido."),
]

# ---------------------------------------------------------------------------------------------------------
# 2. Columnas que no entran en el estudio por otros motivos
# ---------------------------------------------------------------------------------------------------------
IDENTIFICADOR = "Identifica a la empresa; no dice nada de lo que necesita."
NO_SE_USAN = {
    "dominio": IDENTIFICADOR, "empresa": IDENTIFICADOR, "nif": IDENTIFICADOR,
    "otras_empresas_mismo_dominio": IDENTIFICADOR,
    "web": "Es una dirección de internet.", "certificaciones_url": "Es una dirección de internet.",
    "empleo_url": "Es una dirección de internet.",
    "ano_datos": "Año de las cuentas de SABI: es un dato de control.",
    "estado_dns": "Dato de control: solo se estudian las empresas con estado_dns = ok.",
    "errores": "Dato de control.",
    "correo_filtro": "Es una respuesta (lo que se quiere predecir): no puede usarse como entrada.",
    "dmarc_herramienta": "Es una respuesta (lo que se quiere predecir): no puede usarse como entrada.",
    "competencia": "Es una respuesta (lo que se quiere predecir): no puede usarse como entrada.",
    "cliente_grupo_hornetsecurity": "Es una respuesta (lo que se quiere predecir): no puede usarse como entrada.",
    "correo_plataforma": "Delata la respuesta: dice 'tras gateway' cuando la empresa tiene filtro de correo. "
                         "Lo demás ya está en microsoft_365 y google_workspace.",
    "mx": "Nombres de servidores de correo: delatan el filtro de correo (la respuesta).",
    "spf_servicios": "Nombres de servicios que envían correo: pueden delatar el filtro de correo (la respuesta).",
}
CONDICIONADAS = {c: "Se usa, salvo en los modelos de DMARC, cliente del grupo y total: tener herramienta DMARC "
                    "o ser cliente del grupo hace que esta columna cambie, así que sería hacer trampa."
                 for c in ("dmarc", "spf")}


def excluir(producto):
    return ["dmarc", "spf"] if producto in ("herramienta_dmarc", "cliente_grupo", "alguna_proteccion") else []


# ---------------------------------------------------------------------------------------------------------
# 3. Preparar los datos
# ---------------------------------------------------------------------------------------------------------
def lista(x):
    return [t for t in str(x).split("; ") if t and not t.startswith("(+")]


def preparar(r):
    """Quita de saas lo que ya tiene columna propia. Google Workspace visto en saas pasa a google_workspace."""
    r = r.copy()
    google_en_saas = r["saas"].map(lambda x: "Google Workspace" in lista(x))
    r.loc[google_en_saas, "google_workspace"] = "sí"
    r["saas"] = r["saas"].map(lambda x: "; ".join(t for t in lista(x) if not t.startswith(SAAS_EN_OTRAS)))
    return r


def variables(r, quitar_parecidas=True):
    """{columna del Excel: tabla de números que salen de ella}."""
    num = lambda c: pd.to_numeric(r[c], errors="coerce")  # noqa: E731
    si = lambda c: r[c] == "sí"  # noqa: E731
    hay = lambda c: r[c] != ""  # noqa: E731
    cuenta = lambda c: r[c].map(lambda x: len(lista(x)))  # noqa: E731
    v = {}

    def add(col, **vs):
        v[col] = pd.DataFrame({k: f() for k, f in vs.items()}).astype(float)

    add("facturacion_miles_eur", log_facturacion=lambda: np.log10(num("facturacion_miles_eur").clip(lower=1)))
    add("empleados", log_empleados=lambda: np.log10(num("empleados").clip(lower=1)))
    add("datos_del_grupo_entero", datos_de_grupo=lambda: si("datos_del_grupo_entero"))
    add("pertenece_a_grupo",
        filial_extranjera=lambda: r["pertenece_a_grupo"].str.startswith("sí, filial de grupo extranjero"),
        filial_espanola=lambda: r["pertenece_a_grupo"].str.startswith("sí, filial de grupo español"),
        independiente=lambda: r["pertenece_a_grupo"].str.startswith("no"))
    add("forma_juridica", SA=lambda: r["forma_juridica"] == "Sociedad anonima")
    add("nis2", nis2_esencial=lambda: r["nis2"] == "esencial", nis2_importante=lambda: r["nis2"] == "importante")
    add("dora", dora=lambda: si("dora"))
    for col, minimo in (("sector", 15), ("comunidad_autonoma", 30)):
        x = r[col].replace("", "Desconocido")
        vc = x.value_counts()
        v[col] = pd.get_dummies(x.where(x.isin(vc[vc >= minimo].index), "Otros"), prefix=col, dtype=float)
    for c in ("microsoft_365", "intune", "entra_registro_dispositivos", "teams", "skype_propio", "google_workspace",
              "gestion_apple", "sharepoint", "onedrive", "empleo_menciona_backup"):
        add(c, **{c: lambda c=c: si(c)})
    add("exchange_propio", exchange_propio=lambda: hay("exchange_propio"))
    add("ms_inicio_sesion", federada=lambda: r["ms_inicio_sesion"] == "Federated")
    add("ms_proveedor_identidad", adfs=lambda: r["ms_proveedor_identidad"] == "ADFS")
    add("dmarc", **{f"dmarc_{p}": lambda p=p: r["dmarc"] == p for p in ("reject", "quarantine", "none")})
    add("spf", spf_estricto=lambda: r["spf"] == "-all")
    add("web_responde", web_responde=lambda: si("web_responde"))
    add("web_proteccion_cdn_waf", cdn_waf=lambda: hay("web_proteccion_cdn_waf"))
    add("web_cabeceras_seguridad", n_cabeceras=lambda: cuenta("web_cabeceras_seguridad"))
    add("web_tecnologias", web_iis=lambda: r["web_tecnologias"].str.contains("IIS|ASP.NET"))
    add("dns_proveedor", dns_cloudflare=lambda: r["dns_proveedor"].str.contains("Cloudflare"),
        dns_nube_grande=lambda: r["dns_proveedor"].str.contains("AWS|Azure|Google Cloud|UltraDNS|Akamai|NS1|CSC|MarkMonitor"))
    add("n_subdominios_certificados", log_subdominios=lambda: np.log10(1 + num("n_subdominios_certificados")))
    add("emisores_certificados", n_emisores=lambda: cuenta("emisores_certificados"))
    for c in ("acceso_remoto", "inicio_sesion_propio", "servidores_publicados"):
        add(c, **{c: lambda c=c: hay(c)})
    add("saas", n_saas=lambda: cuenta("saas"))
    add("certificaciones", cert_seguridad=lambda: r["certificaciones"].str.contains("ISO 27001|ENS|TISAX"),
        cert_continuidad=lambda: r["certificaciones"].str.contains("22301"))
    add("empleo_tecnologias",
        empleo_virtualizacion=lambda: r["empleo_tecnologias"].str.contains("VMware|Hyper-V|Nutanix|Proxmox|Citrix"),
        empleo_herramienta_backup=lambda: r["empleo_tecnologias"].str.contains("Veeam|Acronis|Commvault|Veritas|Rubrik|Cohesity"),
        empleo_microsoft=lambda: r["empleo_tecnologias"].str.contains("Microsoft 365|SharePoint|Exchange|Intune|Active Directory|Azure"))
    add("empleo_puestos_it", n_puestos_it=lambda: cuenta("empleo_puestos_it"))
    add("empleo_ofertas", log_ofertas=lambda: np.log10(1 + num("empleo_ofertas").fillna(0)))
    if quitar_parecidas:
        v = {k: d for k, d in v.items() if k not in QUITADAS}
    return {k: d.reset_index(drop=True) for k, d in v.items() if d.nunique().max() > 1}


def respuestas(r):
    """1 si la empresa ya tiene algo parecido al producto (visible en internet), 0 si no."""
    gratis = {"Cloudflare DMARC", "Postmark", "MxToolbox"}
    concienciacion = {"KnowBe4", "Cofense", "SoSafe", "Hoxhunt"}
    y = {"seguridad_correo": r["correo_filtro"] != "ninguno visible",
         "herramienta_dmarc": r["dmarc_herramienta"].map(lambda x: any(t not in gratis for t in lista(x))),
         "concienciacion": r["competencia"].map(lambda x: bool(set(lista(x)) & concienciacion)),
         "cliente_grupo": r["cliente_grupo_hornetsecurity"] != ""}
    y["alguna_proteccion"] = pd.concat(y.values(), axis=1).any(axis=1)
    return {k: s.astype(int).reset_index(drop=True) for k, s in y.items()}


# ---------------------------------------------------------------------------------------------------------
# 4. Cuánto se parecen, medido en tus datos
# ---------------------------------------------------------------------------------------------------------
def cuanto_coinciden(r):
    n = len(r)
    pct = lambda a, b: f"Mismo valor en el {100 * (r[a] == r[b]).mean():.1f} % de las empresas."  # noqa: E731
    nsi = lambda c: int((r[c] == "sí").sum())  # noqa: E731
    con = lambda c: r[c] != ""  # noqa: E731
    n_sub = pd.to_numeric(r["n_subdominios_certificados"], errors="coerce")
    n_emi = r["emisores_certificados"].map(lambda x: len(lista(x)))
    fin = r["sector"] == "Finanzas y seguros"
    saas_ms = r["saas"].str.contains("Microsoft|Dynamics 365")
    saas_ap = r["saas"].str.contains("Apple|Jamf")
    saas_go = r["saas"].str.contains("Google Workspace")
    m365 = r["microsoft_365"] == "sí"
    x = r["sector"].replace("", "Desconocido")
    vc = x.value_counts()
    sector_modelo = x.where(x.isin(vc[vc >= 15].index), "Otros")
    nis2_por_sector = (r.groupby(sector_modelo)["nis2"].transform(lambda s: s.mode()[0]) == r["nis2"]).mean()
    nis2_por_cnae = (r.groupby("cnae")["nis2"].transform(lambda s: s.mode()[0]) == r["nis2"]).mean()
    cf, cdn = r["dns_proveedor"].str.contains("Cloudflare"), con("web_proteccion_cdn_waf")
    grupo = r["pertenece_a_grupo"].str.startswith("sí")
    dg = r["datos_del_grupo_entero"] == "sí"
    emp, fac = (pd.to_numeric(r[c], errors="coerce") for c in ("empleados", "facturacion_miles_eur"))
    fed = r["ms_inicio_sesion"] == "Federated"
    return {
        "onedrive": pct("onedrive", "sharepoint"),
        "entra_registro_dispositivos": pct("entra_registro_dispositivos", "intune"),
        "emisores_certificados": f"Correlación de {n_emi.corr(n_sub, method='spearman'):.2f} "
                                 "(1 = siempre suben y bajan a la vez).",
        "dora": f"{nsi('dora')} empresas con dora = sí; {int(((r['dora'] == 'sí') & fin).sum())} de ellas del sector "
                f"Finanzas y seguros, que tiene {int(fin.sum())} empresas. "
                f"Coinciden en el {100 * ((r['dora'] == 'sí') == fin).mean():.1f} % de las empresas.",
        "nis2_sector": f"Tiene valor en {int(con('nis2_sector').sum())} empresas; "
                       f"{int((con('nis2_sector') & r['nis2'].isin(['esencial', 'importante'])).sum())} de ellas con "
                       "nis2 esencial o importante (el resto, empresas demasiado pequeñas).",
        "ms_proveedor_identidad": f"Tiene valor en {int(con('ms_proveedor_identidad').sum())} empresas; "
                                  f"{int((con('ms_proveedor_identidad') & fed).sum())} de ellas con ms_inicio_sesion = "
                                  f"Federated. Dice ADFS en {int((r['ms_proveedor_identidad'] == 'ADFS').sum())}.",
        "acceso_remoto_tecnologia": f"Tiene valor en {int(con('acceso_remoto_tecnologia').sum())} empresas; "
                                    f"{int((con('acceso_remoto_tecnologia') & con('acceso_remoto')).sum())} de ellas con "
                                    f"acceso_remoto, que tiene valor en {int(con('acceso_remoto').sum())}.",
        "cnae": f"{r['cnae'].nunique()} códigos distintos para {n} empresas; el sector los agrupa en "
                f"{r['sector'].nunique()}.",
        "actividad": f"{r['actividad'].nunique()} textos distintos para {n} empresas.",
        "provincia": f"{r['provincia'].nunique()} provincias agrupadas en {r['comunidad_autonoma'].nunique()} comunidades.",
        "pais_matriz": "El país aparece dentro del texto de pertenece_a_grupo.",
        "matriz_global": "El nombre aparece dentro del texto de pertenece_a_grupo.",
        "ms_nombre_tenant": f"Tiene valor en {int(con('ms_nombre_tenant').sum())} empresas, "
                            f"{int((con('ms_nombre_tenant') & m365).sum())} de ellas con microsoft_365 = sí.",
        "saas (solo la parte de Microsoft, Google y Apple)":
            f"Microsoft en saas: {int(saas_ms.sum())} empresas, {int((saas_ms & m365).sum())} de ellas con "
            f"microsoft_365 = sí. Apple o Jamf en saas: {int(saas_ap.sum())}, "
            f"{int((saas_ap & (r['gestion_apple'] == 'sí')).sum())} de ellas con gestion_apple = sí. "
            f"Google Workspace en saas: {int(saas_go.sum())}; "
            f"{int((saas_go & (r['google_workspace'] == 'sí')).sum())} ya tenían google_workspace = sí y las otras "
            f"{int((saas_go & (r['google_workspace'] != 'sí')).sum())} pasan a sí.",
        # Las que se dejan
        "intune": f"{int(((r['intune'] == 'sí') & m365).sum())} de las {int(m365.sum())} empresas con Microsoft 365 "
                  "tienen intune.",
        "teams": f"{int(((r['teams'] == 'sí') & m365).sum())} de las {int(m365.sum())} empresas con Microsoft 365 "
                 "tienen teams.",
        "sharepoint": f"{int(((r['sharepoint'] == 'sí') & m365).sum())} de las {int(m365.sum())} empresas con "
                      "Microsoft 365 tienen sharepoint = sí.",
        "nis2": f"Con el sector agrupado se acierta el nis2 en el {100 * nis2_por_sector:.0f} % de las empresas; "
                f"con el CNAE exacto, en el {100 * nis2_por_cnae:.0f} %.",
        "datos_del_grupo_entero": f"{int(dg.sum())} empresas con cifras de grupo; de ellas, {int((dg & grupo).sum())} "
                                  f"pertenecen a un grupo. Hay {int((grupo & ~dg).sum())} de grupo sin cifras de grupo.",
        "dns_proveedor": f"De las {int(cf.sum())} con DNS en Cloudflare, {int((cf & cdn).sum())} tienen protección web; "
                         f"hay {int((cdn & ~cf).sum())} con protección web sin DNS en Cloudflare.",
        "empleados": f"Correlación de {emp.corr(fac, method='spearman'):.2f} (1 = siempre suben y bajan a la vez). "
                     f"El {100 * emp.between(200, 400).mean():.0f} % de las empresas tiene entre 200 y 400 empleados.",
    }


# ---------------------------------------------------------------------------------------------------------
# 5. Los cinco métodos (cada uno recibe solo el 80 % de entrenamiento y devuelve las columnas que elige)
# ---------------------------------------------------------------------------------------------------------
def modelo():
    """Regresión logística con imputación de vacíos (y aviso de vacío) y variables en la misma escala."""
    return make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                         LogisticRegression(C=0.1, max_iter=3000))


def matriz(v, cols):
    return pd.concat([v[c] for c in cols], axis=1)


def regla_auc(caidas):
    """Elegida si el acierto baja de media al menos 0,005 y la bajada es clara (media - 2 errores > 0)."""
    t = pd.DataFrame({c: {"media": np.mean(x), "se": np.std(x, ddof=1) / np.sqrt(len(x))} for c, x in caidas.items()}).T
    return t.index[(t["media"] >= UMBRAL_AUC) & (t["media"] - 2 * t["se"] > 0)].tolist()


def permutacion(v, cols, y, semilla, reps=2, perms=3):
    """Desordena la columna en empresas no vistas y mide cuánto baja el acierto. 10 pruebas por columna."""
    X = matriz(v, cols)
    pos = {c: [X.columns.get_loc(k) for k in v[c].columns] for c in cols}
    rng = np.random.default_rng(semilla)
    caidas = {c: [] for c in cols}
    for rep in range(reps):
        for tr, te in StratifiedKFold(5, shuffle=True, random_state=100 + rep).split(X, y):
            m = modelo().fit(X.iloc[tr], y.iloc[tr])
            Xte, yte = X.iloc[te].to_numpy(dtype=float), y.iloc[te]
            base = roc_auc_score(yte, m.predict_proba(Xte)[:, 1])
            for c in cols:
                d = []
                for _ in range(perms):
                    Xp = Xte.copy()
                    Xp[:, pos[c]] = Xp[rng.permutation(len(Xp))][:, pos[c]]
                    d.append(base - roc_auc_score(yte, m.predict_proba(Xp)[:, 1]))
                caidas[c].append(np.mean(d))
    return regla_auc(caidas)


def drop_column(v, cols, y, semilla, reps=2):
    """Quita la columna, vuelve a entrenar y mide cuánto baja el acierto. 10 pruebas por columna."""
    yy = y.to_numpy()
    folds = [(tr, te) for rep in range(reps)
             for tr, te in StratifiedKFold(5, shuffle=True, random_state=100 + rep).split(np.zeros(len(yy)), yy)]

    def aucs(cs):
        X = matriz(v, cs).to_numpy(dtype=float)
        return np.array([roc_auc_score(yy[te], modelo().fit(X[tr], yy[tr]).predict_proba(X[te])[:, 1])
                         for tr, te in folds])

    base = aucs(cols)
    return regla_auc({c: base - aucs([k for k in cols if k != c]) for c in cols})


def l1(v, cols, y, semilla, n_sub=50):
    """Regresión L1 (pone a cero lo poco útil). La fuerza se elige por validación cruzada.
    Se repite en 50 mitades de las empresas: elegida si sobrevive en al menos el 60 %."""
    X = matriz(v, cols)
    pre = make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler())
    Z = pre.fit_transform(X)
    var_col = {k: c for c in cols for k in v[c].columns}
    col_de = [var_col[n.replace("missingindicator_", "")] for n in pre.get_feature_names_out()]
    yy = y.to_numpy()
    lasso = lambda C: LogisticRegression(penalty="l1", solver="liblinear", C=C, max_iter=5000)  # noqa: E731
    resultados = []
    for C in np.logspace(-2.5, 0, 8):
        s = [roc_auc_score(yy[te], lasso(C).fit(Z[tr], yy[tr]).decision_function(Z[te]))
             for tr, te in StratifiedKFold(5, shuffle=True, random_state=300 + semilla).split(Z, yy)]
        resultados.append((np.mean(s), C))
    C = max(resultados)[1]
    rng = np.random.default_rng(semilla)
    veces = pd.Series(0.0, index=cols)
    for _ in range(n_sub):
        idx = rng.choice(len(yy), len(yy) // 2, replace=False)
        coef = lasso(C).fit(Z[idx], yy[idx]).coef_[0]
        for c in {col_de[j] for j in np.flatnonzero(coef)}:
            veces[c] += 1 / n_sub
    return veces.index[veces >= FRECUENCIA].tolist()


def shap_sombras(v, cols, y, semilla, pliegues=5):
    """Modelo de árboles con una copia desordenada de cada columna ("sombra", no puede predecir nada).
    SHAP se mide en empresas no vistas: elegida si pesa más que la mejor sombra en al menos 3 de 5 partes."""
    X = matriz(v, cols)
    rng = np.random.default_rng(semilla)
    S = pd.DataFrame(index=X.index)
    for c in cols:
        orden = rng.permutation(len(X))
        for k in v[c].columns:
            S["sombra__" + k] = X[k].to_numpy()[orden]
    XX = pd.concat([X, S], axis=1)
    pos = {c: [XX.columns.get_loc(k) for k in v[c].columns] for c in cols}
    pos_s = {c: [XX.columns.get_loc("sombra__" + k) for k in v[c].columns] for c in cols}
    yy = y.to_numpy()
    gana = pd.Series(0.0, index=cols)
    for tr, te in StratifiedKFold(pliegues, shuffle=True, random_state=200 + semilla).split(XX, yy):
        m = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200, l2_regularization=1.0,
                                           early_stopping=False, random_state=semilla).fit(XX.iloc[tr], yy[tr])
        sv = shap.TreeExplainer(m).shap_values(XX.iloc[te])
        sv = sv[1] if isinstance(sv, list) else sv
        real = pd.Series({c: np.abs(sv[:, pos[c]].sum(1)).mean() for c in cols})
        mejor_sombra = max(np.abs(sv[:, pos_s[c]].sum(1)).mean() for c in cols)
        gana += (real > mejor_sombra).astype(float) / pliegues
    return gana.index[gana >= FRECUENCIA].tolist()


def info_mutua(v, cols, y, semilla, n_perm=100, alfa=0.05):
    """Relación de cada columna con la respuesta, sin modelo. Se compara con la misma columna frente a la
    respuesta desordenada 100 veces: elegida si solo la supera el azar menos del 5 % de las veces."""
    rng = np.random.default_rng(semilla)
    yy = y.to_numpy()
    elegidas = []
    for c in cols:
        D = v[c]
        x = D.iloc[:, 0].to_numpy(dtype=float)
        if D.shape[1] == 1 and pd.Series(x).nunique() > 20:  # numérica
            x = np.where(np.isnan(x), np.nanmedian(x), x).reshape(-1, 1)
            mi = lambda t: mutual_info_classif(x, t, discrete_features=False, random_state=0)[0]  # noqa: E731
        else:  # categorías
            codigo = pd.factorize(D.astype(str).agg("|".join, axis=1))[0]
            mi = lambda t: mutual_info_score(t, codigo)  # noqa: E731
        obs = mi(yy)
        nulo = np.array([mi(rng.permutation(yy)) for _ in range(n_perm)])
        if (1 + (nulo >= obs).sum()) / (1 + n_perm) < alfa:
            elegidas.append(c)
    return elegidas


FUNCIONES = {"permutacion": permutacion, "drop_column": drop_column, "l1": l1,
             "shap": shap_sombras, "info_mutua": info_mutua}

EXPLICACION_METODOS = [
    ("Permutación", "Desordena la columna en empresas que el modelo no ha visto y mide cuánto baja el acierto.",
     "Otro chat: 10 pruebas por columna.",
     "En este chat hacía 5. Con más pruebas, la medida tiene menos error y es más fácil distinguir una columna "
     "útil del azar."),
    ("Drop-column", "Quita la columna, vuelve a entrenar el modelo y mide cuánto baja el acierto.",
     "Otro chat: 10 pruebas por columna.", "Mismo motivo que en la permutación."),
    ("L1 (Lasso)", "Regresión que pone a cero las columnas poco útiles. Se repite en 50 mitades de las empresas.",
     "Otro chat: la fuerza de la penalización se elige probando 8 valores.",
     "En este chat era fija y muy fuerte, y ponía a cero columnas que sí ayudan."),
    ("SHAP (árboles)", "Mide cuánto pesa cada columna en un modelo de árboles y la compara con copias "
     "desordenadas que no pueden predecir nada (idea de Boruta).",
     "Otro chat: el peso se mide en empresas que el modelo no ha visto.",
     "En este chat se medía con las mismas empresas del entrenamiento, y eso exagera el peso de las columnas "
     "numéricas, como la facturación."),
    ("Información mutua", "Relación de cada columna con la respuesta, una a una y sin modelo.",
     "Otro chat: cada columna se compara con su propia versión al azar, 100 veces.",
     "En este chat se comparaba con la mejor de todas las columnas, solo 10 veces, y eso castigaba a las "
     "columnas de sí/no frente a las numéricas."),
    ("Criterio común", "Cada método elige con el 80 % de las empresas, 10 veces. Una columna la elige un método "
     "si sale en al menos 6 de las 10 veces para algún producto. Lista final: columnas elegidas por 4 o más métodos.",
     "Igual en los dos chats.", "Así nunca se mide el acierto con las mismas empresas que se usaron para elegir."),
    ("De este chat", "Antes de empezar se quitan las columnas parecidas por definición (hoja 'Columnas parecidas') "
     "y se limpia saas. Se usan las columnas nuevas (sharepoint, certificaciones, ofertas de empleo...).",
     "Este chat.", "Columnas repetidas reparten el mérito entre ellas y confunden a los métodos."),
]


# ---------------------------------------------------------------------------------------------------------
# 6. Programa principal
# ---------------------------------------------------------------------------------------------------------
def acierto(v, ys, parts, columnas_por_particion):
    """AUC en el 20 % no usado para elegir, con la lista de columnas elegida en cada partición."""
    pred = {o: np.zeros(len(next(iter(ys.values())))) for o in ys}
    tam = []
    for p, (tr, te) in enumerate(parts):
        s = columnas_por_particion(p)
        tam.append(len(s))
        for o, y in ys.items():
            cols = [c for c in v if c in s and c not in excluir(o)] or ["facturacion_miles_eur"]
            X = matriz(v, cols)
            pred[o][te] += modelo().fit(X.iloc[tr], y.iloc[tr]).predict_proba(X.iloc[te])[:, 1] / 2
    return round(np.mean(tam), 1), {o: round(roc_auc_score(y, pred[o]), 3) for o, y in ys.items()}


def formatear(xw):
    """Letra Arial, cabecera en negrita, anchos de columna y texto ajustado."""
    for ws in xw.book.worksheets:
        for fila in ws.iter_rows():
            for celda in fila:
                celda.font = Font(name="Arial", size=10, bold=celda.font.bold)
                celda.alignment = Alignment(wrap_text=True, vertical="top")
        for col in ws.columns:
            largo = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max(12, largo + 2), 60)


def cabecera(ws, fila):
    for celda in ws[fila]:
        if celda.value is not None:
            celda.font = Font(name="Arial", size=10, bold=True)
            celda.fill = PatternFill("solid", fgColor="DDE7F0")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("excel", help="Excel de datos (hoja 'Datos') generado con datos_empresas_hornetsecurity.py")
    ap.add_argument("-o", "--salida", default="Importancia_columnas_Hornetsecurity.xlsx")
    a = ap.parse_args()

    original = pd.read_excel(a.excel, sheet_name="Datos", dtype=str).fillna("")
    r0 = original[original["estado_dns"] == "ok"].reset_index(drop=True)
    r = preparar(r0)
    v = variables(r)
    ys = respuestas(r)
    todas = list(v)
    print(f"{len(r)} empresas con datos, {len(todas)} columnas candidatas")
    print({o: int(y.sum()) for o, y in ys.items()})

    estrato = (ys["alguna_proteccion"] * 2 + ys["concienciacion"]).to_numpy()
    parts = [(tr, te) for rep in range(2)
             for tr, te in StratifiedKFold(5, shuffle=True, random_state=500 + rep).split(np.zeros(len(r)), estrato)]

    # sel[método][partición][producto] = columnas elegidas con el 80 % de entrenamiento
    sel = {m: [] for m in METODOS}
    for m in METODOS:
        for p, (tr, _) in enumerate(parts):
            vt = {k: d.iloc[tr].reset_index(drop=True) for k, d in v.items()}
            sel[m].append({o: FUNCIONES[m](vt, [c for c in todas if c not in excluir(o)],
                                           ys[o].iloc[tr].reset_index(drop=True), p // 5) for o in FIABLES})
            print(f"{METODOS[m]}: {p + 1} de {len(parts)}", flush=True)

    # Columnas que elige cada método: en al menos 6 de 10 particiones para algún producto
    frec = {m: pd.DataFrame({o: pd.Series([c for s in sel[m] for c in s[o]], dtype=str).value_counts()
                             .reindex(todas, fill_value=0) / len(parts) for o in FIABLES}) for m in METODOS}
    elige = pd.DataFrame({METODOS[m]: frec[m].max(axis=1) >= FRECUENCIA for m in METODOS})
    elige["nº de métodos"] = elige.sum(axis=1)
    elige = elige.sort_values("nº de métodos", ascending=False, kind="stable")
    final4 = elige.index[elige["nº de métodos"] >= 4].tolist()
    final3 = elige.index[elige["nº de métodos"] >= 3].tolist()

    def votos(p, minimo):
        n = pd.Series(0, index=todas)
        for m in METODOS:
            n[list({c for o in FIABLES for c in sel[m][p][o]})] += 1
        return set(n.index[n >= minimo])

    v_antes = variables(r0, quitar_parecidas=False)
    listas = [("Todas las columnas, sin quitar las parecidas", v_antes, lambda p: set(v_antes)),
              ("Todas las candidatas (ya sin parecidas)", v, lambda p: set(todas)),
              ("Elegidas por 3 o más métodos", v, lambda p: votos(p, 3)),
              ("Elegidas por 4 o más métodos", v, lambda p: votos(p, 4))]
    filas = []
    for nombre, vv, f in listas:
        n, auc = acierto(vv, ys, parts, f)
        filas.append({"lista de columnas": nombre, "nº de columnas (media)": n,
                      **{NOMBRE_PRODUCTO[o]: auc[o] for o in ys}})
    tabla_auc = pd.DataFrame(filas)
    print("\n", tabla_auc.to_string(index=False))
    print("\nElegidas por 4 o más métodos:", final4)

    # ---- Hojas explicativas
    medida = cuanto_coinciden(r0)
    parecidas = pd.DataFrame(
        [{"columna": q, "se parece a": k, "decisión": "se quita", "por qué se parecen": pq,
          "cuánto coinciden en tus datos": medida.get(q, ""), "por qué se queda la otra": pk}
         for q, k, pq, pk in PARECIDAS] +
        [{"columna": q, "se parece a": k, "decisión": "se dejan las dos", "por qué se parecen": pq,
          "cuánto coinciden en tus datos": medida.get(q, ""), "por qué se queda la otra": pk}
         for q, k, pq, pk in SE_DEJAN]).rename(columns={"por qué se queda la otra": "por qué se queda la otra / por qué se dejan las dos"})
    reglas = pd.DataFrame({"cómo se ha decidido": [
        "1. Se quita una columna solo si, por cómo se calcula, repite un dato que ya está en otra: sale del mismo "
        "registro o de la misma consulta, se calcula a partir de la otra, o está dentro de la otra.",
        "2. No se quita una columna solo porque se parezca a otra en los datos. Si mide algo distinto, se dejan "
        "las dos y deciden los métodos.",
        "3. De cada pareja se queda la que tiene dato para más empresas o más detalle, la más cercana a los "
        "productos, o la original de la que sale la otra.",
        "4. Cada decisión se comprueba con tus datos (columna 'cuánto coinciden en tus datos')."]})

    por_columna = []
    motivo_quitada = {q: f"Se quita: es parecida por definición a {k} (hoja 'Columnas parecidas')."
                      for q, k, _, _ in PARECIDAS}
    for c in original.columns:
        if c in todas:
            uso = "candidata"
            motivo = CONDICIONADAS.get(c, "Se estudia con los 5 métodos.")
            if c == "saas":
                motivo = "Se estudia, contando solo herramientas que no son de Microsoft, Google ni Apple."
        elif c in motivo_quitada:
            uso, motivo = "se quita por parecida", motivo_quitada[c]
        elif c in NO_SE_USAN:
            uso, motivo = "no se usa", NO_SE_USAN[c]
        else:
            uso, motivo = "no se usa", "No varía entre empresas."
        n_met = int(elige.loc[c, "nº de métodos"]) if c in todas else ""
        por_columna.append({"columna": c, "uso": uso, "motivo": motivo, "nº de métodos que la eligen": n_met,
                            "en la lista para el modelo": "sí" if c in final4 else ""})
    por_columna = pd.DataFrame(por_columna)

    resumen = pd.DataFrame(
        [("Empresas estudiadas", f"{len(r)} (las que tienen estado_dns = ok)"),
         ("Columnas del Excel", len(original.columns)),
         ("Se quitan por parecidas", f"{len([c for c in original.columns if c in QUITADAS])}, y la parte de saas "
                                     "de Microsoft, Google y Apple"),
         ("No se usan por otros motivos", int((por_columna["uso"] == "no se usa").sum())),
         ("Candidatas estudiadas", len(todas)),
         ("Lista para el modelo (4 o más métodos)", ", ".join(final4)),
         ("Lista amplia (3 o más métodos)", ", ".join(final3))] +
        [(f"Se puede predecir: {NOMBRE_PRODUCTO[o]}", f"{int(y.sum())} empresas ya lo tienen") for o, y in ys.items()] +
        [("No se puede predecir: 365 Total Backup, 365 Permission Manager y VM Backup",
          "Desde fuera no se ve quién los tiene, así que no hay con qué entrenar. Se pueden usar reglas con "
          "sharepoint, teams, exchange_propio, acceso_remoto y servidores_publicados.")],
        columns=["apartado", "resultado"])

    detalle = pd.concat({METODOS[m]: frec[m] for m in METODOS}, axis=1).round(1)
    detalle.columns = [f"{m} | {o}" for m, o in detalle.columns]

    with pd.ExcelWriter(a.salida, engine="openpyxl") as xw:
        resumen.to_excel(xw, sheet_name="Resumen", index=False)
        elige.replace({True: "✓", False: ""}).to_excel(xw, sheet_name="Columnas por método", index_label="columna")
        tabla_auc.to_excel(xw, sheet_name="Acierto de cada lista", index=False)
        reglas.to_excel(xw, sheet_name="Columnas parecidas", index=False)
        parecidas.to_excel(xw, sheet_name="Columnas parecidas", index=False, startrow=len(reglas) + 2)
        por_columna.to_excel(xw, sheet_name="Qué pasa con cada columna", index=False)
        pd.DataFrame(EXPLICACION_METODOS, columns=["método", "qué mide", "versión usada", "por qué esta versión"]) \
            .to_excel(xw, sheet_name="Métodos", index=False)
        detalle.to_excel(xw, sheet_name="Veces elegida", index_label="columna")
        formatear(xw)
        for ws in xw.book.worksheets:
            cabecera(ws, 1)
        cabecera(xw.book["Columnas parecidas"], len(reglas) + 3)
        xw.book["Acierto de cada lista"].cell(len(tabla_auc) + 3, 1).value = (
            "AUC: 0,5 = como tirar una moneda; 1 = acierta siempre. Medido con empresas que no se usaron para elegir.")
    print("->", a.salida)


if __name__ == "__main__":
    main()
