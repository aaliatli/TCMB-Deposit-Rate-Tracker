from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

import pandas as pd

from app import config

VALID_RANGE = (0.0, 150.0)
JUMP_THRESHOLD_PP = 5.0
STALE_DAYS = {"deposit": 14, "policy": 7}


@dataclass
class Issue:
    level: str
    check: str
    series_key: str | None
    detail: str


@dataclass
class QualityReport:
    rows_in: int = 0
    rows_ok: int = 0
    issues: list[Issue] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.rows_ok == 0:
            return "failed"
        return "warning" if self.issues else "ok"

    def add(self, level: str, check: str, key: str | None, detail: str) -> None:
        self.issues.append(Issue(level, check, key, detail))

    def to_dict(self) -> dict:
        return {"rows_in": self.rows_in, "rows_ok": self.rows_ok, "status": self.status,
                "errors": sum(i.level == "error" for i in self.issues),
                "warnings": sum(i.level == "warning" for i in self.issues),
                "issues": [asdict(i) for i in self.issues]}


def validate(df: pd.DataFrame, *, as_of: date) -> tuple[pd.DataFrame, QualityReport]:
    rep = QualityReport(rows_in=len(df))
    if df.empty:
        rep.add("error", "empty", None, "Kaynaktan hiç satır gelmedi.")
        return df, rep

    df = df.copy()
    df["obs_date"] = pd.to_datetime(df["obs_date"])
    keep = pd.Series(True, index=df.index)

    unknown = ~df["series_key"].isin(config.SERIES_BY_KEY)
    for k in df.loc[unknown, "series_key"].unique():
        rep.add("error", "unknown_series", k, "Yapılandırmada olmayan seri reddedildi.")
    keep &= ~unknown

    bad = df["value"].isna() | ~df["value"].between(*VALID_RANGE)
    for r in df.loc[bad & keep].itertuples():
        rep.add("error", "out_of_range", r.series_key, f"{r.obs_date.date()} değeri {r.value} geçersiz.")
    keep &= ~bad

    future = df["obs_date"] > pd.Timestamp(as_of)
    for k, g in df.loc[future & keep].groupby("series_key"):
        rep.add("error", "future_date", k, f"{len(g)} gözlem bugünden ileri tarihli (ilk: {g['obs_date'].min().date()}).")
    keep &= ~future

    dup = df.duplicated(["series_key", "obs_date"], keep="last")
    if dup.any():
        rep.add("warning", "duplicate", None, f"{int(dup.sum())} tekrarlı satır ayıklandı.")
    keep &= ~dup

    clean = df.loc[keep].sort_values(["series_key", "obs_date"]).reset_index(drop=True)

    for s in config.SERIES:
        if s.key not in set(clean["series_key"]):
            rep.add("warning", "missing_series", s.key, "Bu çalışmada seri için veri gelmedi.")

    for key, g in clean.groupby("series_key"):
        kind = config.SERIES_BY_KEY[key].kind
        lag = (pd.Timestamp(as_of) - g["obs_date"].max()).days
        if lag > STALE_DAYS[kind]:
            rep.add("warning", "stale", key, f"Son gözlem {lag} gün önce ({g['obs_date'].max().date()}).")
        if kind == "deposit":
            gaps = g["obs_date"].diff().dt.days
            n_gap = int((gaps > 10).sum())
            if n_gap:
                rep.add("warning", "gap", key, f"{n_gap} yerde 1 haftadan uzun boşluk var.")
            jumps = g.loc[g["value"].diff().abs() > JUMP_THRESHOLD_PP]
            for r in jumps.itertuples():
                rep.add("warning", "jump", key,
                        f"{r.obs_date.date()} tarihinde {JUMP_THRESHOLD_PP} puandan büyük haftalık değişim.")

    rep.rows_ok = len(clean)
    return clean, rep
