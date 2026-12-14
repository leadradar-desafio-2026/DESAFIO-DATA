"""El modelo final: recibe un dominio y devuelve la probabilidad de que la empresa necesite cada producto.

Por dentro consulta el DNS, la web y crt.sh del dominio (con las funciones de datos_empresas_hornetsecurity.py),
calcula las columnas y aplica las regresiones guardadas por entrenar_modelo.py. La facturación es opcional.
Necesita internet y estos archivos en la misma carpeta: datos_empresas_hornetsecurity.py, entrenar_modelo.py,
datos_sinteticos.py y modelo_hornetsecurity.joblib.

Desde la terminal:   python predecir.py empresa.com
                     python predecir.py empresa.com --facturacion 45000      (en miles de euros)
Desde Python:        from predecir import probabilidades
                     probabilidades("empresa.com")
"""
import argparse

import joblib
import pandas as pd

import datos_empresas_hornetsecurity as datos
from entrenar_modelo import columnas, lista, numeros

GRUPO = {"Hornetsecurity", "Hornetsecurity (antispameurope)", "Hornetsecurity (marca blanca)", "Spamina", "Vade",
         "Proofpoint", "Proofpoint Essentials", "Proofpoint EFD", "EveryCloud", "Zerospam", "Altaro", "IT-Seal"}


def ya_tiene(f):
    """Qué tiene ya la empresa de cada producto, según las marcas visibles: del grupo, de la competencia o nada."""
    marcas = {"365 Total Protection / Spam and Malware Protection": set(lista(f["correo_filtro"])) - {"ninguno visible"},
              "DMARC Manager": set(lista(f["dmarc_herramienta"])) - {"Cloudflare DMARC", "Postmark", "MxToolbox"},
              "Security Awareness Service": set(lista(f["competencia"] + "; " + f["cliente_grupo_hornetsecurity"]))
              & {"KnowBe4", "Cofense", "SoSafe", "Hoxhunt", "IT-Seal"}}
    return {p: "ya es cliente del grupo" if m & GRUPO else f"con la competencia ({', '.join(sorted(m))})" if m
            else "sin nada visible" for p, m in marcas.items()}


def indicios(f):
    """Productos sin modelo (no hay empresas con respuesta conocida): indicio según reglas, no probabilidad."""
    m365 = f["microsoft_365"] == "sí"
    colabora = "sí" in (f["sharepoint"], f["teams"])
    remoto = f["acceso_remoto"] != ""  # VPN, Citrix o escritorios remotos: servidores propios
    windows_server = f["exchange_propio"] != "" or "IIS" in f["web_tecnologias"] or "ASP.NET" in f["web_tecnologias"] \
        or f["ms_inicio_sesion"] == "Federated"  # Exchange, web o inicio de sesión en Windows Server propio
    nivel = lambda fuerte, debil: "fuerte" if fuerte else "débil" if debil else "ninguno"  # noqa: E731
    return {"365 Total Backup / Permission Manager": nivel(m365 and colabora, m365),
            "VM Backup": nivel(remoto and windows_server, remoto or windows_server)}


def consultar(dominio, R):
    """Las mismas consultas que el script de datos, para un solo dominio (sin certificaciones ni empleo)."""
    st = {"dns": datos.collect_dns(dominio, R)}
    if st["dns"].get("estado") == "ok":
        st["dns_extra"] = datos.collect_dns_extra(dominio, R)
        st["microsoft"] = datos.collect_microsoft(dominio)
        if ((st["microsoft"] or {}).get("openid") or {}).get("tenant_id"):
            st["m365_extra"] = datos.collect_m365_extra(dominio, R, st["dns"], st["microsoft"])
        st["web"] = datos.collect_web(dominio)
        st["crtsh"] = datos.collect_crtsh(dominio)
        if st["crtsh"].get("estado") == "ok":
            st["subs"] = datos.collect_subs(dominio, R, st["crtsh"])
    return datos.analyze(dominio, st)


def probabilidades(dominio, facturacion=None, modelo="modelo_hornetsecurity.joblib", R=None):
    """Recibe un dominio (y, si se quiere, la facturación en miles de euros) y devuelve un diccionario con la
    probabilidad de cada producto, lo que ya tiene la empresa y los indicios de los productos de backup."""
    dominio = dominio.lower().strip().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]
    if R is None:
        R = datos.make_resolver(argparse.Namespace(system_resolver=False, resolver=None, dns_port=53,
                                                   dns_check="example.com"))
    fila = consultar(dominio, R)
    if fila.get("estado_dns") != "ok":
        raise ValueError(f"El dominio {dominio} no responde en el DNS: {fila.get('estado_dns')}")
    fila["facturacion_miles_eur"] = "" if facturacion is None else facturacion
    r = pd.DataFrame([fila]).fillna("").astype(str)
    m = joblib.load(modelo)
    x = numeros(columnas(r))
    return {"dominio": dominio,
            "probabilidades": {nombre: float(m["modelos"][p].predict_proba(x)[0, 1]) for p, nombre in m["productos"].items()},
            "ya tiene": ya_tiene(r.iloc[0]), "indicios": indicios(r.iloc[0])}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dominio", help="por ejemplo, empresa.com")
    ap.add_argument("--facturacion", type=float, help="facturación en miles de euros (opcional)")
    ap.add_argument("--modelo", default="modelo_hornetsecurity.joblib")
    ap.add_argument("--system-resolver", action="store_true", help="usar el DNS del sistema")
    ap.add_argument("--resolver", action="append", help=argparse.SUPPRESS)
    ap.add_argument("--dns-port", type=int, default=53, help=argparse.SUPPRESS)
    ap.add_argument("--dns-check", default="example.com", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)

    print(f"Consultando {a.dominio} (DNS, Microsoft, web y crt.sh; puede tardar un minuto)...")
    try:
        res = probabilidades(a.dominio, a.facturacion, a.modelo, datos.make_resolver(a))
    except ValueError as e:
        raise SystemExit(str(e))
    print(f"\n{res['dominio']}" + ("" if a.facturacion else "  (sin facturación: solo con lo que se ve del dominio)"))
    for nombre, p in res["probabilidades"].items():
        print(f"  {nombre}: {p:.0%}")
    print("  Security Awareness Service: sin modelo (muy pocas empresas lo tienen)")
    print("Lo que ya tiene:")
    for nombre, s in res["ya tiene"].items():
        print(f"  {nombre}: {s}")
    print("Indicios (productos sin probabilidad):")
    for k, v in res["indicios"].items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
