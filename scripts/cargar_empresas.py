'''
Script que lee el CSV de empresas y comprueba que los datos son correctos antes de cargarlos en Postgres.
Lee data/empresas.csv (no esta en git, ver .gitignore).
Comprueba: columnas, dominios, provincias, numeros y valores True/False.
Se corre desde la raiz del repo: python3 scripts/cargar_empresas.py
'''
import pandas as pd
import json
import os
import psycopg2
from dotenv import load_dotenv
import psycopg2.extras

def texto_es_lista(texto):
    try:
        resultado = json.loads(texto)
        if isinstance(resultado, list):
            return True
        else:
            return False
    except (json.JSONDecodeError, TypeError):
        return False

df_empresas = pd.read_csv("data/empresas.csv", dtype=str)
print(df_empresas.shape)

columnas_esperadas = ["domain", "name", "province_code", "sector", "employees", 
                      "has_security_team", "is_synthetic", "mail_provider", 
                      "competitor", "segment", "is_target", "purchase_probability", 
                      "recommended_plan", "arr_potential_eur", "expected_value_eur", "top_reasons", "sales_tip",
]
# DETALLE: las conversiones van a variables para NO TOCAR df_empresas.
columnas_csv = list(df_empresas.columns)

columnas_faltantes = set(columnas_esperadas) - set(columnas_csv)
if columnas_faltantes:
    raise ValueError(f"Faltan columnas obligatorias: {columnas_faltantes}")

columnas_sobrantes = set(columnas_csv) - set(columnas_esperadas)
if columnas_sobrantes:
    raise ValueError(f"Sobran la/s columna/s: {columnas_sobrantes}")

dominios_limpios = df_empresas["domain"].str.strip().str.lower()

dominios_vacios = (dominios_limpios.isna()) | (dominios_limpios == "")
print("Dominios vacios: ", dominios_vacios.sum())

dominios_repetidos = dominios_limpios.duplicated(keep = False) # keep = False hace que todas las copias sean marcadas y pasen por una revision porque no sabemos cual de las dos filas es la correcta
print("Dominios repetidos: ", dominios_repetidos.sum())

provincias_validas = []
for i in range(1, 53):
    provincias_validas.append(f"{i:02d}") # f"{i:02d}" rellena con ceros para armar de "01" a "52"
print("Codigo de provincias validas: ", len(provincias_validas))

provincias_invalidas = ~df_empresas["province_code"].isin(provincias_validas) # ~ con isin significa que no esta en la lista.
print("Provincias invalidas: ", provincias_invalidas.sum())

empleados_num = pd.to_numeric(df_empresas["employees"], errors = "coerce") 

empleados_erroneos = (empleados_num.isna()) | (empleados_num < 0)
print("Empleados erroneos: ", empleados_erroneos.sum())

probabilidad_num = pd.to_numeric(df_empresas["purchase_probability"], errors = "coerce") 
probabilidad_con_error = (probabilidad_num < 0) | (probabilidad_num > 1) | (probabilidad_num.isna())
print("Probabilidades con error: ", probabilidad_con_error.sum())

arr_num = pd.to_numeric(df_empresas["arr_potential_eur"], errors = "coerce")# errores = "coerce" hace que un valor que no se puede convertir a numero queda como "sin valor" en ve de dar error y despues se detecta con isna().
arr_con_error = (arr_num.isna()) | (arr_num < 0)
print("Ingresos anuales con error: ", arr_con_error.sum())

valor_esperado_num = pd.to_numeric(df_empresas["expected_value_eur"], errors = "coerce") # errores = "coerce" hace que un valor que no se puede convertir a numero queda como "sin valor" en ve de dar error y despues se detecta con isna().
valor_esperado_con_error = (valor_esperado_num.isna()) | (valor_esperado_num < 0)
print("Valor esperado con error: ", valor_esperado_con_error.sum())

valores_booleanos = ["true", "false"]

seguridad_con_error = ~df_empresas["has_security_team"].isin(valores_booleanos)
print("Seguridad con error: ", seguridad_con_error.sum())

sintetico_con_error = ~df_empresas["is_synthetic"].isin(valores_booleanos)
print("Sintetico con error: ", sintetico_con_error.sum())

objetivo_con_error = ~df_empresas["is_target"].isin(valores_booleanos)
print("Objetivo con error: ", objetivo_con_error.sum())

lista_de_filas = df_empresas["top_reasons"].apply(texto_es_lista)

top_reasons_con_error = ~lista_de_filas
print("Top reasons con error: ", top_reasons_con_error.sum())

deberian_ser_objetivo = df_empresas["mail_provider"].isin(["m365", "exchange_onprem"])

es_objetivo_real = df_empresas["is_target"] == "true"

objetivo_no_coincide = deberian_ser_objetivo != es_objetivo_real
print("Objetivo no coincide con proveedor: ", objetivo_no_coincide.sum())

no_objetivo = ~es_objetivo_real

no_objetivo_con_plan = no_objetivo & df_empresas["recommended_plan"].notna()
print("No objetivo con plan: ", no_objetivo_con_plan.sum())

no_objetivo_con_valor = no_objetivo & (valor_esperado_num != 0)
print("No objetivo con valor esperado distinto de 0: ", no_objetivo_con_valor.sum())

filas_malas = (dominios_repetidos
               | provincias_invalidas
               | empleados_erroneos
               | probabilidad_con_error
               | arr_con_error
               | valor_esperado_con_error
               | seguridad_con_error
               | sintetico_con_error
               | objetivo_no_coincide
               | top_reasons_con_error
               | no_objetivo_con_plan
               | no_objetivo_con_valor
               | dominios_vacios
               | objetivo_con_error
)

print("Las filas malas son: ", filas_malas.sum())

df_filas_malas = df_empresas[filas_malas]
df_filas_buenas = df_empresas[~filas_malas]

print("Filas buenas para cargar: ", len(df_filas_buenas))
print("Filas malas para revisar: ", len(df_filas_malas))

if len(df_filas_malas) > 0:
    df_filas_malas.to_csv("data/filas_malas.csv", index=False)
    print("Filas malas guardadas en data/filas_malas.csv")

columnas_a_cargar = ["domain", "name", "province_code", "sector", "employees", 
                      "has_security_team", "is_synthetic", "mail_provider", 
                      "competitor", "segment", "purchase_probability", 
                      "recommended_plan", "arr_potential_eur", "expected_value_eur", "top_reasons", "sales_tip",
]

df_carga = df_filas_buenas[columnas_a_cargar]
print(df_carga.shape)

df_carga = df_carga.astype(object)
df_carga = df_carga.where(df_carga.notna(), None)

print("competitor vacios: ", df_carga["competitor"].isna().sum())
print("recommended_plan vacios: ", df_carga["recommended_plan"].isna().sum())

df_carga["top_reasons"] = (df_carga["top_reasons"]).apply(json.loads)
print(type(df_carga["top_reasons"].iloc[0]))

filas = list(df_carga.itertuples(index=False, name=None))
print("Filas a cargar: ", len(filas))
print(filas[0])

load_dotenv()

url_render = os.environ.get("RENDER_URL")

if url_render:
    print("Cargando en Render")
    conexion = psycopg2.connect(url_render)
else:
    print("Cargando en local")
    conexion = psycopg2.connect(
        host="localhost",
        port=5432,
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
    )
print("Conexion ok")


columnas_sql = ", ".join(columnas_a_cargar)
consulta = f"INSERT INTO companies ({columnas_sql}) VALUES %s"

with conexion:
    with conexion.cursor() as cursor:
        cursor.execute("TRUNCATE TABLE companies")
        psycopg2.extras.execute_values(cursor, consulta, filas)
        cursor.execute("SELECT COUNT(*) FROM companies")
        print("Filas en la tabla: ", cursor.fetchone()[0])

conexion.close()



