from __future__ import annotations

from app import config
from app.analytics.metrics import BP, PassThrough

DEMO_BOOK = {
    "DEP_1M": (-50, 18_000),
    "DEP_3M": (25, 42_000),
    "DEP_6M": (-75, 9_000),
    "DEP_12M": (40, 4_000),
    "DEP_12P": (0, 2_000),
}


def position(snapshot: dict, book: dict[str, dict]) -> dict:
    market = {r["key"]: r["rate"] for r in snapshot["rows"]}
    rows, tot_v, bank_cost, mkt_cost = [], 0.0, 0.0, 0.0
    for key in config.CURVE_KEYS:
        if key not in book or key not in market:
            continue
        b, v, m = book[key]["rate"], book[key]["volume_mn"], market[key]
        gap = b - m
        rows.append({
            "key": key, "label": config.SERIES_BY_KEY[key].label,
            "bank_rate": round(b, 2), "market_rate": round(m, 2), "volume_mn": v,
            "gap_bp": round(gap * BP, 0),
            "annual_cost_vs_market_mn": round(v * gap / 100, 1),
        })
        tot_v += v
        bank_cost += v * b
        mkt_cost += v * m
    return {
        "rows": rows,
        "total_volume_mn": tot_v,
        "bank_wavg_rate": round(bank_cost / tot_v, 2) if tot_v else None,
        "market_wavg_rate_same_mix": round(mkt_cost / tot_v, 2) if tot_v else None,
        "annual_cost_vs_market_mn": round(sum(r["annual_cost_vs_market_mn"] for r in rows), 1),
    }


def scenario(snapshot: dict, book: dict[str, dict], pts: list[PassThrough],
             policy_shock_bp: float, horizon_weeks: int) -> dict:
    beta = {p.key: p.profile[min(horizon_weeks, len(p.profile) - 1)] for p in pts}
    market = {r["key"]: r["rate"] for r in snapshot["rows"]}
    rows = []
    for key in config.CURVE_KEYS:
        if key not in book or key not in market or key not in beta:
            continue
        b, v, m = book[key]["rate"], book[key]["volume_mn"], market[key]
        d_mkt = beta[key] * policy_shock_bp / BP
        m_new = m + d_mkt
        rows.append({
            "key": key, "label": config.SERIES_BY_KEY[key].label,
            "pass_through": round(beta[key], 3),
            "market_now": round(m, 2), "market_expected": round(m_new, 2),
            "market_chg_bp": round(d_mkt * BP, 0),
            "hold_gap_bp": round((b - m_new) * BP, 0),
            "follow_rate": round(b + d_mkt, 2),
            "follow_annual_cost_chg_mn": round(v * d_mkt / 100, 1),
        })
    return {
        "policy_shock_bp": policy_shock_bp,
        "horizon_weeks": horizon_weeks,
        "policy_expected": None if snapshot["policy_rate"] is None
        else round(snapshot["policy_rate"] + policy_shock_bp / BP, 2),
        "rows": rows,
        "follow_total_annual_cost_chg_mn": round(sum(r["follow_annual_cost_chg_mn"] for r in rows), 1),
    }
