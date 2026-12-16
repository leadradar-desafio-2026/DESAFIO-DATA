"""El modelo final: recibe un dominio y devuelve la probabilidad de que la empresa necesite cada producto.

Por dentro consulta el DNS, la web y crt.sh del dominio (con las funciones de gathering.py),
calcula las columnas y aplica las regresiones guardadas por training.py. La facturación es opcional.
Necesita internet. Usa gathering.py y el modelo guardado en mejoras/models/modelo_hornetsecurity.joblib.

Desde la terminal:   python testing.py empresa.com
                     python testing.py empresa.com --facturacion 45000      (en miles de euros)
Desde Python:        from testing import probabilidades
                     probabilidades("empresa.com")
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import joblib
import pandas as pd

import gathering as datos
from training import GRUPO, columnas, lista, numeros
from contract import a_contrato, base_contrato

MODELO = Path(__file__).resolve().parent / "mejoras" / "models" / "modelo_hornetsecurity.joblib"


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


TIEMPO_MAX = 25  # segundos: lo que no llegue a tiempo (casi siempre crt.sh) queda sin dato y el modelo lo rellena


def consultar(dominio, R, tiempo_max=TIEMPO_MAX):
    """Las mismas consultas que el script de datos, para un solo dominio. Primero el DNS y después el resto en
    paralelo, con un tiempo máximo: se usa lo que haya llegado."""
    st = {"dns": datos.collect_dns(dominio, R)}
    if st["dns"].get("estado") == "ok":
        def dns_extra():
            st["dns_extra"] = datos.collect_dns_extra(dominio, R)

        def microsoft():
            st["microsoft"] = ms = datos.collect_microsoft(dominio)
            if ((ms or {}).get("openid") or {}).get("tenant_id"):
                st["m365_extra"] = datos.collect_m365_extra(dominio, R, st["dns"], ms)

        def web():
            st["web"] = w = datos.collect_web(dominio)
            if w.get("estado") == "ok":
                st["web_extra"] = datos.collect_web_extra(dominio, w)  # empleo y certificaciones

        def crtsh():
            st["crtsh"] = c = datos.collect_crtsh(dominio)
            if c.get("estado") == "ok":
                st["subs"] = datos.collect_subs(dominio, R, c)

        hilos = ThreadPoolExecutor(4)
        wait([hilos.submit(f) for f in (dns_extra, microsoft, web, crtsh)], timeout=tiempo_max)
        hilos.shutdown(wait=False, cancel_futures=True)  # lo que siga en marcha termina solo y no se usa
    return datos.analyze(dominio, dict(st))


def probabilidades(dominio, facturacion=None, modelo=MODELO, R=None):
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
    m = joblib.load(modelo) if isinstance(modelo, (str, Path)) else modelo  # ruta o modelo ya cargado
    x = numeros(columnas(r))
    return {"dominio": dominio,
            "probabilidades": {nombre: float(m["modelos"][p].predict_proba(x)[0, 1]) for p, nombre in m["productos"].items()},
            "ya tiene": ya_tiene(r.iloc[0]), "indicios": indicios(r.iloc[0])}


def ficha(dominio, modelo, R, facturacion=None, empleados=None):
    """La empresa real consultada en directo, con los mismos campos que las empresas de la base de datos (el contrato).
    Lo que no es público queda vacío: name, province_code y sector; employees, arr_potential_eur y expected_value_eur
    también, salvo que se pasen los empleados."""
    fila = consultar(dominio, R)
    if fila.get("estado_dns") != "ok":
        raise ValueError(f"El dominio {dominio} no responde en el DNS: {fila.get('estado_dns')}")
    # Datos que salen de la muestra inicial: no se conocen (o los pasa quien consulta)
    fila.update(cnae="", sector="", provincia="", nis2="", dora="", empleados="" if empleados is None else empleados,
                facturacion_miles_eur="" if facturacion is None else facturacion)
    s = base_contrato(pd.DataFrame([fila]).fillna("").astype(str), filtrar=False)
    s["domain"], s["name"], s["province_code"], s["sector"] = dominio, None, None, None
    return a_contrato(s, modelo, modelo.get("media"), sintetica=False)[0]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dominio", help="por ejemplo, empresa.com")
    ap.add_argument("--facturacion", type=float, help="facturación en miles de euros (opcional)")
    ap.add_argument("--modelo", default=str(MODELO))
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
