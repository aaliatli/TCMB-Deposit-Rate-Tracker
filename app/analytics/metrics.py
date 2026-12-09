from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app import config

BP = 100.0


def weekly_panel(panel: pd.DataFrame) -> pd.DataFrame:
    dep_cols = [c for c in config.DEPOSIT_KEYS if c in panel]
    dep = panel[dep_cols].dropna(how="all")
    if config.POLICY_KEY not in panel:
        return dep
    pol = panel[config.POLICY_KEY].dropna()
    aligned = pol.reindex(pol.index.union(dep.index)).ffill().reindex(dep.index)
    return dep.assign(**{config.POLICY_KEY: aligned})


def _change_bp(s: pd.Series, weeks: int) -> float | None:
    s = s.dropna()
    if len(s) <= weeks:
        return None
    return float(round((s.iloc[-1] - s.iloc[-1 - weeks]) * BP, 0))


def snapshot(w: pd.DataFrame) -> dict:
    as_of = w.index.max()
    pol = w[config.POLICY_KEY].iloc[-1] if config.POLICY_KEY in w else None
    rows = []
    for key in [k for k in config.DEPOSIT_KEYS if k in w]:
        s = w[key].dropna()
        z = weekly_change_zscore(s)
        rows.append({
            "key": key,
            "label": config.SERIES_BY_KEY[key].label,
            "rate": round(float(s.iloc[-1]), 2),
            "chg_1w_bp": _change_bp(s, 1),
            "chg_4w_bp": _change_bp(s, 4),
            "chg_13w_bp": _change_bp(s, 13),
            "spread_policy_bp": float(round((s.iloc[-1] - pol) * BP, 0)) if pol is not None else None,
            "zscore_1w": None if z is None else round(z, 2),
            "anomaly": bool(z is not None and abs(z) >= ANOMALY_Z),
        })
    return {
        "as_of": as_of.date().isoformat(),
        "policy_rate": None if pol is None else round(float(pol), 2),
        "policy_chg_4w_bp": _change_bp(w[config.POLICY_KEY], 4) if pol is not None else None,
        "rows": rows,
    }


ANOMALY_Z = 2.5
ANOMALY_WINDOW = 26


def weekly_change_zscore(s: pd.Series, window: int = ANOMALY_WINDOW) -> float | None:
    d = s.dropna().diff().dropna()
    if len(d) < window + 1:
        return None
    ref = d.iloc[-1 - window:-1]
    sd = ref.std(ddof=1)
    if not np.isfinite(sd) or sd == 0:
        return None
    return float((d.iloc[-1] - ref.mean()) / sd)


def anomalies(w: pd.DataFrame, lookback_weeks: int = 26) -> list[dict]:
    out = []
    for key in [k for k in config.DEPOSIT_KEYS if k in w]:
        s = w[key].dropna()
        for i in range(max(ANOMALY_WINDOW + 2, len(s) - lookback_weeks), len(s) + 1):
            z = weekly_change_zscore(s.iloc[:i])
            if z is not None and abs(z) >= ANOMALY_Z:
                out.append({"key": key, "label": config.SERIES_BY_KEY[key].label,
                            "date": s.index[i - 1].date().isoformat(),
                            "chg_bp": float(round((s.iloc[i - 1] - s.iloc[i - 2]) * BP, 0)),
                            "zscore": round(z, 2)})
    return sorted(out, key=lambda r: r["date"], reverse=True)


def curve(w: pd.DataFrame, lags_weeks: tuple[int, ...] = (0, 4, 13, 52)) -> list[dict]:
    out = []
    for lag in lags_weeks:
        if len(w) <= lag:
            continue
        row = w.iloc[-1 - lag]
        out.append({
            "lag_weeks": lag,
            "date": w.index[-1 - lag].date().isoformat(),
            "points": [{"key": k, "label": config.SERIES_BY_KEY[k].label,
                        "maturity_months": config.SERIES_BY_KEY[k].maturity_months,
                        "rate": None if pd.isna(row.get(k)) else round(float(row[k]), 2)}
                       for k in config.CURVE_KEYS if k in w],
        })
    return out


@dataclass
class PassThrough:
    key: str
    label: str
    beta_impact: float
    beta_cum: float
    lags: int
    half_life_weeks: int | None
    r2: float
    n_obs: int
    profile: list[float]


def pass_through(w: pd.DataFrame, lags: int = 8, window_weeks: int = 156) -> list[PassThrough]:
    if config.POLICY_KEY not in w:
        return []
    w = w.iloc[-window_weeks:]
    dp = w[config.POLICY_KEY].diff()
    X_cols = {f"l{j}": dp.shift(j) for j in range(lags + 1)}
    out = []
    for key in [k for k in config.DEPOSIT_KEYS if k in w]:
        df = pd.DataFrame({"y": w[key].diff(), **X_cols}).dropna()
        if len(df) < lags + 10:
            continue
        X = np.column_stack([np.ones(len(df)), df[list(X_cols)].to_numpy()])
        y = df["y"].to_numpy()
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ coef
        ss_tot = ((y - y.mean()) ** 2).sum()
        r2 = 1 - (resid ** 2).sum() / ss_tot if ss_tot > 0 else 0.0
        b = coef[1:]
        cum = np.cumsum(b)
        half = next((j for j, c in enumerate(cum) if abs(c) >= abs(cum[-1]) / 2), None)
        out.append(PassThrough(
            key=key, label=config.SERIES_BY_KEY[key].label,
            beta_impact=round(float(b[0]), 3), beta_cum=round(float(cum[-1]), 3),
            lags=lags, half_life_weeks=half, r2=round(float(r2), 3), n_obs=len(df),
            profile=[round(float(c), 3) for c in cum],
        ))
    return out


def history(w: pd.DataFrame, weeks: int | None = None) -> dict:
    w = w if weeks is None else w.iloc[-weeks:]
    return {
        "dates": [d.date().isoformat() for d in w.index],
        "series": {k: [None if pd.isna(v) else round(float(v), 2) for v in w[k]] for k in w.columns},
        "labels": {k: config.SERIES_BY_KEY[k].label for k in w.columns},
    }
