"""Empresas inventadas con las columnas exactas del contrato LeadRadar (Data <-> Full Stack). Lo usa leadradar.py.

1. Pasa cada empresa real de la muestra a los códigos del contrato: sector, provincia, proveedor de correo...
2. Inventa N empresas con el mismo método que synthesize.py. Todas llevan is_synthetic = true, un nombre
   inventado y un dominio .example (reservado: nunca es la web de una empresa real).
3. Calcula su probabilidad con el modelo y el resto de campos del contrato: segmento, plan, ARR, valor esperado,
   motivos y consejo de venta.
4. Comprueba el contrato y el apartado 1 del documento de KPIs (v0.2).

Perfil del cliente (KPIs v0.2): hasta 300 empleados, ningún sector IT (son partners) y las empresas a las que
Hornetsecurity o Proofpoint ya protegen el correo no son leads. Esas empresas de la muestra no se usan para inventar.
El estudio es de empresas de más de 25 empleados: las inventadas con 25 o menos se quitan al final.
"""
import re
import unicodedata

import numpy as np
import pandas as pd

from synthesize import sintetizar
from training import COLUMNAS, GRUPO, columnas, lista, numeros

# ---------------------------------------------------------------------------------------------------------
# Valores del contrato
# ---------------------------------------------------------------------------------------------------------
PRECIO_PLAN = {"plan_1_business": 2.90, "plan_2_enterprise": 4.40, "plan_3_enterprise_backup": 6.20,
               "plan_4_compliance_awareness": 7.90}  # euros por usuario y mes (ficticios, según el contrato)
NOMBRE_PLAN = {"plan_1_business": "Plan 1 Business", "plan_2_enterprise": "Plan 2 Enterprise",
               "plan_3_enterprise_backup": "Plan 3 Enterprise Backup",
               "plan_4_compliance_awareness": "Plan 4 Compliance & Awareness"}
PERFIL_MAX_EMPLEADOS = 300            # KPIs v0.2: empresas de hasta 300 empleados
PERFIL_MIN_EMPLEADOS = 25             # el estudio es de empresas de más de 25 empleados
SECTORES_FUERA_PERFIL = {"tecnologia"}  # KPIs v0.2: el sector IT queda fuera, son partners
SECTORES = ["industria", "logistica", "sanidad", "retail", "despacho_profesional", "construccion", "educacion",
            "hosteleria", "tecnologia", "alimentacion"]
PROVEEDORES = ["m365", "exchange_onprem", "google", "other"]
COMPETIDORES = ["mimecast", "barracuda", "trend_micro", "sophos", "other", None]
SEGMENTOS = ["fuera", "competencia", "legacy", "digital", "maduro"]  # en este orden gana el primero que encaje
CAMPOS = ["domain", "name", "province_code", "sector", "employees", "has_security_team", "is_synthetic", "mail_provider", "competitor",
          "segment", "is_target", "purchase_probability", "recommended_plan", "arr_potential_eur",
          "expected_value_eur", "top_reasons", "sales_tip"]

# Sector de la muestra -> sector del contrato. El contrato no tiene "otros": los que no encajan van al más parecido
SECTOR_CONTRATO = {
    "Industria manufacturera": "industria", "Agua y residuos": "industria", "Energía": "industria",
    "Transporte y logística": "logistica", "Sanidad y servicios sociales": "sanidad", "Comercio": "retail",
    "Actividades profesionales y técnicas": "despacho_profesional", "Servicios administrativos": "despacho_profesional",
    "Finanzas y seguros": "despacho_profesional", "Administración pública": "despacho_profesional",
    "Otros servicios": "despacho_profesional", "Construcción": "construccion", "Inmobiliario": "construccion",
    "Educación": "educacion", "Hostelería": "hosteleria", "Ocio y cultura": "hosteleria",
    "Información y comunicaciones": "tecnologia", "Agricultura, ganadería y pesca": "alimentacion"}

PROVINCIA_INE = {
    "alava": "01", "araba": "01", "albacete": "02", "alicante": "03", "alacant": "03", "almeria": "04", "avila": "05",
    "badajoz": "06", "baleares": "07", "illes balears": "07", "islas baleares": "07", "barcelona": "08",
    "burgos": "09", "caceres": "10", "cadiz": "11", "castellon": "12", "castello": "12", "ciudad real": "13",
    "cordoba": "14", "a coruna": "15", "la coruna": "15", "coruna": "15", "cuenca": "16", "girona": "17",
    "gerona": "17", "granada": "18", "guadalajara": "19", "guipuzcoa": "20", "gipuzkoa": "20", "huelva": "21",
    "huesca": "22", "jaen": "23", "leon": "24", "lleida": "25", "lerida": "25", "la rioja": "26", "lugo": "27",
    "madrid": "28", "malaga": "29", "murcia": "30", "navarra": "31", "ourense": "32", "orense": "32",
    "asturias": "33", "palencia": "34", "las palmas": "35", "las palmas de gran canaria": "35", "pontevedra": "36",
    "salamanca": "37", "santa cruz de tenerife": "38", "cantabria": "39", "segovia": "40", "sevilla": "41",
    "soria": "42", "tarragona": "43", "teruel": "44", "toledo": "45", "valencia": "46", "valladolid": "47",
    "vizcaya": "48", "bizkaia": "48", "zamora": "49", "zaragoza": "50", "ceuta": "51", "melilla": "52"}

# Señales públicas de departamento de seguridad propio: ofertas de empleo de ciberseguridad o una certificación
# de seguridad. Si no se ve ninguna, has_security_team = false (no se ve, que no es lo mismo que no tener)
SIN_EQUIPO = "Sin equipo de seguridad propio visible"
CERTIFICACION_SEGURIDAD = "ISO 27001|ENS|TISAX|SOC 2|PCI DSS"

COMPETIDOR_CODIGO = {"Mimecast": "mimecast", "Barracuda": "barracuda", "Trend Micro": "trend_micro", "Sophos": "sophos"}
COMPETIDOR_NOMBRE = {"mimecast": "Mimecast", "barracuda": "Barracuda", "trend_micro": "Trend Micro",
                     "sophos": "Sophos", "other": "otro proveedor de seguridad"}


def sin_acentos(x):
    return unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower().strip()


# ---------------------------------------------------------------------------------------------------------
# 1. Empresas reales de la muestra -> códigos del contrato
# ---------------------------------------------------------------------------------------------------------
def proveedor_correo(f):
    p = f["correo_plataforma"]
    if p.startswith("Microsoft 365") or (p.startswith("desconocida") and f["microsoft_365"] == "sí"):
        return "m365"
    if p.startswith("Exchange propio") or f["exchange_propio"] != "":
        return "exchange_onprem"
    return "google" if p.startswith("Google Workspace") else "other"


def competidor(f):
    """Competidor detectado (Proofpoint y las demás marcas del grupo no cuentan) y si es el que filtra el correo."""
    codigo = lambda marca: next((c for k, c in COMPETIDOR_CODIGO.items() if k in marca), "other")  # noqa: E731
    filtro = [m for m in lista(f["correo_filtro"]) if m != "ninguno visible" and m not in GRUPO]
    if filtro:
        return codigo(filtro[0]), 1
    codigos = [codigo(m) for m in lista(f["competencia"]) if m not in GRUPO]
    return (next((c for c in codigos if c != "other"), "other") if codigos else ""), 0


def base_contrato(r, filtrar=True):
    """Una fila por empresa real con todo lo que hace falta para el contrato, en números o códigos. Con filtrar=False
    no quita ninguna (para una empresa consultada en directo, aunque le falten sector, provincia o empleados)."""
    sector = np.where(r["cnae"].str[:2].isin(["10", "11"]), "alimentacion", r["sector"].map(SECTOR_CONTRATO))
    comp = r.apply(competidor, axis=1)
    t = pd.DataFrame({
        "sector": sector,
        "province_code": r["provincia"].map(lambda x: PROVINCIA_INE.get(sin_acentos(x))),
        "empleados": pd.to_numeric(r["empleados"], errors="coerce"),
        "facturacion_miles_eur": pd.to_numeric(r["facturacion_miles_eur"], errors="coerce"),
        "has_security_team": (r["empleo_puestos_it"].str.contains("ciberseguridad")
                              | r["certificaciones"].str.contains(CERTIFICACION_SEGURIDAD)).astype(float),
        "mail_provider": r.apply(proveedor_correo, axis=1),
    }, index=r.index)
    t = pd.concat([t, columnas(r).set_index(r.index)[[c for c in COLUMNAS if c != "facturacion_miles_eur"]]], axis=1)
    t["teams"] = (r["teams"] == "sí").astype(float)
    t["acceso_remoto"] = (r["acceso_remoto"] != "").astype(float)
    t["windows_server"] = ((r["exchange_propio"] != "") | r["web_tecnologias"].str.contains("IIS|ASP.NET")
                           | (r["ms_inicio_sesion"] == "Federated")).astype(float)
    t["competitor"] = [c for c, _ in comp]
    t["competidor_en_mx"] = [float(m) for _, m in comp]
    t["cliente_grupo"] = (r["cliente_grupo_hornetsecurity"] != "").astype(float)
    t["dmarc"] = r["dmarc"]
    t["nis2"] = r["nis2"]
    t["dora"] = (r["dora"] == "sí").astype(float)
    if not filtrar:
        return t.reset_index(drop=True)
    # Se quitan las que no tienen código del contrato y las que no son del perfil del cliente (KPIs v0.2)
    no_se_usan = {
        "sin sector, provincia o empleados": t["sector"].isna() | t["province_code"].isna() | t["empleados"].isna(),
        "más de 300 empleados": t["empleados"] > PERFIL_MAX_EMPLEADOS,
        "sector IT": t["sector"].isin(SECTORES_FUERA_PERFIL),
        "correo protegido por el grupo": r["correo_filtro"].map(lambda x: any(m in GRUPO for m in lista(x))),
    }
    print("Empresas de la muestra que no se usan:", {k: int(v.sum()) for k, v in no_se_usan.items() if v.any()})
    return t[~pd.concat(no_se_usan, axis=1).any(axis=1)].reset_index(drop=True)


# ---------------------------------------------------------------------------------------------------------
# 2. Inventar empresas
# ---------------------------------------------------------------------------------------------------------
CATEGORIAS = ["sector", "province_code", "mail_provider", "competitor", "dmarc", "nis2"]
PALABRAS = {
    "industria": ["Industrias", "Talleres", "Metalúrgica", "Fabricados", "Componentes"],
    "logistica": ["Transportes", "Logística", "Distribución", "Almacenes"],
    "sanidad": ["Clínica", "Centro Médico", "Residencias", "Laboratorios"],
    "retail": ["Comercial", "Distribuciones", "Suministros", "Almacenes"],
    "despacho_profesional": ["Asesoría", "Consultores", "Gestoría", "Ingeniería"],
    "construccion": ["Construcciones", "Obras", "Reformas", "Promociones"],
    "educacion": ["Colegio", "Academia", "Centro de Formación"],
    "hosteleria": ["Hoteles", "Restaurantes", "Grupo Hostelero", "Catering"],
    "tecnologia": ["Sistemas", "Tecnologías", "Soluciones Digitales", "Software"],
    "alimentacion": ["Conservas", "Alimentos", "Bodegas", "Lácteos", "Panificadora"]}
SILABAS = ["al", "be", "ca", "do", "fe", "ga", "li", "mo", "na", "ra", "so", "te", "vi", "za", "lo", "ne", "ri",
           "to", "mar", "sol", "ven", "ter", "cor", "lin", "dra", "ver", "mon", "ta"]  # para nombres que no existen


def inventar(base, n, semilla):
    """Mismo método que synthesize.py. Las columnas de texto se pasan a números y se devuelven al final."""
    t, codigos = base.copy(), {}
    for c in CATEGORIAS:
        t[c], codigos[c] = pd.factorize(t[c].fillna(""))
    s = sintetizar(t, n, semilla=semilla)
    for c in CATEGORIAS:
        s[c] = codigos[c].to_numpy()[s[c].astype(int)]
    s["empleados"] = s["empleados"].clip(1, PERFIL_MAX_EMPLEADOS).astype(int)
    s.loc[s["mail_provider"] == "m365", "microsoft_365"] = 1.0  # que no se contradigan
    s.loc[s["competitor"] == "", "competidor_en_mx"] = 0.0
    rng = np.random.default_rng(semilla)
    nombres, dominios = [], []
    for sector in s["sector"]:
        marca = "".join(rng.choice(SILABAS, rng.integers(2, 4))).capitalize()  # palabra inventada
        nombre = f"{rng.choice(PALABRAS[sector])} {marca} {rng.choice(['S.L.', 'S.A.'])}"
        raiz = re.sub(r"[^a-z0-9]+", "-", sin_acentos(nombre.rsplit(" ", 1)[0])).strip("-")
        dominio, k = f"{raiz}.example", 2
        while dominio in dominios:
            dominio, k = f"{raiz}-{k}.example", k + 1
        nombres.append(nombre)
        dominios.append(dominio)
    s["name"], s["domain"] = nombres, dominios
    return s


# ---------------------------------------------------------------------------------------------------------
# 3. Campos del contrato
# ---------------------------------------------------------------------------------------------------------
def segmento(e):
    """Gana el primero que encaje: fuera -> competencia -> legacy -> digital -> maduro."""
    if e["mail_provider"] not in ("m365", "exchange_onprem"):
        return "fuera"
    if e["competitor"]:
        return "competencia"
    if e["mail_provider"] == "exchange_onprem" or (e["acceso_remoto"] and e["windows_server"]):
        return "legacy"  # servidores propios
    if e["saas"] >= 2 and e["dmarc"] in ("sin DMARC", "none"):
        return "digital"  # muchas apps y correo débil
    return "maduro"


def plan(e, seg):
    """Reglas PROVISIONALES hasta que el cliente diga qué incluye cada plan (pendiente en el contrato)."""
    if seg == "fuera":
        return None
    if e["nis2"] == "esencial" or e["dora"]:
        return "plan_4_compliance_awareness"  # sector regulado: cumplimiento y concienciación
    if seg == "legacy" or (e["sharepoint"] and e["teams"]):
        return "plan_3_enterprise_backup"  # servidores propios, o datos en SharePoint y Teams que respaldar
    if seg in ("competencia", "digital"):
        return "plan_2_enterprise"  # igualar a la competencia o reforzar un correo débil
    return "plan_1_business"


TEXTO_MOTIVO = {  # (si la columna está por encima de la media, si está por debajo)
    "web_proteccion_cdn_waf": ("Web protegida con CDN/WAF", "Web sin protección CDN/WAF"),
    "facturacion_miles_eur": ("Facturación alta: {facturacion} M€", "Facturación baja: {facturacion} M€"),
    "microsoft_365": ("Usa Microsoft 365", "No usa Microsoft 365"),
    "n_subdominios_certificados": ("Muchos subdominios públicos ({subdominios})", "Pocos subdominios públicos ({subdominios})"),
    "saas": ("Usa {saas} en la nube", "Pocas herramientas en la nube ({saas_n})"),
    "dns_cloudflare": ("DNS en Cloudflare", None),
    "dns_nube_grande": ("DNS en un proveedor grande (AWS, Azure...)", None),
    "gestion_apple": ("Gestiona dispositivos Apple de empresa", None),
    "sharepoint": ("Usa SharePoint", None),
}


def motivos(e, z, aporte, alta):
    """2-4 motivos: lo que se ve de la empresa (competidor, DMARC) y las columnas que más mueven su probabilidad."""
    m = []
    if e["competitor"]:
        nombre = COMPETIDOR_NOMBRE[e["competitor"]]
        m.append(f"MX protegido por {nombre}" if e["competidor_en_mx"] else f"Usa {nombre} (competencia)")
    elif e["cliente_grupo"]:
        m.append("Ya usa otro producto del grupo Hornetsecurity")
    if e["dmarc"] == "sin DMARC":
        m.append("Sin DMARC")
    elif e["dmarc"] == "none":
        m.append("DMARC sin aplicar (p=none)")
    if not e["has_security_team"]:
        m.append(SIN_EQUIPO)  # el contrato pide que salga como motivo
    n = int(e["saas"])
    valores = {"facturacion": f"{e['facturacion_miles_eur'] / 1000:,.0f}".replace(",", "."), "saas_n": n,
               "saas": f"{n} herramienta" + ("s" if n != 1 else ""),
               "subdominios": 0 if pd.isna(e["n_subdominios_certificados"]) else int(e["n_subdominios_certificados"])}
    orden = [j for j in np.argsort(-np.abs(aporte)) if not pd.isna(e[COLUMNAS[j]])]  # sin dato no es motivo
    for j in orden:  # primero, las columnas que más empujan su probabilidad hacia arriba (o hacia abajo)
        sube, baja = TEXTO_MOTIVO[COLUMNAS[j]]
        texto = sube if (alta and aporte[j] > 0 and z[j] > 0) else baja if (not alta and aporte[j] < 0 and z[j] < 0) else None
        if texto and len(m) < 4:
            m.append(texto.format(**valores))
    for j in orden:  # si faltan, otros datos de la empresa que tiene en cuenta el modelo
        texto = TEXTO_MOTIVO[COLUMNAS[j]][0 if z[j] > 0 else 1]
        if len(m) < 2 and texto and texto.format(**valores) not in m:
            m.append(texto.format(**valores))
    if len(m) < 2 and not pd.isna(e["empleados"]):
        m.append(f"Tamaño: {int(e['empleados'])} empleados")
    return m[:4]


def consejo(e, seg, plan_):
    if seg == "fuera":
        return "No usa Microsoft: fuera del objetivo por ahora"
    if seg == "competencia":
        rival = "su proveedor actual" if e["competitor"] == "other" else COMPETIDOR_NOMBRE[e["competitor"]]
        return f"Campaña competitiva: comparar precio por usuario con {rival} en la renovación"
    if e["cliente_grupo"]:
        return f"Ya usa otro producto del grupo: proponer el {NOMBRE_PLAN[plan_]}"
    return {"legacy": "Servidores propios: proponer proteger el correo y hacer copias de seguridad de sus servidores",
            "digital": "Muchas apps y correo débil: abrir la conversación con DMARC y protección del correo",
            "maduro": "Microsoft sin protección adicional: ofrecer una prueba de 365 Total Protection"}[seg]


def a_contrato(s, modelo, media=None, sintetica=True):
    """Aplica el modelo ('cualquier producto de seguridad') y construye cada empresa con el formato del contrato.
    media: probabilidad media con la que se decide si un motivo sube o baja (por defecto, la de las empresas de s).
    Si no se saben los empleados, employees, arr_potential_eur y expected_value_eur quedan vacíos (null)."""
    tubo = modelo["modelos"]["alguna_proteccion"]
    x = numeros(s)
    prob = tubo.predict_proba(x)[:, 1]
    z = tubo[:-1].transform(x)[:, :len(COLUMNAS)]  # columnas en la misma escala (0 = empresa media)
    aporte = z * tubo[-1].coef_[0][:len(COLUMNAS)]  # puntos que suma o resta cada columna
    media = prob.mean() if media is None else media
    empresas = []
    for i, e in s.iterrows():
        seg = segmento(e)
        plan_ = plan(e, seg)
        sin_empleados = pd.isna(e["empleados"])
        arr = None if sin_empleados else round(e["empleados"] * PRECIO_PLAN[plan_] * 12) if plan_ else 0
        p = round(float(prob[i]), 2)
        empresas.append({
            "domain": e["domain"], "name": e["name"], "province_code": e["province_code"], "sector": e["sector"],
            "employees": None if sin_empleados else int(e["empleados"]),
            "has_security_team": bool(e["has_security_team"]), "is_synthetic": sintetica, "mail_provider": e["mail_provider"],
            "competitor": e["competitor"] or None, "segment": seg, "is_target": seg != "fuera",
            "purchase_probability": p, "recommended_plan": plan_, "arr_potential_eur": arr,
            "expected_value_eur": None if arr is None else round(p * arr), "top_reasons": motivos(e, z[i], aporte[i], prob[i] >= media),
            "sales_tip": consejo(e, seg, plan_)})
    return sorted(empresas, key=lambda e: -(e["expected_value_eur"] or 0))


# ---------------------------------------------------------------------------------------------------------
# 4. Comprobar el contrato
# ---------------------------------------------------------------------------------------------------------
def errores_contrato(e):
    """Lista de incumplimientos del contrato (vacía si la empresa es correcta). La usan también las pruebas."""
    err = []
    if list(e) != CAMPOS:
        err.append("campos distintos de los del contrato")
        return err
    texto = lambda v: isinstance(v, str) and v != ""  # noqa: E731
    entero = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0  # noqa: E731
    if not (texto(e["domain"]) and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", e["domain"])):
        err.append("domain")
    if not texto(e["name"]):
        err.append("name")
    if not (isinstance(e["province_code"], str) and re.fullmatch(r"\d\d", e["province_code"])
            and 1 <= int(e["province_code"]) <= 52):
        err.append("province_code")
    for campo, permitidos in (("sector", SECTORES), ("mail_provider", PROVEEDORES), ("competitor", COMPETIDORES),
                              ("segment", SEGMENTOS), ("recommended_plan", [*PRECIO_PLAN, None])):
        if e[campo] not in permitidos:
            err.append(campo)
    if not entero(e["employees"]) or e["employees"] == 0:
        err.append("employees")
    elif not PERFIL_MIN_EMPLEADOS < e["employees"] <= PERFIL_MAX_EMPLEADOS or e["sector"] in SECTORES_FUERA_PERFIL:
        err.append("perfil del cliente: 25 o menos empleados, más de 300 o sector IT")
    if e["is_synthetic"] is not True:
        err.append("is_synthetic")
    if not isinstance(e["has_security_team"], bool) or (e["has_security_team"] is False and SIN_EQUIPO not in e["top_reasons"]):
        err.append("has_security_team")
    if e["is_target"] != (e["mail_provider"] in ("m365", "exchange_onprem")):
        err.append("is_target")
    p = e["purchase_probability"]
    if not (isinstance(p, float) and 0 <= p <= 1 and round(p, 2) == p):
        err.append("purchase_probability")
    if not (entero(e["arr_potential_eur"]) and entero(e["expected_value_eur"])):
        err.append("_eur")
    elif e["recommended_plan"]:
        if e["arr_potential_eur"] != round(e["employees"] * PRECIO_PLAN[e["recommended_plan"]] * 12):
            err.append("arr_potential_eur")
        if e["expected_value_eur"] != round(p * e["arr_potential_eur"]):
            err.append("expected_value_eur")
    if not e["is_target"] and (e["recommended_plan"] is not None or e["expected_value_eur"] != 0):
        err.append("empresa fuera de objetivo con plan o valor")
    if (e["segment"] == "fuera") != (not e["is_target"]) or ((e["segment"] == "competencia") != bool(
            e["competitor"]) and e["is_target"]):
        err.append("segment")
    if not (isinstance(e["top_reasons"], list) and 2 <= len(e["top_reasons"]) <= 4 and all(map(texto, e["top_reasons"]))):
        err.append("top_reasons")
    if not texto(e["sales_tip"]):
        err.append("sales_tip")
    return err


def comprobaciones(empresas):
    """Las comprobaciones del apartado 1 del documento de KPIs (v0.2) y el formato del contrato, sobre todas las
    empresas. Devuelve una tabla: comprobación, qué se mira y cuántas empresas fallan."""
    df = pd.DataFrame(empresas)
    plan, objetivo = df["recommended_plan"], df["is_target"]
    arr = [round(e * PRECIO_PLAN[p] * 12) if isinstance(p, str) else 0 for e, p in zip(df["employees"], plan)]
    fallos = [
        ("Formato del contrato", "Los 16 campos, en orden, con sus tipos", sum(bool(errores_contrato(e)) for e in empresas)),
        ("Duplicados", "domain no se repite y no tiene vacíos", int(df["domain"].duplicated().sum() + (df["domain"] == "").sum())),
        ("Perfil del cliente", "employees de más de 25 y como máximo 300, y ninguna empresa del sector IT",
         int((~df["employees"].between(PERFIL_MIN_EMPLEADOS + 1, PERFIL_MAX_EMPLEADOS)
              | df["sector"].isin(SECTORES_FUERA_PERFIL)).sum())),
        ("Rangos", "purchase_probability entre 0 y 1, employees > 0, arr_potential_eur y expected_value_eur no negativos",
         int((~df["purchase_probability"].between(0, 1) | (df["employees"] <= 0) | (df["arr_potential_eur"] < 0)
              | (df["expected_value_eur"] < 0)).sum())),
        ("Valores permitidos", "mail_provider, competitor, segment, recommended_plan, sector y province_code",
         int((~df["mail_provider"].isin(PROVEEDORES) | ~(df["competitor"].isna() | df["competitor"].isin(COMPETIDORES))
              | ~df["segment"].isin(SEGMENTOS) | ~(plan.isna() | plan.isin(list(PRECIO_PLAN)))
              | ~df["sector"].isin(SECTORES) | ~df["province_code"].isin([f"{i:02d}" for i in range(1, 53)])).sum())),
        ("Coherencia", "si is_target es False, recommended_plan vacío y expected_value_eur 0",
         int((~objetivo & (plan.notna() | (df["expected_value_eur"] != 0))).sum())),
        ("Cálculos", "ARR = empleados × precio del plan × 12; valor esperado = probabilidad × ARR (redondeado al euro)",
         int(((df["arr_potential_eur"] != arr)
              | ((df["expected_value_eur"] - df["purchase_probability"] * df["arr_potential_eur"]).abs() > 0.5)).sum())),
        ("Nulos en has_security_team", "el campo no admite nulos", int(df["has_security_team"].isna().sum())),
    ]
    t = pd.DataFrame(fallos, columns=["comprobación", "qué se mira", "empresas con error"])
    t["resultado"] = np.where(t["empresas con error"] == 0, "Correcto", "Revisar")
    return t


# ---------------------------------------------------------------------------------------------------------
# 5. Cómo se calcula cada columna del contrato (hoja del Excel final)
# ---------------------------------------------------------------------------------------------------------
EXPLICACION_CAMPOS = [
    ("(todas las filas)", "Empresas inventadas a partir de las empresas reales de la muestra que cumplen el perfil del "
     "cliente (KPIs v0.2): hasta 300 empleados, fuera del sector IT y sin el correo protegido por Hornetsecurity o "
     "Proofpoint. Se inventan con el mismo método que los datos sintéticos (árboles de decisión, método CART): cada "
     "columna se inventa a partir de las anteriores, copiando cómo se combinan en las empresas reales. Al final se "
     "quitan las que tienen 25 empleados o menos (el estudio es de empresas de más de 25). Las filas van ordenadas de "
     "mayor a menor expected_value_eur."),
    ("domain", "El nombre inventado sin la forma jurídica, en minúsculas, sin acentos y con guiones, más '.example' "
     "(dominio reservado: nunca es la web de una empresa real). Si se repite, se le añade -2, -3..."),
    ("name", "Inventado: una palabra típica de su sector (por ejemplo 'Talleres' o 'Gestoría'), una marca hecha con 2 o "
     "3 sílabas al azar y 'S.L.' o 'S.A.'."),
    ("province_code", "La provincia de la empresa (muestra inicial) pasada a su código INE de 2 cifras: Madrid = 28, "
     "Barcelona = 08... Va como texto para no perder el 0 de delante."),
    ("sector", "El sector de su actividad (código CNAE de la muestra inicial) pasado a los sectores del contrato. CNAE 10 y "
     "11 = alimentacion. El contrato no tiene 'otros', así que los sectores sin equivalente van al más parecido."),
    ("employees", "Empleados de la muestra inicial, con un ruido de ±5 % al inventar. Más de 25 (el estudio es de "
     "empresas de más de 25 empleados) y como máximo 300 (perfil del cliente)."),
    ("has_security_team", "true si en su web se ven ofertas de empleo de ciberseguridad (columna empleo_puestos_it) o "
     "una certificación de seguridad: ISO 27001, ENS, TISAX, SOC 2 o PCI DSS (columna certificaciones). Si no se ve "
     "nada, false: no se ve, que no es lo mismo que no tener."),
    ("is_synthetic", "Siempre true: todas las empresas son inventadas."),
    ("mail_provider", "Quién le da el correo, según sus registros MX (columna correo_plataforma): m365 si es Microsoft "
     "365 (o no se sabe pero usa Microsoft 365), exchange_onprem si tiene Exchange propio, google si es Google "
     "Workspace y other en el resto."),
    ("competitor", "El competidor que filtra su correo (registros MX, columna correo_filtro) o, si no hay, el que se ve "
     "en otros registros (columna competencia): mimecast, barracuda, trend_micro, sophos u other. Vacío (null) si no "
     "se ve ninguno. Proofpoint y las marcas del grupo Hornetsecurity no cuentan como competencia."),
    ("segment", "El primero que encaje, en este orden: fuera (su correo no es Microsoft 365 ni Exchange propio) -> "
     "competencia (tiene competidor) -> legacy (Exchange propio, o acceso remoto publicado y servidores Windows) -> "
     "digital (2 o más herramientas en la nube y sin DMARC o con p=none) -> maduro (el resto)."),
    ("is_target", "true si el segmento no es 'fuera'."),
    ("purchase_probability", "Probabilidad de que tenga algún producto de seguridad, según el modelo: una regresión "
     "logística entrenada con los datos sintéticos y 8 columnas (protección web CDN/WAF, facturación, Microsoft 365, "
     "subdominios con certificado, herramientas en la nube, proveedor de DNS, gestión de Apple y SharePoint). "
     "Redondeada a 2 decimales."),
    ("recommended_plan", "Reglas provisionales, hasta saber qué incluye cada plan: vacío (null) si es 'fuera'; "
     "plan_4_compliance_awareness si es esencial para NIS2 o está en DORA; plan_3_enterprise_backup si es legacy o "
     "usa SharePoint y Teams; plan_2_enterprise si es competencia o digital; plan_1_business en el resto."),
    ("arr_potential_eur", "employees × precio del plan × 12 meses, redondeado al euro. Precio por usuario y mes: "
     "plan 1 = 2,90 €, plan 2 = 4,40 €, plan 3 = 6,20 €, plan 4 = 7,90 €. 0 si no tiene plan."),
    ("expected_value_eur", "purchase_probability × arr_potential_eur, redondeado al euro."),
    ("top_reasons", "Entre 2 y 4 motivos, en este orden: su competidor ('MX protegido por...' o 'Usa ... (competencia)') "
     "o 'Ya usa otro producto del grupo Hornetsecurity'; su DMARC ('Sin DMARC' o 'DMARC sin aplicar (p=none)'); 'Sin "
     "equipo de seguridad propio visible' si has_security_team es false; y las columnas del modelo que más suben su "
     "probabilidad (si está por encima de la media) o más la bajan (si está por debajo). Si faltan, otros datos de "
     "la empresa. Es una lista en formato JSON."),
    ("sales_tip", "Según el segmento: fuera -> 'No usa Microsoft: fuera del objetivo por ahora'; competencia -> "
     "comparar precio por usuario con su competidor en la renovación; si ya usa otro producto del grupo -> proponer "
     "el plan recomendado; legacy -> proteger el correo y hacer copias de seguridad de sus servidores; digital -> "
     "abrir la conversación con DMARC y protección del correo; maduro -> ofrecer una prueba de 365 Total Protection."),
]
