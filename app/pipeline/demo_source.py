from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from app import config

POLICY_PATH = [
    ("2023-01-01", 9.0), ("2023-06-23", 15.0), ("2023-07-21", 17.5), ("2023-08-25", 25.0),
    ("2023-09-22", 30.0), ("2023-10-27", 35.0), ("2023-11-24", 40.0), ("2023-12-22", 42.5),
    ("2024-01-26", 45.0), ("2024-03-22", 50.0), ("2024-12-27", 47.5), ("2025-01-24", 45.0),
    ("2025-03-07", 42.5), ("2025-04-18", 46.0), ("2025-07-25", 43.0), ("2025-09-12", 40.5),
    ("2025-10-24", 39.5), ("2025-12-12", 38.0), ("2026-01-23", 37.0), ("2026-03-13", 35.5),
    ("2026-04-24", 34.0), ("2026-06-12", 32.5), ("2026-07-24", 31.0), ("2026-09-11", 30.0),
    ("2026-10-23", 29.0), ("2026-12-04", 28.0),
]

DEPOSIT_DYNAMICS = {
    "DEP_1M": (1.8, 0.45, 0.25),
    "DEP_3M": (3.2, 0.35, 0.22),
    "DEP_6M": (1.0, 0.22, 0.30),
    "DEP_12M": (-1.5, 0.15, 0.35),
    "DEP_12P": (-3.0, 0.10, 0.40),
}
TOTAL_WEIGHTS = {"DEP_1M": 0.30, "DEP_3M": 0.50, "DEP_6M": 0.12, "DEP_12M": 0.05, "DEP_12P": 0.03}


def _policy_series(idx: pd.DatetimeIndex) -> pd.Series:
    steps = pd.Series({pd.Timestamp(d): v for d, v in POLICY_PATH}).sort_index()
    return steps.reindex(steps.index.union(idx)).ffill().reindex(idx)


def generate(start: date, end: date, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    sim_start = pd.Timestamp("2023-01-06")
    weeks = pd.date_range(sim_start, pd.Timestamp(end), freq="W-FRI")
    days = pd.bdate_range(sim_start, pd.Timestamp(end))

    pol_d = _policy_series(days)
    pol_w = _policy_series(weeks)

    out = {"POLICY": pol_d}
    for key, (premium, speed, noise) in DEPOSIT_DYNAMICS.items():
        r = np.empty(len(weeks))
        r[0] = pol_w.iloc[0] + premium + 6.0
        shocks = rng.normal(0, noise, len(weeks))
        for t in range(1, len(weeks)):
            target = pol_w.iloc[t] + premium
            r[t] = r[t - 1] + speed * (target - r[t - 1]) + shocks[t]
        out[key] = pd.Series(np.round(r, 2), index=weeks)
    out["DEP_TOT"] = sum(out[k] * w for k, w in TOTAL_WEIGHTS.items()).round(2)

    frames = [
        pd.DataFrame({"series_key": k, "obs_date": s.index, "value": s.values})
        for k, s in out.items()
    ]
    df = pd.concat(frames, ignore_index=True)
    mask = (df["obs_date"] >= pd.Timestamp(start)) & (df["obs_date"] <= pd.Timestamp(end))
    return df.loc[mask].reset_index(drop=True)
