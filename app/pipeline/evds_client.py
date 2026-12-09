from __future__ import annotations

import time
from datetime import date

import pandas as pd
import requests

from app import config


class EvdsError(RuntimeError):
    pass


def _fmt(d: date) -> str:
    return d.strftime("%d-%m-%Y")


def _parse_date(s: str) -> pd.Timestamp | None:
    s = str(s).strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%Y-%m"):
        try:
            return pd.to_datetime(s, format=fmt)
        except ValueError:
            continue
    return None


def parse_items(items: list[dict], code_to_key: dict[str, str]) -> pd.DataFrame:
    rows = []
    for it in items:
        ts = _parse_date(it.get("Tarih", ""))
        if ts is None:
            continue
        for code, key in code_to_key.items():
            raw = it.get(code.replace(".", "_"))
            if raw in (None, "", "null"):
                continue
            try:
                val = float(str(raw).replace(",", "."))
            except ValueError:
                continue
            rows.append((key, ts, val))
    return pd.DataFrame(rows, columns=["series_key", "obs_date", "value"])


def fetch(start: date, end: date, *, api_key: str | None = None,
          series: tuple[config.Series, ...] = config.SERIES,
          retries: int = 3, timeout: float = 30.0,
          session: requests.Session | None = None) -> pd.DataFrame:
    key = api_key or config.evds_api_key()
    if not key:
        raise EvdsError("EVDS_API_KEY tanımlı değil. .env dosyasına ekleyin ya da --source demo kullanın.")
    sess = session or requests.Session()
    groups: dict[str, list[config.Series]] = {}
    for s in series:
        groups.setdefault(s.kind, []).append(s)
    frames = [_fetch_group(start, end, grp, key, sess, retries, timeout) for grp in groups.values()]
    return pd.concat(frames, ignore_index=True)


def _fetch_group(start: date, end: date, series: list[config.Series], key: str,
                 sess, retries: int, timeout: float) -> pd.DataFrame:
    code_to_key = {s.evds_code: s.key for s in series}
    url = (f"{config.EVDS_BASE_URL}series={'-'.join(code_to_key)}"
           f"&startDate={_fmt(start)}&endDate={_fmt(end)}&type=json")

    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = sess.get(url, headers={"key": key}, timeout=timeout)
            if resp.status_code in (401, 403):
                raise EvdsError(f"EVDS yetkilendirme hatası ({resp.status_code}). API anahtarını kontrol edin.")
            resp.raise_for_status()
            payload = resp.json()
            if "items" not in payload:
                raise EvdsError(f"Beklenmeyen EVDS yanıtı: {str(payload)[:200]}")
            return parse_items(payload["items"], code_to_key)
        except EvdsError:
            raise
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            time.sleep(2 ** attempt)
    raise EvdsError(f"EVDS'e {retries} denemede ulaşılamadı: {last_exc}")
