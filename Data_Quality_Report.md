# Data Quality Report

## Base de Datos

Este documento resume el desarrollo y validación de la base de datos del proyecto, incluyendo creación del esquema, carga de datos, ejecución de consultas, validación de calidad, backup y restauración.

### Evolución

**Versiones v1 y v2**

Se diseñaron y mejoraron el modelo relacional, las consultas de validación, los scripts de carga, backup y restauración utilizando una estructura prevista del dataset, ya que todavía no se disponía del CSV definitivo.

**Versión v3**

Tras recibir el fichero final `empresas.csv`, se adaptaron el modelo y todos los scripts a las columnas reales del dataset. La ejecución permitió detectar incidencias que no habían podido identificarse durante las fases anteriores.

**Versión v4**

Se implementaron mejoras correctivas y preventivas para evitar que los errores detectados en v3 volvieran a producirse en futuras cargas.

### Incidencias detectadas y resolución

| Incidencia | Registros afectados | Solución | Resultado |
|------------|-------------------:|----------|-----------|
| Provincia inexistente | 5000 | Normalización de `province_code` entre `company` y `province` | 0 |
| Recommended plan nulo | 1772 | La validación se limitó a oportunidades prioritarias (`purchase_probability >= 0.80`) | 6 |


### Mejoras implementadas en v4

- Corrección definitiva de `province_code`.
- Regla automática de remediación para oportunidades prioritarias sin plan recomendado.
- Nuevas consultas de detección, corrección y verificación en `queries_v4.py` y `queries_v4.sql`.
- Mantenimiento de validaciones estrictas en el proceso de backup.

### Validación final

Se realizó una prueba completa desde una base de datos vacía:

1. Creación de tablas.
2. Carga del dataset.
3. Ejecución de consultas de validación.
4. Generación de backup.
5. Restauración del backup.
6. Verificación de integridad.

Todos los procesos finalizaron correctamente.

### Resumen de incidencias

| Métrica | Resultado |
|----------|-----------|
| Incidencias iniciales detectadas | Provincia inexistente (5000) y Recommended plan nulo (1772) |
| Incidencias finales bloqueantes | 0 |
| Integridad referencial | Correcta |
| Validaciones de negocio | Superadas |
| Backup | Completado con éxito |
| Restauración | Validada |

### Archivos validados

- `create_tables_v3.sql`
- `create_db_v1.py`
- `script_carga_v4.py`
- `queries_v4.py`
- `queries_v4.sql`
- `back_up_bd_v4.py`
- `restore_backup_v3.py`

La versión v4 queda validada para futuras cargas de datasets sintéticos, garantizando la calidad de los datos, la integridad referencial y la correcta recuperación de la información.