# LeadRadar · Data: modelo y API

Desde el dominio de una empresa, estima la probabilidad de que necesite productos de Hornetsecurity, genera las
empresas que sirve la API y una API que, además de servirlas, usa el modelo con los dominios que no tiene.

Los scripts están en la raíz del repo. La API con el modelo, su Docker y el modelo entrenado están en `mejoras/`. La
API de `api/` y el `docker-compose.yml` de la raíz no se han tocado. Los comandos se ejecutan desde la raíz del repo.

## Qué hay

| Archivo | Qué hace |
|---|---|
| `gathering.py` | Paso 1. Datos públicos de cada empresa (DNS, Microsoft, su web y certificados) a partir de la muestra inicial |
| `importance.py` | Paso 2. Estudio de columnas: cuáles ayudan a predecir cada producto |
| `synthesize.py` | Datos sintéticos (árboles de decisión, método CART) para entrenar |
| `training.py` | Modelo: una regresión logística por producto, y su validación |
| `clustering.py` | Grupos de empresas (k-means) para el mapa de calor |
| `contract.py` | Empresas inventadas con las columnas del contrato de la API, y sus comprobaciones |
| `leadradar.py` | Paso 3. Lo ejecuta todo y guarda el Excel final, `data/empresas.csv` y el modelo |
| `testing.py` | Probabilidad y ficha de un dominio nuevo, en directo |
| `mejoras/models/modelo_hornetsecurity.joblib` | El modelo entrenado, listo para cargar |
| `mejoras/api/app.py` | API (Flask): sirve las empresas de la base de datos y, si un dominio no está, usa el modelo |
| `mejoras/Dockerfile`, `mejoras/docker-compose.yml` | Imagen de esa API con el modelo, y Postgres |

## Muestra inicial

El proyecto empieza con `data/muestra_inicial.xlsx`, hoja **Muestra inicial**: 200 webs de empresas españolas
activas (205 empresas, porque algunas comparten web). Es una muestra estratificada: mantiene la proporción de
empresas que ya tienen algún producto de seguridad. Columnas:

| Columna | Qué es |
|---|---|
| Nombre, Web, Estado, Forma jurídica | La empresa. Solo se usan las que están activas y tienen web |
| Provincia, Comunidad autónoma | Dónde está |
| Código CNAE, Actividad | A qué se dedica (CNAE 2009) |
| Empleados, Facturación (miles de euros) | Su tamaño |
| Cuentas del grupo entero | `sí` si las cifras son de todo su grupo |
| Independencia | `independiente`, `filial` o `desconocida` |
| Matriz del grupo, País de la matriz | A qué grupo pertenece y de qué país es (código de 2 letras) |

## Cómo se ejecuta

Desde la raíz del repo, con Python 3.13:

```bash
pip install -r requirements-modelo.txt

# 1. Datos públicos de cada empresa de la muestra
python gathering.py data/muestra_inicial.xlsx -o data/Datos_empresas.xlsx

# 2. Estudio de columnas
python importance.py data/Datos_empresas.xlsx -o data/Importancia_columnas.xlsx

# 3. Modelo, validación, mapa de calor, empresas del contrato, Excel final, data/empresas.csv y el modelo
python leadradar.py data/Datos_empresas.xlsx --importancia data/Importancia_columnas.xlsx --muestra data/muestra_inicial.xlsx

# 4. Cargar las empresas en la base de datos (ver .env.example)
python scripts/cargar_empresas.py
```

El paso 1 guarda cada respuesta en `data/.cache_dominios`. Con `--solo-excel` usa solo esa caché y no consulta
nada en internet.

El Excel final (`data/LeadRadar_resultados.xlsx`) tiene todas las hojas: el resultado final (igual que
`data/empresas.csv`), cómo se calcula cada columna, resumen, comprobaciones, la muestra inicial, las columnas de los
datos, el estudio de columnas, validación, calibración, errores por umbral, mapa de calor y datos sintéticos.

El modelo usa siempre las mismas 8 columnas, elegidas con un estudio anterior con más empresas. Con las 200 de la
muestra, el estudio del paso 2 es más débil y su lista puede ser distinta.

## API

`mejoras/api/app.py` (Flask), con Postgres. Todas las rutas menos `/v1/health` y `/docs` piden la cabecera `X-API-Key`.

| Ruta | Qué devuelve |
|---|---|
| `GET /docs` | La documentación de la API (Swagger) |
| `GET /v1/health` | `{"status": "ok", "model": "ok"}` (`"model": "no disponible"` si falta el modelo) |
| `GET /v1/companies` | Todas las empresas de la base de datos, de mayor a menor valor esperado |
| `GET /v1/companies/<dominio>` | Si el dominio está en la base de datos, sus datos (`"source": "database"`). Si no, la predicción del modelo en directo (`"source": "model"`), **con los mismos campos** |

Para un dominio que no está en la base de datos:

- La API consulta en directo sus datos públicos (DNS, Microsoft, su web y crt.sh), en paralelo y **como mucho unos
  25 segundos**: lo que no llega a tiempo (casi siempre crt.sh) queda sin dato y el modelo lo rellena. Las
  predicciones se guardan 24 horas: si se repite la consulta, la respuesta es inmediata.
- `name`, `province_code` y `sector` no son públicos y vienen vacíos (`null`). `employees`, `arr_potential_eur` y
  `expected_value_eur` también, salvo que se pasen los empleados: `?employees=120`. La facturación es opcional:
  `?facturacion_miles_eur=45000`. Sin sector, el plan 4 (NIS2 o DORA) no se puede recomendar.
- Solo consulta dominios cuyas IP son públicas.
- Si falta el modelo, la API arranca igual: `/v1/companies` sigue funcionando y solo esta ruta responde 503.

Para arrancarla, desde la raíz del repo, con Docker Desktop abierto:

```bash
cp .env.example .env                                      # rellenar POSTGRES_USER, POSTGRES_PASSWORD y API_KEY
docker compose -f mejoras/docker-compose.yml up -d --build   # Postgres y la API con el modelo
pip install -r requirements.txt                           # lo que usa scripts/cargar_empresas.py
python scripts/cargar_empresas.py                         # carga data/empresas.csv
curl -H "X-API-Key: <clave>" http://localhost:8000/v1/companies/gestoria-benesol.example     # de la base de datos
curl -H "X-API-Key: <clave>" "http://localhost:8000/v1/companies/empresa.com?employees=120"  # con el modelo
```

Usa los mismos puertos (5432 y 8000) que el `docker-compose.yml` de la raíz: no se pueden arrancar los dos a la vez.
Para pararla: `docker compose -f mejoras/docker-compose.yml down`.

## Usar el modelo

```python
import joblib
modelo = joblib.load("mejoras/models/modelo_hornetsecurity.joblib")
# modelo["modelos"]: una regresión logística (sklearn Pipeline) por producto:
#   "seguridad_correo", "herramienta_dmarc" y "alguna_proteccion" (= purchase_probability)
# modelo["media"]: probabilidad media de las empresas inventadas (para elegir los motivos de top_reasons)
```

Para un dominio nuevo (necesita internet):

```bash
python testing.py empresa.com
python testing.py empresa.com --facturacion 45000   # en miles de euros, opcional
```

## Datos

Los datos no se suben al repositorio (`data/` está en `.gitignore`): la muestra inicial y los datos de empresas
reales tienen licencia académica, solo para el proyecto del bootcamp. Las empresas de `data/empresas.csv` son
todas inventadas (`is_synthetic: true`, dominios `.example`).
