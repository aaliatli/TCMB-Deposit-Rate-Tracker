from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read_dotenv() -> dict[str, str]:
    env = ROOT / ".env"
    if not env.exists():
        return {}
    out = {}
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if v.strip():
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _load_dotenv() -> None:
    for k, v in _read_dotenv().items():
        os.environ.setdefault(k, v)


_load_dotenv()


def evds_api_key() -> str:
    return _read_dotenv().get("EVDS_API_KEY") or os.environ.get("EVDS_API_KEY", "")

DB_PATH = Path(os.environ.get("DB_PATH", ROOT / "data" / "mevduat.db"))
if not DB_PATH.is_absolute():
    DB_PATH = ROOT / DB_PATH

EVDS_BASE_URL = os.environ.get("EVDS_BASE_URL", "https://evds3.tcmb.gov.tr/igmevdsms-dis/")
EVDS_API_KEY = evds_api_key()
COMMENTARY_MODE = os.environ.get("COMMENTARY_MODE", "llm")
LLM_MODEL = os.environ.get("LLM_MODEL", "claude-opus-5-5")


@dataclass(frozen=True)
class Series:
    key: str
    evds_code: str
    label: str
    kind: str
    maturity_months: float | None = None


SERIES: tuple[Series, ...] = (
    Series("DEP_1M", "TP.TRY.MT01", "1 Aya Kadar", "deposit", 1),
    Series("DEP_3M", "TP.TRY.MT02", "3 Aya Kadar", "deposit", 3),
    Series("DEP_6M", "TP.TRY.MT03", "6 Aya Kadar", "deposit", 6),
    Series("DEP_12M", "TP.TRY.MT04", "1 Yıla Kadar", "deposit", 12),
    Series("DEP_12P", "TP.TRY.MT05", "1 Yıl ve Üzeri", "deposit", 18),
    Series("DEP_TOT", "TP.TRY.MT06", "Toplam", "deposit", None),
    Series("POLICY", "TP.APIFON4", "TCMB Ağırlıklı Ort. Fonlama Maliyeti", "policy", None),
)

SERIES_BY_KEY = {s.key: s for s in SERIES}
DEPOSIT_KEYS = [s.key for s in SERIES if s.kind == "deposit"]
CURVE_KEYS = [s.key for s in SERIES if s.kind == "deposit" and s.maturity_months is not None]
POLICY_KEY = "POLICY"
