"""Tests del embudo simulado. Usan empresas inventadas creadas aqui, no datos reales."""
import numpy as np
import pandas as pd
import pytest

import generate_funnel as gf


def make_companies(n=2000, seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    p = np.round(rng.uniform(0.05, 0.95, n), 2)
    return pd.DataFrame(
        {
            "domain": [f"empresa-{i:04d}.example" for i in range(n)],
            "is_target": ["true" if i % 4 else "false" for i in range(n)],
            "purchase_probability": p,
            "arr_potential_eur": rng.integers(2000, 40000, n),
        }
    )


@pytest.fixture(scope="module")
def targets(tmp_path_factory):
    path = tmp_path_factory.mktemp("d") / "companies.csv"
    make_companies().to_csv(path, index=False)
    return gf.load_targets(str(path))


@pytest.fixture(scope="module")
def funnel(targets):
    return gf.simulate(targets, seed=42)


def test_only_targets_enter(targets):
    assert targets["is_target"].all()
    assert len(targets) == 1500


def test_same_seed_same_output(targets):
    a = gf.simulate(targets, seed=7)
    b = gf.simulate(targets, seed=7)
    pd.testing.assert_frame_equal(a, b)


def test_different_seed_changes_output(targets):
    a = gf.simulate(targets, seed=1)
    b = gf.simulate(targets, seed=2)
    assert not a.equals(b)


def test_one_row_per_domain_and_all_are_targets(funnel, targets):
    assert funnel["domain"].is_unique
    assert set(funnel["domain"]) <= set(targets["domain"])


def test_columns_and_synthetic_flag(funnel):
    assert list(funnel.columns) == gf.OUTPUT_COLUMNS
    assert funnel["is_synthetic"].all()
    assert set(funnel["stage"]) <= set(gf.STAGES)


def test_stage_matches_dates(funnel):
    for r in funnel.itertuples():
        if r.stage == "contacted":
            assert pd.isna(r.meeting_on) and pd.isna(r.closed_on)
        if r.stage == "meeting":
            assert pd.notna(r.meeting_on) and pd.isna(r.opportunity_on)
        if r.stage == "opportunity":
            assert pd.notna(r.opportunity_on) and pd.isna(r.closed_on)
        if r.stage in ("won", "lost"):
            assert pd.notna(r.opportunity_on) and pd.notna(r.closed_on)


def test_dates_are_in_order_and_not_in_the_future(funnel):
    for col in ("contacted_on", "meeting_on", "opportunity_on", "closed_on"):
        funnel[col] = pd.to_datetime(funnel[col])
    cutoff = pd.Timestamp(gf.CUTOFF)
    for col in ("contacted_on", "meeting_on", "opportunity_on", "closed_on"):
        assert (funnel[col].dropna() <= cutoff).all()
    m = funnel.dropna(subset=["meeting_on"])
    assert (m["meeting_on"] >= m["contacted_on"]).all()
    o = funnel.dropna(subset=["opportunity_on"])
    assert (o["opportunity_on"] >= o["meeting_on"]).all()
    c = funnel.dropna(subset=["closed_on"])
    assert (c["closed_on"] >= c["opportunity_on"]).all()


def test_amount_only_for_won_and_whole_euros(funnel):
    assert funnel.loc[funnel["stage"] != "won", "amount_eur"].isna().all()
    won = funnel[funnel["stage"] == "won"]
    assert len(won) > 0
    assert won["amount_eur"].notna().all() and (won["amount_eur"] > 0).all()


def test_sales_cycle_is_closing_minus_contact(funnel):
    closed = funnel[funnel["stage"].isin(["won", "lost"])]
    expected = (pd.to_datetime(closed["closed_on"]) - pd.to_datetime(closed["contacted_on"])).dt.days
    assert (closed["sales_cycle_days"].astype(int) == expected).all()
    assert funnel.loc[~funnel["stage"].isin(["won", "lost"]), "sales_cycle_days"].isna().all()


def test_funnel_narrows_at_each_step(funnel):
    k = gf.kpis(funnel)
    assert k["leads_contactados"] >= k["reuniones"] >= k["oportunidades"] >= k["ganadas"]
    assert k["ganadas"] + k["perdidas"] + k["abiertas"] == k["oportunidades"]


def test_higher_probability_converts_more(targets):
    f = gf.simulate(targets, seed=3).merge(targets[["domain", "purchase_probability"]], on="domain")
    high = f[f["purchase_probability"] >= 0.5]
    low = f[f["purchase_probability"] < 0.5]
    rate = lambda d: d["meeting_on"].notna().mean()  # noqa: E731
    assert rate(high) > rate(low)


def test_missing_column_is_refused(tmp_path):
    bad = make_companies(10).drop(columns=["arr_potential_eur"])
    path = tmp_path / "bad.csv"
    bad.to_csv(path, index=False)
    with pytest.raises(ValueError, match="Faltan columnas"):
        gf.load_targets(str(path))


def test_probability_out_of_range_is_refused(tmp_path):
    bad = make_companies(10)
    bad.loc[0, "purchase_probability"] = 1.4
    path = tmp_path / "bad.csv"
    bad.to_csv(path, index=False)
    with pytest.raises(ValueError, match="entre 0 y 1"):
        gf.load_targets(str(path))


def test_duplicate_domain_is_refused(tmp_path):
    bad = make_companies(10)
    bad.loc[1, "domain"] = bad.loc[0, "domain"]
    path = tmp_path / "bad.csv"
    bad.to_csv(path, index=False)
    with pytest.raises(ValueError, match="duplicados"):
        gf.load_targets(str(path))
