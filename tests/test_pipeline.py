from datetime import date

import pandas as pd
import pytest

from app import db
from app.pipeline import evds_client, ingest, quality


def _df(rows):
    return pd.DataFrame(rows, columns=["series_key", "obs_date", "value"])


def test_quality_rejects_bad_rows_and_flags_warnings():
    df = _df([
        ("DEP_1M", "2026-11-27", 30.0),
        ("DEP_1M", "2026-12-04", 30.5),
        ("DEP_1M", "2026-12-04", 30.6),
        ("DEP_3M", "2026-12-04", -1.0),
        ("FOO", "2026-12-04", 10.0),
        ("DEP_6M", "2026-11-27", 30.0),
        ("DEP_6M", "2026-12-04", 37.0),
    ])
    clean, rep = quality.validate(df, as_of=date(2026, 12, 5))
    checks = {(i.level, i.check) for i in rep.issues}
    assert ("error", "out_of_range") in checks
    assert ("error", "unknown_series") in checks
    assert ("warning", "duplicate") in checks
    assert ("warning", "jump") in checks
    assert ("warning", "missing_series") in checks
    assert len(clean) == 4
    assert clean.loc[clean.series_key == "DEP_1M", "value"].iloc[-1] == 30.6


def test_quality_flags_stale_series():
    df = _df([("DEP_1M", "2026-10-02", 30.0)])
    _, rep = quality.validate(df, as_of=date(2026, 12, 5))
    assert any(i.check == "stale" for i in rep.issues)


def test_ingest_is_idempotent_and_tracks_revisions(tmp_db):
    r1 = ingest.run("demo", end=date(2026, 12, 4), db_path=tmp_db)
    r2 = ingest.run("demo", end=date(2026, 12, 4), db_path=tmp_db)
    assert r1["upserted"] > 2000 and r2["upserted"] == 0

    with db.connect(tmp_db) as conn:
        n = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        changed = db.upsert_observations(conn, _df([("DEP_1M", "2026-12-04", 99.0)]), "demo")
        rev = conn.execute("SELECT value, revisions FROM observations "
                           "WHERE series_key='DEP_1M' AND obs_date='2026-12-04'").fetchone()
        assert conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == n
    assert changed == 1 and rev["value"] == 99.0 and rev["revisions"] == 1


def test_failed_ingest_is_recorded(tmp_db, monkeypatch):
    monkeypatch.setattr(evds_client.config, "evds_api_key", lambda: "")
    with pytest.raises(evds_client.EvdsError):
        ingest.run("evds", end=date(2026, 12, 4), db_path=tmp_db)
    with db.connect(tmp_db) as conn:
        run = db.last_runs(conn, 1)[0]
    assert run["status"] == "failed" and "EVDS_API_KEY" in run["error"]


def test_quality_rejects_future_dates():
    df = _df([("POLICY", "2026-12-08", 39.0), ("POLICY", "2026-12-11", 39.0)])
    clean, rep = quality.validate(df, as_of=date(2026, 12, 9))
    assert len(clean) == 1
    assert any(i.level == "error" and i.check == "future_date" for i in rep.issues)


def test_evds_requests_each_frequency_group_separately():
    class FakeResp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"items": []}

    class FakeSession:
        urls = []
        def get(self, url, headers, timeout):
            self.urls.append(url)
            return FakeResp()

    s = FakeSession()
    evds_client.fetch(date(2024, 1, 1), date(2024, 1, 31), api_key="K", session=s)
    assert len(s.urls) == 2
    assert any("TP.APIFON4" in u and "TP.TRY" not in u for u in s.urls)


def test_evds_parse_items():
    items = [
        {"Tarih": "05-01-2024", "TP_TRY_MT01": "45.12", "TP_TRY_MT02": None, "UNIXTIME": {"$numberLong": "1"}},
        {"Tarih": "12-01-2024", "TP_TRY_MT01": "45,50", "TP_TRY_MT02": "46.0"},
        {"Tarih": "bozuk", "TP_TRY_MT01": "1"},
    ]
    df = evds_client.parse_items(items, {"TP.TRY.MT01": "DEP_1M", "TP.TRY.MT02": "DEP_3M"})
    assert len(df) == 3
    assert df.loc[(df.series_key == "DEP_1M")].value.tolist() == [45.12, 45.5]
    assert df.obs_date.min() == pd.Timestamp("2024-01-05")


def test_evds_sends_key_in_header():
    class FakeResp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"items": [{"Tarih": "05-01-2024", "TP_TRY_MT01": "45.1"}]}

    class FakeSession:
        def get(self, url, headers, timeout):
            self.url, self.headers = url, headers
            return FakeResp()

    s = FakeSession()
    df = evds_client.fetch(date(2024, 1, 1), date(2024, 1, 31), api_key="SECRET", session=s)
    assert s.headers == {"key": "SECRET"} and "SECRET" not in s.url
    assert "startDate=01-01-2024" in s.url and "type=json" in s.url
    assert len(df) == 1
