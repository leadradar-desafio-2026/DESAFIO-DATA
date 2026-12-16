# Embudo comercial simulado

Media página de Arman (bloque "embudo") para la documentación de Data.

## Funcionalidad
Simula lo que pasa **después** de la llamada comercial: lead → reunión → oportunidad → ganada o perdida, con el importe y las fechas de cada etapa. Con él se calculan los indicadores del manager (KPIs v0.2, apartado 3): conversión de lead a reunión, de reunión a oportunidad, ganadas y perdidas con su importe, y ciclo de venta. **Son datos inventados**: no tenemos historial de ventas y el cliente no ha medido qué empresas convierten.

## Entradas y salidas
- **Entrada:** el CSV final de empresas (contrato LeadRadar). Solo usa las empresas objetivo (`is_target` = true) y sus columnas `domain`, `purchase_probability` y `arr_potential_eur`.
- **Salida:** `data/embudo_sintetico.csv`, una fila por lead contactado: `domain`, `stage` (`contacted`, `meeting`, `opportunity`, `won`, `lost`), `contacted_on`, `meeting_on`, `opportunity_on`, `closed_on`, `amount_eur` (solo si está ganada), `sales_cycle_days` y `is_synthetic` (siempre `true`).
- Un lead cuya reunión o cierre caería después de la fecha de corte (14 dic 2026) sigue en su etapa anterior: está "abierto".

## Ejecución
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python generate_funnel.py --companies <empresas.csv> --out data/embudo_sintetico.csv --seed 42
pytest
```
Misma entrada y misma semilla dan siempre el mismo resultado. El script escribe los indicadores en pantalla.

## Decisiones tomadas
- **CSV, no base de datos** (Patricio, 15 dic): el contrato de la API no tiene embudo. Si Full Stack lo necesita en el dashboard, se revisa.
- A mayor `purchase_probability`, más posibilidades de contacto, reunión, oportunidad y cierre ganado, para que el embudo cuadre con el modelo.
- Lead cualificado = objetivo con probabilidad ≥ 0,5 (acordado con Full Stack y el cliente).
- El importe ganado parte del ARR potencial, con una negociación de −10 % a +5 %.
- Todas las tasas y plazos están juntos en `ASSUMPTIONS` (`generate_funnel.py`) para cambiarlos en un solo sitio.

## Limitaciones
- **Las tasas son supuestos, no datos reales.** Sirven para enseñar el dashboard, no para sacar conclusiones de ventas.
- Con las probabilidades del CSV actual (media 0,21) solo 135 empresas llegan a 0,5, así que salen pocas ventas ganadas (unas 10 de 1.519 leads contactados). Si cambia el modelo, cambia el embudo.
- No distingue sector ni provincia en la conversión. El cliente dijo que no tiene medido qué sector funciona mejor.
- Hay que decidir con el cliente cuándo una reunión pasa a ser oportunidad (KPI 3.2). Aquí se usa una tasa fija.
