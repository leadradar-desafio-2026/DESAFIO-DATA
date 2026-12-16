# Backup and Restore Guide

## Objetivo

Garantizar la recuperación de la base de datos ante errores de carga, corrupción de datos o pérdidas accidentales de información mediante procesos de backup, restauración y validación.

Base de datos utilizada:

```text
data/cybersecurity.db
```

---

## Backup

### Requisitos

- La base de datos existe y contiene datos cargados mediante `script_carga_v4.py`.
- Se han ejecutado las validaciones de calidad.

### Ejecución

```bash
python back_up_bd_v4.py
```

### Validaciones automáticas

Antes de generar el backup se verifican:

- Duplicados en claves principales y tablas de catálogo.
- Campos obligatorios nulos.
- Valores fuera de rango (`purchase_probability`, `employees`, `ARR`, `Expected Value`).
- Integridad referencial entre tablas.
- Empresas sin evaluación.
- Evaluaciones sin motivos.
- Oportunidades prioritarias (`purchase_probability >= 0.80`) sin `recommended_plan`.

### Archivos generados

```text
backup/cybersecurity_YYYYMMDD_HHMMSS.db
backup/cybersecurity_YYYYMMDD_HHMMSS.sql
backup/backup_log_YYYYMMDD_HHMMSS.log
```

---

## Restauración

### Configuración previa

Actualizar en `restore_backup_v3.py` las variables:

```python
BACKUP_FILE
BACKUP_SQL
```

indicando los ficheros de backup que se desean restaurar.

### Ejecución

```bash
python restore_backup_v3.py
```

### Proceso

1. Creación automática de una copia preventiva.
2. Restauración de `cybersecurity.db`.
3. Restauración opcional desde el fichero `.sql`.
4. Validación posterior de tablas e integridad referencial.

### Resultado esperado

```text
Todas las validaciones posteriores a la restauración han sido superadas.
```

---

## Resultado de las pruebas

Se realizó una prueba completa desde una base de datos vacía:

1. Creación de tablas.
2. Carga del dataset.
3. Validación de calidad.
4. Generación de backup.
5. Restauración.
6. Verificación final.

### Resumen de incidencias

| Incidencia | Inicial | Final |
|------------|----------|--------|
| Provincia inexistente | 5000 registros | 0 |
| Recommended plan nulo | 1772 registros | 0 |
| Incidencias bloqueantes | Sí | 0 |

### Estado final

- Integridad referencial: correcta.
- Validaciones de negocio: superadas.
- Backup: completado con éxito.
- Restauración: validada.
- Recuperación de datos: correcta.