import numpy as np
import pandas as pd

from app import config
from app.analytics import metrics, pricing


def test_policy_aligned_without_lookahead():
    dep_idx = pd.to_datetime(["2026-01-02", "2026-01-09"])
    pol_idx = pd.to_datetime(["2026-01-01", "2026-01-08", "2026-01-10"])
    panel = pd.concat([
        pd.DataFrame({"DEP_1M": [30.0, 31.0]}, index=dep_idx),
        pd.DataFrame({"POLICY": [28.0, 29.0, 50.0]}, index=pol_idx),
    ], axis=1, sort=True)
    w = metrics.weekly_panel(panel)
    assert w["POLICY"].tolist() == [28.0, 29.0]


def test_snapshot_units(weekly):
    s = metrics.snapshot(weekly)
    row = next(r for r in s["rows"] if r["key"] == "DEP_1M")
    last, prev = weekly["DEP_1M"].iloc[-1], weekly["DEP_1M"].iloc[-2]
    assert row["chg_1w_bp"] == round((last - prev) * 100)
    assert row["spread_policy_bp"] == round((last - s["policy_rate"]) * 100)


def test_pass_through_recovers_known_beta():
    rng = np.random.default_rng(0)
    n = 300
    dp = rng.choice([0, 0, 0, 0, -1.0, -0.5, 0.5, 1.0, 2.5], size=n)
    dd = 0.6 * dp + 0.3 * np.r_[0, dp[:-1]] + rng.normal(0, 0.05, n)
    idx = pd.date_range("2020-01-03", periods=n, freq="W-FRI")
    w = pd.DataFrame({"DEP_1M": 30 + dd.cumsum(), config.POLICY_KEY: 25 + dp.cumsum()}, index=idx)
    (pt,) = metrics.pass_through(w, lags=4, window_weeks=n)
    assert abs(pt.beta_impact - 0.6) < 0.05
    assert abs(pt.beta_cum - 0.9) < 0.07
    assert pt.half_life_weeks == 0


def test_zscore_detects_shock_and_excludes_it_from_reference():
    rng = np.random.default_rng(1)
    s = pd.Series(30 + rng.normal(0, 0.1, 40).cumsum())
    assert abs(metrics.weekly_change_zscore(s)) < 3
    shocked = pd.concat([s, pd.Series([s.iloc[-1] + 3.0])], ignore_index=True)
    assert metrics.weekly_change_zscore(shocked) > 10


def test_pricing_position_and_scenario(weekly):
    snap = metrics.snapshot(weekly)
    market = {r["key"]: r["rate"] for r in snap["rows"]}
    book = {"DEP_3M": {"rate": market["DEP_3M"] + 0.5, "volume_mn": 10_000}}
    pos = pricing.position(snap, book)
    assert pos["rows"][0]["gap_bp"] == 50
    assert pos["annual_cost_vs_market_mn"] == 50.0

    pts = metrics.pass_through(weekly)
    sc = pricing.scenario(snap, book, pts, policy_shock_bp=-100, horizon_weeks=8)
    r = sc["rows"][0]
    beta = next(p for p in pts if p.key == "DEP_3M").profile[8]
    assert r["market_chg_bp"] == round(-100 * beta)
    assert r["hold_gap_bp"] == round(50 + 100 * beta)
    assert sc["policy_expected"] == round(snap["policy_rate"] - 1, 2)
