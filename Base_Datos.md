# Desarrollo de la Base de Datos

Se diseñó e implementó una base de datos relacional orientada a la identificación de oportunidades comerciales de ciberseguridad para empresas. El proceso incluyó el modelado conceptual, lógico y relacional, la creación de las tablas, la carga de datos, la ejecución de consultas de análisis y validación, así como los procedimientos de backup y restauración.

En primer lugar, se desarrolló el **modelo conceptual**, identificando las principales entidades del dominio de negocio: `company`, `evaluation`, `reason`, `province`, `sector`, `mail_provider`, `competitor`, `segment` y `plan`, junto con sus relaciones. Posteriormente se elaboró el **diagrama Entidad-Relación (ER)** y el **modelo lógico relacional**, definiendo claves primarias, claves foráneas, cardinalidades y restricciones de integridad. Los diagramas correspondientes se incluyen en el documento adjunto **Diagramas_Conceptual_Logico_ER.pdf**.

A partir del modelo lógico se desarrollaron los scripts SQL de creación de la base de datos y las tablas, normalizados en tercera forma normal (3FN), así como los scripts de carga de datos procedentes del dataset sintético `empresas.csv`.

Además, se implementó un conjunto de consultas para validar la calidad de los datos, detectar inconsistencias, analizar distribuciones y obtener información comercial relevante. Estas consultas permitieron identificar incidencias durante las pruebas y verificar posteriormente su corrección.

Finalmente, se desarrollaron los procesos de **backup** y **restauración**, incorporando validaciones previas y posteriores para garantizar la integridad de la información. Tras realizar pruebas completas desde una base de datos vacía, se validó satisfactoriamente el ciclo completo de creación, carga, consulta, backup y recuperación.

Las incidencias detectadas durante la ejecución del proyecto, las distintas versiones desarrolladas (v1 a v4), las mejoras implementadas y los resultados de las validaciones se documentan en el informe complementario **Data_Quality_Report_v4.md**, donde se detallan los errores encontrados, las acciones correctivas aplicadas y la validación final del sistema.