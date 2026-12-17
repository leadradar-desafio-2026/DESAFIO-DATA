# LeadRadar: documentación técnica de Data

**Estado: versión final (17 dic 2026).** Reúne los ficheros y las medias páginas que el equipo ha compartido. Cada bloque indica quién es su responsable. Entrega: jueves 17 dic.

Formato de cada bloque (propuesta de Sheila): **Funcionalidad · Entradas y salidas · Ejecución · Decisiones tomadas · Limitaciones**. Lenguaje sencillo, más de negocio que técnico.

---

## 0. Resumen para negocio

LeadRadar ayuda al comercial de Hornetsecurity a decidir **a quién llamar primero**. Dado el dominio de una empresa española de hasta 300 empleados (sin el sector IT), dice si usa Microsoft, quién protege su correo, qué plan de Hornetsecurity venderle, con qué probabilidad comprará y cuánto valdría. Data produce la tabla de empresas, la base de datos y la API. Full Stack la muestra en un mapa y en un dashboard.

**Todos los datos son sintéticos** (`is_synthetic = true`): empresas inventadas a partir de una muestra de empresas reales, con precios de plan ficticios.

```
Datos públicos ─► Muestra real ─► Datos sintéticos (5.000) ─► Modelos ─► Base de datos ─► API ─► Full Stack
                                                                   └──► Embudo simulado ─► KPIs
```

---

## 1. Datos de empresas
*Responsable: Alejandra. Elaborado por Arman a partir del archivo `LeadRadar_resultados.xlsx` de Alejandra (16 dic).*

**Funcionalidad.** Reúne información pública de empresas reales y genera, a partir de ella, empresas inventadas con las columnas del contrato con Full Stack. Ninguna fila es una empresa real.

**Entradas y salidas.**
- Entrada: una muestra de empresas reales de una web pública de empresas (con web activa) y su información pública: DNS del dominio (quién lleva su correo, SPF, DMARC), si usa Microsoft 365 por sus páginas de inicio de sesión, su web oficial, certificados públicos y red de cada IP.
- Salida: las empresas inventadas con los 16 campos del contrato más `has_security_team` (dominio, nombre, provincia, sector, empleados, `has_security_team`, `is_synthetic`, proveedor de correo, competidor, segmento, `is_target`, probabilidad, plan, ARR, valor esperado, motivos y consejo de venta). El archivo de resultados trae las filas en orden de mayor a menor valor esperado.

**Ejecución.** Los scripts están en la raíz del repo y se ejecutan desde ahí, con Python 3.13 (`pip install -r requirements-modelo.txt`; el `README.md` del repo lo explica paso a paso):
1. `python gathering.py data/muestra_inicial.xlsx -o data/Datos_empresas.xlsx` recoge los datos públicos de cada empresa. Guarda cada respuesta en una caché y puede reanudarse; con `--solo-excel` no consulta internet.
2. `python importance.py data/Datos_empresas.xlsx -o data/Importancia_columnas.xlsx` estudia qué columnas ayudan a predecir cada producto.
3. `python leadradar.py data/Datos_empresas.xlsx --importancia data/Importancia_columnas.xlsx --muestra data/muestra_inicial.xlsx` lo ejecuta todo: `synthesize.py` crea las filas inventadas, se entrena y valida el modelo, se agrupan las empresas y se guardan el Excel final (`data/LeadRadar_resultados.xlsx`), `data/empresas.csv` y el modelo.

Los datos de `data/` no se suben al repositorio. El método exacto con que se generó el CSV v1.2 y su semilla no constan en el repositorio; el README describe cómo se genera el `data/empresas.csv` actual.

**Decisiones tomadas.**
- Solo información pública y consultas pasivas: no se escanean puertos, no se prueban contraseñas, no se recogen datos de personas.
- Perfil del cliente: de 26 a 300 empleados (el estudio es de empresas de más de 25), en España, sin el sector IT (son partners) y sin el correo ya protegido por Hornetsecurity o Proofpoint.
- Las empresas se inventan a partir de 147 empresas reales de ese perfil con un método de árboles de decisión (CART): cada columna se inventa a partir de las anteriores, copiando cómo se combinan en las reales. El número de empleados se mueve un ±5 % para no repetir cifras reales.
- Todas llevan `is_synthetic = true` y un dominio `.example`, reservado: nunca es la web de una empresa real. Si el nombre se repite, se le añade -2, -3...
- Cómo se calcula cada columna (resumen): la provincia pasa a su código INE de 2 cifras, como texto; el proveedor de correo sale de los registros MX; el competidor, del filtro de correo; `is_target` es verdadero si el correo es `m365` o `exchange_onprem` (regla del contrato); `has_security_team` es verdadero si se ven ofertas de ciberseguridad o una certificación (ISO 27001, ENS, TISAX, SOC 2 o PCI DSS); el ARR y el valor esperado siguen la regla del contrato. El detalle está en la hoja "Cómo se calcula cada columna" del archivo.
- Comprobaciones del contrato: 16 campos en orden más `has_security_team`, sin duplicados, perfil del cliente, rangos, valores permitidos, coherencia (no objetivo: sin plan y valor 0) y cálculos. Todas correctas, con 0 errores.
- Parecido con la muestra real: las columnas de los datos inventados se parecen a las de la muestra entre un 98 % y un 100 %.

**Limitaciones.**
- Los datos inventados no añaden información nueva: solo más filas con los patrones de la muestra. No sirven para medir el acierto final de un modelo.
- Las reglas de `recommended_plan` son provisionales hasta saber qué incluye cada plan, y los sectores sin equivalente en el contrato van al más parecido.
- Si Microsoft no aparece en el DNS, no significa que no lo usen.
- **Versión de la entrega.** La entrega usa el CSV v1.2 (5.000 empresas, 3.228 objetivo, 135 leads), que es el que tienen la API, la app y los KPIs. El archivo de 16 dic (4.975 empresas, 3.215 objetivo) y su modelo se presentan como la siguiente versión (propuesta de Sheila, 16 dic, con Patricio de acuerdo).

---

## 2. Modelos
*Para la entrega se usa el CSV v1.2; el modelo de Alejandra es la siguiente versión. Responsables: Alejandra (propuesta de modelo), Hernán (primer CSV sintético para que el equipo pudiera empezar).*

**Funcionalidad.** Estiman la probabilidad de compra y el plan recomendado de cada empresa, y agrupan empresas parecidas para el mapa de calor.

**Entradas y salidas.**
- Entrada: las columnas de la empresa, de las que el estudio de importancia (cuatro métodos) elige ocho: protección web (CDN o WAF), facturación, Microsoft 365, subdominios con certificado, herramientas en la nube, DNS en Cloudflare, DNS en una nube grande y gestión de dispositivos Apple.
- Salida: `purchase_probability` (0 a 1, dos decimales), `recommended_plan` y los grupos para el mapa.

**Ejecución.** El modelo se entrena con `training.py` y los grupos con `clustering.py`; los dos los lanza `leadradar.py` (ver bloque 1). El modelo entrenado se guarda en `mejoras/models/modelo_hornetsecurity.joblib`: tiene una regresión logística por producto (`seguridad_correo`, `herramienta_dmarc` y `alguna_proteccion`, que es `purchase_probability`) y usa siempre las mismas 8 columnas. Para ver la probabilidad y la ficha de un dominio nuevo: `python testing.py empresa.com` (necesita internet). Solo hay que cargar archivos `.joblib` generados por el equipo. La propuesta de Alejandra usa una regresión logística por producto con validación cruzada en 5 partes repetida 10 veces, y k-means (4 grupos) para el mapa de calor. Se entrena con 5.000 filas inventadas que cuentan como 200 empresas.

**Decisiones tomadas.**
- Una empresa es **objetivo** si usa Microsoft (`m365` o `exchange_onprem`). Sin puntuación mínima.
- Una empresa **no objetivo** no lleva plan y su valor esperado es 0.
- **Lead cualificado:** objetivo con probabilidad ≥ 0,5.
- Valor económico: ARR = empleados × precio del plan × 12. Valor esperado = probabilidad × ARR. Sin decimales.
- Qué columnas entran en el modelo: las elige el estudio de importancia (permutación, quitar la columna, L1 y información mutua), con el 80 % de las empresas para elegir y el 20 % para medir. La provincia no pesa.
- `purchase_probability` es la probabilidad de que la empresa tenga algún producto de seguridad.

**Parte de Hernán: primer CSV sintético y maqueta de modelo comercial.** *Según lo que contó Hernán el 16 dic.*
- **Funcionalidad:** preparó con un script un primer conjunto de 1.000 empresas inventadas y avanzó en la maqueta de un modelo de ML para predecir leads o clientes potenciales. Así el equipo comercial tenía una base de trabajo coherente mientras se consolidaban los datos definitivos.
- **Entradas y salidas:** el conjunto es sintético, pero se calculó a partir de las estadísticas de muestras reales (tamaño de plantilla, sectores, ubicaciones y entorno de correo). Salida: un CSV local (`data_local/`, fuera de Git) alineado con el contrato con Full Stack, con nombres y dominios genéricos.
- **Ejecución:** script modular en Python (numpy y pandas) con generación aleatoria reproducible (`np.random.default_rng` con semilla fija). Se divide en dos pasos: creación de las empresas base y enriquecimiento con señales comerciales y propensión simulada. Se ejecutó solo en local, desde la terminal de VS Code en la raíz del proyecto (`python data_generation/synthetic_signals.py`): muestra por consola un resumen de validación y, si se pide, exporta el CSV a `data_local/synthetic_signals_output.csv`, fuera del repositorio. El script no está en el repo; Hernán pasó el CSV al equipo por Slack.
- **Decisiones tomadas:** partir de distribuciones basadas en datos reales para que las pruebas tuvieran sentido comercial desde el primer día; mantener los archivos sintéticos fuera del repositorio; adaptarse después al dataset ya calculado del grupo.
- **Limitaciones:** es una primera base sintética con identificadores genéricos y el modelo quedó en maqueta, sin historial comercial real cerrado. No sustituye al dataset definitivo: la entrega usa el CSV de Alejandra (v1.2).

**Cómo de bueno es el modelo de Alejandra (validación cruzada).**

| Producto | Acierto (AUC) | Lectura |
|---|---|---|
| Filtro de correo (365 Total Protection / Spam and Malware Protection) | 0,61 | Poco por encima del azar (0,5) |
| DMARC Manager | 0,85 | Bueno |
| Cualquier producto de seguridad | 0,73 | Aceptable |

Con el umbral de 0,5, el modelo marca pocas empresas (19 en la muestra) y se le escapan muchas compradoras (el 70 %). Con 0,2 marca más (84), pero la mayoría no compra. Las probabilidades son razonables: en los cinco grupos de empresas, la probabilidad media del modelo se parece al porcentaje real de empresas que tienen el producto.

**Limitaciones.**
- No hay historial de ventas: la probabilidad viene de un modelo entrenado con una muestra de 200 empresas, no de compras reales.
- Los planes y sus precios son ficticios hasta que el cliente dé los reales. Qué incluye cada plan está pendiente de confirmar.
- Con el CSV v1.2 solo 135 de 3.228 empresas objetivo llegan a 0,5.
- Falta decidir si el plan recomendado pasa a ser un producto de Hornetsecurity (cambiaría varios KPIs).

---

## 3. Base de datos
*Responsable: Beatriz, con la ayuda de Isaías. Revisado por Beatriz el 16 dic. Código y documentos ya en `main` (pull request nº 7, llegó con el PR #6).*

**Qué ha hecho Beatriz.** La creación de la base de datos, los modelos conceptual, lógico y entidad-relación, las consultas y la validación, la copia de seguridad y la restauración.

**Qué ha hecho Isaías.** Corrigió la parte de la base de datos: las incidencias de calidad que salieron al cargar el CSV y su corrección. También ayudó con los mapas conceptual, lógico y entidad-relación, y con la versión v2 de los scripts.

**Funcionalidad.** Guarda las empresas, su evaluación comercial y los motivos de forma ordenada y sin duplicados, y permite recuperar los datos si algo falla.

**Entradas y salidas.**
- Entrada: `empresas.csv`.
- Salida: una base de datos relacional en **PostgreSQL** (`cybersecurity`) con las tablas `company`, `evaluation`, `reason`, `province`, `sector`, `mail_provider`, `competitor`, `segment` y `plan`. Normalizada en tercera forma normal. Diagramas conceptual, lógico y ER en `Diagramas_Conceptual_Logico_ER.pdf`.
- Copias de seguridad en `backup/` (copia, fichero `.sql` y un log). Los ficheros llevan el nombre de la base de datos, `cybersecurity`.

**Ejecución.** La conexión (servidor, puerto, base, usuario y contraseña) se lee de variables de entorno o de un `.env` fuera de Git (`config.py`, `.env.example`). Se crean las tablas, se carga con `script_carga_v4.py`, se ejecutan las consultas con `queries_v4.py` y se hace la copia con `back_up_bd_v4.py`. La restauración usa `restore_backup_v3.py`, indicando antes el fichero a restaurar. Las validaciones de calidad están en `validaciones_v4.py` y se pasan solas antes de la copia y después de la restauración.

**Decisiones tomadas.**
- Antes de cada copia se comprueban: duplicados, campos obligatorios vacíos, valores fuera de rango, integridad entre tablas, empresas sin evaluación y evaluaciones sin motivos.
- Se hizo una prueba completa desde una base vacía: crear, cargar, validar, copiar, restaurar y verificar. Resultado correcto.
- Incidencias encontradas con el CSV final: 5.000 filas con provincia no encontrada (resuelto normalizando `province_code`) y 1.772 sin plan (son las empresas no objetivo, que por contrato no llevan plan).

**Limitaciones y puntos abiertos.**
- **Dos diseños en PostgreSQL.** La API publicada usa una sola tabla `companies` (código de Patricio, ya en `main`, desplegada en Render). La base de datos de este bloque tiene varias tablas normalizadas en 3FN y añade las comprobaciones de calidad y las copias de seguridad. La app lee de la API de Patricio (PostgreSQL en Render, tabla `companies`); la base de este bloque es un diseño aparte.
- **Regla de plan para no objetivo (resuelta el 15 dic).** La versión v4 asignaba `plan_2_enterprise` a las empresas con probabilidad ≥ 0,80 y sin plan. Eran 6 empresas con correo Google, es decir, **no objetivo**, que por contrato quedan sin plan y con valor esperado 0. Full Stack prefiere la regla del contrato y Beatriz corrige el script de carga para que la base de datos y el CSV coincidan.
- La versión de las tablas, los scripts (v1 a v4) y los nombres de fichero deberían quedar fijados antes de entregar. La evolución de las versiones está en `Data_Quality_Report.md`.

---

## 4. API y carga de datos
*Responsable: Patricio. Media página recibida el 16 dic (`API y carga de datos.md`).*

**Funcionalidad.** Entrega a la aplicación de ventas las empresas candidatas, ordenadas por el valor esperado en euros, para que el comercial cualifique más rápido y sepa a quién llamar primero. De cada una muestra la probabilidad de compra, el plan recomendado y los motivos.

**Entradas y salidas.**
- Entrada: el CSV v1.2, con 5.000 empresas sintéticas (3.228 objetivo). Antes de cargarlo se revisa y las filas con errores se apartan.
- Salida: la lista de empresas y la ficha de cada una, protegidas con una clave. Full Stack confirmó que los datos coinciden al 100 % con el archivo (Patricio, 16 dic).
- Llamadas: `GET /v1/health` (sin clave, devuelve `{"status":"ok"}`), `GET /v1/companies` y `GET /v1/companies/{domain}`. Cada empresa lleva los 16 campos del contrato más `has_security_team`.

**Ejecución.** Está publicada en internet, con su propia base PostgreSQL en Render (tabla `companies`), y la aplicación lee de ella sin instalar nada. Para trabajar en local se levanta con Docker (`docker compose up -d`) y se cargan los datos con `python3 scripts/cargar_empresas.py`.

**Decisiones tomadas.**
- Solo datos sintéticos, ningún dato real de empresas.
- Es objetivo la empresa que usa Microsoft (3.228 de 5.000).
- Volver a cargar los datos reemplaza los anteriores, sin duplicar.
- La API usa PostgreSQL con una tabla `companies`; la propia tabla impone la regla del contrato (no objetivo: sin plan y valor 0).
- La clave va en la cabecera `X-API-Key` y se compara con `hmac.compare_digest`. Se entrega a Full Stack con Password Pusher y nunca se escribe en GitHub ni en el chat.
- Full Stack pidió `/v1/health` sin clave, sin paginación y sin `/v1/provinces`.
- Documentación interactiva con Swagger en `/docs` (`api/openapi.yaml`, pull request nº 8). `/docs` y `/openapi.yaml` se abren sin clave, igual que `/v1/health`.

**Limitaciones.**
- Las cifras son simuladas: es una demo, no promete resultados.
- Las 1.772 empresas que no usan Microsoft están en la API, pero salen sin plan y con valor 0, aunque hay productos para ellas. Ofrecerles un plan es un siguiente paso.
- La API de la entrega (`api/`) sirve la probabilidad que ya viene calculada en el archivo. Puntuar al momento un dominio nuevo lo hace la segunda versión de la API, en `mejoras/` (Alejandra), que no es la que usa la app. Está desarrollada, pero pendiente de revisión de Ciberseguridad y de implementarse en la app. Predice un dominio nuevo, pero no lo guarda en la base.
- Con el plan gratuito, la primera consulta puede tardar cerca de un minuto y la base caduca a los 30 días.
- La entrega usa el v1.2 (5.000 y 3.228). El archivo de 4.975 empresas de Alejandra queda como siguiente versión.

---

## 5. KPIs y análisis
*Responsable: Sheila. Media página recibida el 16 dic (`Documentacion_EDA_KPIs_Sheila.md`), actualizada con el CSV definitivo v1.2. Su EDA ya está en `main` (pull request nº 3, carpeta `eda/`).*

**Funcionalidad.** Responde a la pregunta de negocio: a qué empresas debería llamar primero el equipo comercial y dónde está el valor. Revisa el CSV final antes de que lo usen la app y la base de datos, y calcula los indicadores del dashboard y de la presentación: empresas objetivo, leads cualificados, valor esperado, planes, competidores y mapa por provincia.

**Entradas y salidas.**
- Entrada: `empresas.csv` (5.000 empresas con los 16 campos del contrato con Full Stack más `has_security_team`).
- Salidas: el notebook `EDA_empresas.ipynb` y el PDF `KPIs_resultados_v1.2.pdf`, con las cifras de cada indicador y los datos del mapa por provincia.

**Ejecución.**
1. Activar el entorno virtual e instalar las librerías: `pip install -r requirements.txt`.
2. Copiar el CSV en `data/empresas.csv` (el CSV no se sube al repositorio).
3. Abrir `EDA_empresas.ipynb` y ejecutar todas las celdas.

**Decisiones tomadas.**
- Antes de calcular nada se comprueba que el CSV cumple el contrato: columnas, valores permitidos, reglas de empresa objetivo, cálculo del ARR y del valor esperado, y que no hay celdas que Excel pueda ejecutar como fórmulas. Así la app y el EDA dan las mismas cifras.
- Lead cualificado: empresa objetivo con probabilidad de compra de 0,5 o más (umbral acordado con Full Stack).
- Enfoque geográfico: 33 provincias que incluyen los grandes polos empresariales (Madrid, Barcelona, Valencia, Sevilla, Málaga, Bizkaia, Zaragoza, Baleares, Alicante o Murcia). En el mapa solo se cuentan las empresas objetivo, igual que en el dashboard.
- Resultados principales: 3.228 empresas objetivo (64,6 %), 135 leads cualificados y 10,66 M€ de valor esperado sobre un ARR potencial de 50,53 M€. Madrid y Barcelona suman el 56,2 % del valor y Madrid sola tiene 61 de los 135 leads.

**Limitaciones y próximos pasos.**
- Ampliar el mapa al resto de provincias en una segunda fase.
- La demostración usa datos sintéticos; con el historial real de ventas del cliente, el modelo afinaría la probabilidad de compra.
- Usar los precios reales de los planes cuando el cliente nos los pase.
- Los indicadores del embudo se enseñan con datos simulados hasta tener las llamadas reales (ver sección 6).

---

## 6. Embudo comercial simulado
*Responsable: Arman. Texto completo en `funnel/README.md`.*

**Funcionalidad.** Simula lo que pasa después de la llamada: lead → reunión → oportunidad → ganada o perdida, con importe y fechas. Alimenta los KPIs 3.1 a 3.4 del manager.

**Entradas y salidas.** Entrada: el CSV de empresas (solo las objetivo). Salida: `data/embudo_sintetico.csv`, una fila por lead contactado, con `is_synthetic = true`.

**Ejecución.** Desde la carpeta `funnel/`: `python generate_funnel.py --companies <empresas.csv> --out data/embudo_sintetico.csv --seed 42`. Misma entrada y semilla, mismo resultado.

**Decisiones tomadas.** CSV y no tabla de base de datos (el contrato no tiene embudo). Las tasas dependen de la probabilidad de compra. Todas las tasas están en un solo sitio.

**Limitaciones.** Las tasas son supuestos, no datos reales. Con los datos actuales salen pocas ventas ganadas (unas 10 de 1.519 leads contactados). El código, los tests y el CSV ya están en `main` (pull request nº 5, aprobada por Ciber, y PR #6 a `main`). Carlos (Full Stack) dio el OK y comprueba si el CSV encaja en la app; si cambia algún nombre de columna, lo adapta Full Stack o se ajusta el generador.

---

## 7. Seguridad y calidad
*Responsable: equipo de Ciberseguridad. Media página recibida el 16 dic (`seguridad_documentacion_tecnica.md`).*

**7.1 Revisión de pull requests**

**Qué hicimos.** Revisamos con una checklist basada en OWASP los PR de Data que van a `develop` y `main`. El PR #2 (`feature/dataset` → `develop`, commit `16113cb`) se revisó de forma estática, fusionando nuestra revisión con las fichas de otro equipo. Resultado: **cambios requeridos**, con 7 hallazgos ALTO, 4 MED y 4 BAJO. Los más relevantes: falta de `.gitignore`, SSRF por redirecciones en `fetch()`, entrada sin validar en `testing.py:65`, `joblib.load` sin comprobar el modelo, fórmulas inyectables en Excel, datos SABI con licencia y la configuración de fusión del repositorio.

**Decisiones.** Severidades BLOQ, ALTO, MED y BAJO: no se fusiona con un ALTO sin corregir, y un MED se corrige en el siguiente PR. Cada hallazgo lleva la corrección concreta y cómo comprobarla.

**Limitaciones.** Revisión estática: no se ejecutó el código ni se hicieron consultas a Internet. La configuración de fusión (solo squash) no se verificó, porque requiere permisos de administración. No se escaneó el historial completo con gitleaks o trufflehog. Faltan por revisar los datos de entrada (export de SABI).

- **PR #6 (`develop` → `main`):** fusionado el 16 dic a las 17:32. Con él, el EDA, la API, el embudo, la base de datos y Swagger ya están en `main`. Antes de fusionarlo, Ciber pidió cinco correcciones (textos que Excel puede tomar por fórmulas en `gathering.py`, imports que faltan en los scripts de `propuesta/`, restaurar el `README.md`, avisos sobre `joblib.load` y comprobar los tests del embudo). Los tests del embudo dan 14 passed sin cambios. Las demás correcciones van en PR nuevos a `develop` y después a `main`.
- **Proceso:** Ciber revisa y aprueba los PR. Solo Ciber hace el merge a `main`.

**7.2 Claves y contraseñas con Password Pusher**

**Qué hicimos.** Un procedimiento para Data y Full Stack: las credenciales no se escriben en Slack ni en el correo; solo se comparte un enlace temporal de Password Pusher (pwpush.com). Hay una vía web (preferente) y ejemplos por PowerShell y curl.

**Decisiones.** Máximo 5 visualizaciones y caducidad de 24 h como tope; frase de paso por un canal distinto al del enlace; confirmar la recepción y borrar el mensaje; nunca guardar el secreto en repositorios ni en documentos. Se eligió por ser gratuito, rápido y sin infraestructura propia.

**Limitaciones.** Reduce el riesgo, pero no es una garantía: interviene un servicio externo, así que no se comparten credenciales críticas o de producción sin autorización. Los ejemplos de la API v1 de Password Pusher están obsoletos; se recomienda probarlos con secretos ficticios.

**7.3 Dependabot**

**Qué hicimos.** Configuración en `.github/dependabot.yml` para vigilar las dependencias (la falta de versiones fijadas y de vigilancia es el hallazgo MED-2): ecosistema pip, directorio `/api`, rama `develop`, revisión semanal los lunes a las 09:00 (hora de Madrid), con las actualizaciones de versión y de seguridad agrupadas.

**Decisiones.** Se incorpora a `develop` una vez hecho el cambio de rama predeterminada.

**Estado.** Hecho: Dependabot está activo en `develop` desde el 12 dic.

**Limitaciones.** Solo cubre `/api` y pip; otros ecosistemas o carpetas no están vigilados. Las versiones de librerías sugeridas en las fichas externas no están verificadas: hay que usar las del `pip freeze` del equipo.

**7.4 Incidente del CSV**

**Qué pasó.** El 10 dic el commit `74a759e` subió `Lista_Empresas.csv` (101 empresas, datos de una fuente pública) al repositorio público de Data. Se borró en `c76762f` (unas 3 h 27 min después), pero seguía en el historial de `develop` y de 3 ramas `feature/*`; `main` no lo contenía.

**Impacto.** Valoración **baja**: sin credenciales y sin forks. Unos 10 de los 99 correos parecen de personas (dato personal según el RGPD) y 3 son dudosos. GitHub registró 113 clones (70 únicos) sin identificar.

**Decisiones.** Sin culpables: fue un fallo de proceso. Contención: limpiar el historial con `git filter-repo` y un `push --force` coordinado, con autorización de administración y registro de quién, cuándo y por qué. El CSV real vive fuera de Git y en el repo solo hay muestras anonimizadas. Prevención con `.gitignore`.

**Estado.** Cerrado: Alejandra limpió el historial de las ramas remotas el 15 dic. En un clon nuevo ningún commit contiene archivos CSV ni Excel, salvo el CSV sintético del embudo.

**Limitaciones.** No se pueden eliminar las copias ya clonadas fuera de nuestro control. El reparto entre correos genéricos y personales es una revisión manual. Los datos de tráfico de GitHub caducan a los 14 días.

- Las copias locales del repo hechas antes de la limpieza aún tienen el CSV en su historial. **No hay que hacer `pull` en ellas**, porque se podría volver a subir el CSV. Hay que clonar de cero, crear la rama desde `develop` y copiar solo los archivos propios (sin CSV ni `.env`).

---

## 8. Aplicación web (Full Stack)

*Parte de Full Stack (Leonardo Delgado, Mariela Velasquez y Carlos Rodríguez), resumida a partir del README de su repositorio. Ahí están los detalles de instalación y la lista completa de rutas.*

**Funcionalidad.** Una aplicación web para el comercial de Hornetsecurity. Escribe el dominio de una empresa y ve si es objetivo, su probabilidad de compra, el plan recomendado, los motivos y un consejo de venta. Un mapa de calor de España enseña, por provincia, las empresas objetivo y el valor esperado, con el top 5 de cada una. Desde ahí se puede ver el listado completo con filtros (sector, plan, probabilidad), orden y páginas.

Hay login con dos roles. El **comercial** guarda empresas en *Mis leads*, les pone estado (pendiente, llamado, interesado, descartado) y notas, y exporta sus leads a CSV para Excel. La ficha avisa si otro comercial ya lleva esa empresa, para que dos personas no persigan el mismo lead. El **jefe** ve los leads de todo el equipo, estadísticas por comercial y da de alta comerciales. Está pensada también para el móvil.

**Entradas y salidas.**
- Entrada: las empresas de la API de Data (`/v1/companies`, con la clave en `X-API-Key`). Si la API no responde o no hay clave, el back usa un mock con las mismas 5.000 empresas del CSV.
- Salida: la web, más una API propia bajo `/api` con respuestas JSON (ficha, listado, provincias, login, leads y rutas del jefe).
- El back solo lee los datos de empresas en un archivo (`companies.service.js`). El resto de la aplicación no sabe si vienen de la API o del mock.

**Arquitectura y tecnología.**
- Front: React 19 y Vite, desplegado en Vercel. El mapa usa d3-geo y es-atlas, sin servicios de mapas externos.
- Back: Node 22 y Express 5, desplegado en Render, con PostgreSQL para usuarios, leads y sesiones.
- El front siempre llama a `/api` en su propia web. Vercel reenvía esas llamadas al back, así que la cookie de sesión es del mismo sitio y no hace falta abrir CORS a todo.
- Un GitHub Action (`keep-alive.yml`) llama cada 10 minutos al back y a la API de Data para que Render no los duerma. En el plan gratis se duermen tras 15 minutos y tardan unos 50 segundos en despertar.

**Ejecución.** Requiere Node 22 y un PostgreSQL. En `server/`: copiar `.env.example` a `.env`, rellenarlo, y ejecutar `npm install`, `npm run db:setup` y `npm run dev`. En `client/`: `npm install` y `npm run dev`. Las variables `DATA_API_URL` y `DATA_API_KEY` se ponen solo en el panel de Render, nunca en el repositorio. No se debe ejecutar `db:setup` contra la base de producción, porque cambia las contraseñas de la demo.

**Seguridad (criterios de Ciber).**
- Sesión en cookie `__Host-sid` con `HttpOnly`, `Secure` y `SameSite=Lax`. En la base solo se guarda el hash del identificador. Caduca a los 30 minutos sin actividad y a las 8 horas como máximo.
- Contraseñas con bcrypt, nunca en claro.
- Límite de login: 5 fallos cada 15 minutos por IP y por cuenta, y 100 peticiones por minuto en general.
- Protección CSRF (solo se aceptan cambios si el `Origin` es la propia web) y roles comprobados siempre en el back.
- Validación estricta de entradas (lo que no se espera devuelve 400), cabeceras seguras con helmet, errores sin detalles internos y CSV protegido contra inyección de fórmulas.
- Registro de eventos de seguridad sin contraseñas, cookies, tokens ni correos.
- `npm audit` en cada pull request, Dependabot y permisos mínimos en los GitHub Actions.

**Tests y CI.** Vitest, Supertest y pg-mem (una PostgreSQL en memoria) prueban la API sin abrir puertos ni instalar una base de datos. Comprueban la forma y las reglas (orden, filtros, códigos de error) y no cifras exactas, así no se rompen cuando Data actualiza los datos. Cada pull request a `develop` o `main` pasa los tests, comprueba que el front compila y revisa las dependencias.

**Decisiones tomadas.**
- Plan B con mock: la demo no depende de que la API de Data esté despierta.
- Una sola puerta de entrada a los datos de empresas, para cambiar de fuente tocando un único archivo.
- Cada empresa la lleva un solo comercial.
- Todas las pull requests a `main` las revisa Ciber.

**Limitaciones.** El mock y la API deben tener los mismos datos; si Data actualiza el CSV, hay que volver a pasar el script de conversión. En el plan gratis de Render el back puede tardar en despertar si el keep-alive falla. La base de datos gratuita de Render caduca el 13 de enero.

---

## 9. Decisiones del equipo

**Datos**
- Solo datos sintéticos: `is_synthetic = true` y dominios `.example`. Ningún dato real (empresas, webs, correos) se sube a Git.
- El `.gitignore` bloquea CSV, Excel, Parquet y la carpeta `data/`. Solo hay una excepción: el CSV sintético del embudo.
- La entrega usa el CSV v1.2 (5.000 empresas). El modelo de Alejandra (4.975 empresas) se presenta como siguiente versión (propuesta de Sheila, con el acuerdo de Patricio).

**Contrato con Full Stack**
- 16 campos más `has_security_team`.
- Empresa objetivo: correo en `m365` o `exchange_onprem`. Una empresa no objetivo no lleva plan y su valor esperado es 0.
- Lead cualificado: empresa objetivo con probabilidad de compra de 0,5 o más.
- Planes con precios ficticios (2,90 / 4,40 / 6,20 / 7,90 € por usuario y mes) hasta tener los reales del cliente.

**API**
- Flask con 3 llamadas (`/v1/health`, `/v1/companies` y `/v1/companies/{domain}`), PostgreSQL y Docker, publicada en Render.
- Sin paginación ni `/v1/provinces`.
- La segunda versión de la API está en la carpeta `mejoras/` (Alejandra): sirve las empresas de la base de datos y, si un dominio no está, usa el modelo en directo. La API de la entrega sigue siendo la de `api/` (v1.2, tabla `companies`). Está desarrollada, pero pendiente de revisión de Ciberseguridad y de implementarse en la app. Predice un dominio nuevo, pero no lo guarda en la base.
- Documentación de la API con Swagger en `/docs` (pull request nº 8, ya en `main`). Publicarla en Render es un siguiente paso.
- La clave va en la cabecera `X-API-Key`. Las claves se comparten solo con Password Pusher.

**Embudo**
- Un CSV y no una tabla de base de datos, porque el contrato no incluye el embudo.

**Repositorio y proceso**
- Cada parte tiene su `requirements.txt` con versiones fijas.
- Se trabaja en ramas `feature/...` creadas desde `develop` y se abre una pull request a `develop`. Ciber hace la review y el approve.
- Solo Ciber hace el merge a `main`.
