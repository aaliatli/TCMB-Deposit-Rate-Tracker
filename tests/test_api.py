from fastapi.testclient import TestClient

from app.api.main import app

client = TestClient(app)


def test_empty_db_returns_503(tmp_db):
    assert client.get("/api/overview").status_code == 503


def test_endpoints(loaded_db):
    o = client.get("/api/overview").json()
    assert o["source"] == "demo" and o["snapshot"]["as_of"] == "2026-12-04"
    assert len(client.get("/api/history?weeks=52").json()["dates"]) == 52
    assert len(client.get("/api/curve").json()) == 4
    assert {p["key"] for p in client.get("/api/pass-through").json()} >= {"DEP_1M", "DEP_TOT"}
    assert isinstance(client.get("/api/anomalies").json(), list)
    sc = client.get("/api/scenario?shock_bp=-200&horizon_weeks=4").json()
    assert sc["policy_shock_bp"] == -200 and len(sc["rows"]) == 5


def test_pricing_roundtrip(loaded_db):
    p = client.get("/api/pricing").json()
    assert len(p["rows"]) == 5
    r = client.put("/api/pricing", json=[{"series_key": "DEP_3M", "rate": 40.0, "volume_mn": 1000}])
    row = next(x for x in r.json()["rows"] if x["key"] == "DEP_3M")
    assert row["bank_rate"] == 40.0 and row["volume_mn"] == 1000
    assert client.put("/api/pricing", json=[{"series_key": "DEP_TOT", "rate": 40, "volume_mn": 1}]).status_code == 422
    assert client.put("/api/pricing", json=[{"series_key": "DEP_3M", "rate": -5, "volume_mn": 1}]).status_code == 422


def test_commentary_rule_mode_persists(loaded_db):
    r = client.post("/api/commentary?mode=rule").json()
    assert r["engine"] == "rule" and r["validation"]["passed"]
    assert client.get("/api/commentary/latest").json()["id"] == r["id"]
