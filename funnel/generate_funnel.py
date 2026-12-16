"""Embudo comercial SIMULADO: lead -> reunion -> oportunidad -> ganada o perdida.

Lee el CSV de empresas (contrato LeadRadar), se queda con las empresas objetivo
(`is_target` = true) y simula que ha pasado con cada lead que el comercial ha llamado.
TODOS los datos de salida son inventados (`is_synthetic` = true). No hay historial
de ventas real: las tasas de conversion son SUPUESTOS (ver ASSUMPTIONS).

Uso:
    python generate_funnel.py --companies empresas.csv --out data/embudo_sintetico.csv --seed 42

Mismo CSV de entrada + misma semilla = mismo CSV de salida.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------------------
# SUPUESTOS (no son datos reales: el cliente dijo que no tiene medido que empresas convierten)
# Todas las tasas dependen de purchase_probability (p) para que el embudo cuadre con el modelo.
# --------------------------------------------------------------------------------------
ASSUMPTIONS = {
    # probabilidad de que un lead objetivo haya sido llamado (cold calling)
    "contact_rate_qualified": 0.90,  # leads cualificados: purchase_probability >= QUALIFIED_THRESHOLD
    "contact_rate_other": 0.45,  # resto de empresas objetivo
    # tasas por etapa = base + slope * purchase_probability
    "meeting": (0.12, 0.30),  # lead -> reunion
    "opportunity": (0.35, 0.40),  # reunion -> oportunidad (interes real y seguimiento)
    "won": (0.25, 0.45),  # oportunidad -> ganada (si no, perdida)
    # dias entre etapas (minimo, maximo)
    "days_to_meeting": (3, 21),
    "days_to_opportunity": (2, 14),
    "days_to_close": (15, 90),
    # el importe ganado es el ARR potencial, con una negociacion de -10 % a +5 %
    "amount_factor": (0.90, 1.05),
}
QUALIFIED_THRESHOLD = 0.5  # acordado con Full Stack y el cliente (KPIs v0.2)
WINDOW_START = date(2026, 9, 1)  # primeras llamadas simuladas
CUTOFF = date(2026, 12, 14)  # "hoy" de la simulacion: lo que cierra despues sigue abierto

REQUIRED_COLUMNS = ["domain", "is_target", "purchase_probability", "arr_potential_eur"]
STAGES = ["contacted", "meeting", "opportunity", "won", "lost"]
OUTPUT_COLUMNS = [
    "domain",
    "stage",
    "contacted_on",
    "meeting_on",
    "opportunity_on",
    "closed_on",
    "amount_eur",
    "sales_cycle_days",
    "is_synthetic",
]


def load_targets(path: str) -> pd.DataFrame:
    """Lee el CSV de empresas, comprueba las columnas y devuelve solo las objetivo."""
    df = pd.read_csv(path, dtype={"domain": str})
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas en {path}: {missing}")
    df["is_target"] = df["is_target"].astype(str).str.lower().eq("true")
    p = df["purchase_probability"]
    if p.isna().any() or ((p < 0) | (p > 1)).any():
        raise ValueError("purchase_probability debe estar entre 0 y 1 y no tener vacios")
    if df["domain"].duplicated().any():
        raise ValueError("Hay dominios duplicados en el CSV de empresas")
    targets = df[df["is_target"]].copy()
    return targets.sort_values("domain").reset_index(drop=True)


def _rate(base_slope: tuple[float, float], p: np.ndarray) -> np.ndarray:
    base, slope = base_slope
    return np.clip(base + slope * p, 0.0, 1.0)


def simulate(targets: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """Devuelve una fila por lead llamado, con su etapa final, fechas e importe."""
    rng = np.random.default_rng(seed)
    n = len(targets)
    p = targets["purchase_probability"].to_numpy(dtype=float)
    arr = targets["arr_potential_eur"].to_numpy(dtype=float)

    # Se sortean todos los numeros aleatorios de golpe y en orden fijo: asi el resultado
    # no depende de que filas pasen cada filtro y la semilla es estable.
    u_contact, u_meeting, u_opp, u_won = (rng.random(n) for _ in range(4))
    d_start = rng.integers(0, (CUTOFF - WINDOW_START).days + 1, n)
    d_meeting = rng.integers(*_inclusive(ASSUMPTIONS["days_to_meeting"]), n)
    d_opp = rng.integers(*_inclusive(ASSUMPTIONS["days_to_opportunity"]), n)
    d_close = rng.integers(*_inclusive(ASSUMPTIONS["days_to_close"]), n)
    factor = rng.uniform(*ASSUMPTIONS["amount_factor"], n)

    contact_rate = np.where(
        p >= QUALIFIED_THRESHOLD,
        ASSUMPTIONS["contact_rate_qualified"],
        ASSUMPTIONS["contact_rate_other"],
    )
    contacted = u_contact < contact_rate
    meeting = contacted & (u_meeting < _rate(ASSUMPTIONS["meeting"], p))
    opportunity = meeting & (u_opp < _rate(ASSUMPTIONS["opportunity"], p))
    wins = opportunity & (u_won < _rate(ASSUMPTIONS["won"], p))

    rows = []
    for i in np.flatnonzero(contacted):
        contacted_on = WINDOW_START + timedelta(days=int(d_start[i]))
        stage = "contacted"
        meeting_on = opportunity_on = closed_on = None
        amount = None
        if meeting[i]:
            meeting_on = contacted_on + timedelta(days=int(d_meeting[i]))
            stage = "meeting"
        if opportunity[i]:
            opportunity_on = meeting_on + timedelta(days=int(d_opp[i]))
            stage = "opportunity"
            close_date = opportunity_on + timedelta(days=int(d_close[i]))
            if close_date <= CUTOFF:  # si cierra despues de "hoy", sigue abierta
                closed_on = close_date
                stage = "won" if wins[i] else "lost"
                if wins[i]:
                    amount = int(round(arr[i] * factor[i]))
        # Una reunion o una oportunidad con fecha futura tampoco ha pasado todavia.
        if meeting_on is not None and meeting_on > CUTOFF:
            meeting_on, opportunity_on, closed_on, amount, stage = None, None, None, None, "contacted"
        elif opportunity_on is not None and opportunity_on > CUTOFF:
            opportunity_on, closed_on, amount, stage = None, None, None, "meeting"
        rows.append(
            {
                "domain": targets.at[i, "domain"],
                "stage": stage,
                "contacted_on": contacted_on,
                "meeting_on": meeting_on,
                "opportunity_on": opportunity_on,
                "closed_on": closed_on,
                "amount_eur": amount,
                "sales_cycle_days": (closed_on - contacted_on).days if closed_on else None,
                "is_synthetic": True,
            }
        )
    out = pd.DataFrame(rows, columns=OUTPUT_COLUMNS)
    out["amount_eur"] = out["amount_eur"].astype("Int64")
    out["sales_cycle_days"] = out["sales_cycle_days"].astype("Int64")
    return out.sort_values("domain").reset_index(drop=True)


def _inclusive(pair: tuple[int, int]) -> tuple[int, int]:
    """numpy excluye el limite alto: lo hacemos inclusivo."""
    return pair[0], pair[1] + 1


def kpis(funnel: pd.DataFrame) -> dict:
    """Indicadores 3.1 a 3.4 de KPIs v0.2, calculados sobre el embudo simulado."""
    contacted = len(funnel)
    meetings = int(funnel["meeting_on"].notna().sum())
    opportunities = int(funnel["opportunity_on"].notna().sum())
    won = int((funnel["stage"] == "won").sum())
    lost = int((funnel["stage"] == "lost").sum())
    cycle = funnel["sales_cycle_days"].dropna().astype(float)

    def pct(a: int, b: int) -> float | None:
        return round(100 * a / b, 1) if b else None

    return {
        "leads_contactados": contacted,
        "reuniones": meetings,
        "oportunidades": opportunities,
        "ganadas": won,
        "perdidas": lost,
        "abiertas": opportunities - won - lost,
        "3.1_lead_a_reunion_%": pct(meetings, contacted),
        "3.2_reunion_a_oportunidad_%": pct(opportunities, meetings),
        "3.3_ganadas_sobre_cerradas_%": pct(won, won + lost),
        "3.3_importe_ganado_eur": int(funnel["amount_eur"].sum()),
        "3.4_ciclo_medio_dias": round(float(cycle.mean()), 1) if len(cycle) else None,
        "3.4_ciclo_mediana_dias": float(cycle.median()) if len(cycle) else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--companies", required=True, help="CSV de empresas (contrato LeadRadar)")
    ap.add_argument("--out", default="data/embudo_sintetico.csv", help="CSV de salida (dataset sintetico y de prueba)")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args(argv)

    targets = load_targets(args.companies)
    funnel = simulate(targets, seed=args.seed)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    funnel.to_csv(args.out, index=False)
    print(f"{len(targets)} empresas objetivo -> {len(funnel)} leads contactados -> {args.out}")
    for k, v in kpis(funnel).items():
        print(f"  {k}: {v}")
    print("DATOS SIMULADOS: las tasas son supuestos, no historial real de ventas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
