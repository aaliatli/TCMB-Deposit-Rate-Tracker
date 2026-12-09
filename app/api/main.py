from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import config, db
from app.ai import commentary
from app.analytics import metrics, pricing
from app.pipeline import ingest

WEB_DIR = config.ROOT / "web"

app = FastAPI(title="TCMB Mevduat Faiz İzleme", version="1.0.0",
              description="Hazine Bilanço Yönetimi için TL mevduat faizi karar destek API'si")


def _weekly():
    with db.connect() as conn:
        panel = db.load_panel(conn)
        src = conn.execute(
            "SELECT source FROM observations ORDER BY ingested_at DESC LIMIT 1").fetchone()
    if panel.empty:
        raise HTTPException(503, "Veri yok. Önce `python -m app.pipeline.ingest --source demo` çalıştırın.")
    return metrics.weekly_panel(panel), (src[0] if src else "unknown")


def _book(snapshot: dict) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT series_key, rate, volume_mn FROM bank_pricing").fetchall()
        if rows:
            return {r["series_key"]: {"rate": r["rate"], "volume_mn": r["volume_mn"]} for r in rows}
        market = {r["key"]: r["rate"] for r in snapshot["rows"]}
        book = {k: {"rate": round(market[k] + gap / 100, 2), "volume_mn": vol}
                for k, (gap, vol) in pricing.DEMO_BOOK.items() if k in market}
        conn.executemany(
            "INSERT INTO bank_pricing (series_key, rate, volume_mn, updated_at) VALUES (?,?,?,?)",
            [(k, v["rate"], v["volume_mn"], db.now_iso()) for k, v in book.items()])
        return book


@app.get("/api/health")
def health():
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        last = db.last_runs(conn, 1)
    return {"status": "ok", "observations": n, "last_run": last[0] if last else None}


@app.get("/api/overview")
def overview():
    w, src = _weekly()
    snap = metrics.snapshot(w)
    with db.connect() as conn:
        last = db.last_runs(conn, 1)
    return {"source": src, "snapshot": snap, "last_run": last[0] if last else None}


@app.get("/api/history")
def history(weeks: int | None = Query(None, ge=4, le=1000)):
    w, _ = _weekly()
    return metrics.history(w, weeks)


@app.get("/api/curve")
def curve():
    w, _ = _weekly()
    return metrics.curve(w)


@app.get("/api/pass-through")
def pass_through(lags: int = Query(8, ge=1, le=26), window_weeks: int = Query(156, ge=52, le=1000)):
    w, _ = _weekly()
    return [asdict(p) for p in metrics.pass_through(w, lags, window_weeks)]


@app.get("/api/anomalies")
def anomalies(lookback_weeks: int = Query(26, ge=1, le=260)):
    w, _ = _weekly()
    return metrics.anomalies(w, lookback_weeks)


class BookItem(BaseModel):
    series_key: str
    rate: float = Field(gt=0, lt=150)
    volume_mn: float = Field(ge=0)


@app.get("/api/pricing")
def get_pricing():
    w, _ = _weekly()
    snap = metrics.snapshot(w)
    return pricing.position(snap, _book(snap))


@app.put("/api/pricing")
def put_pricing(items: list[BookItem]):
    for it in items:
        if it.series_key not in config.CURVE_KEYS:
            raise HTTPException(422, f"Geçersiz vade: {it.series_key}")
    with db.connect() as conn:
        conn.executemany(
            """INSERT INTO bank_pricing (series_key, rate, volume_mn, updated_at) VALUES (?,?,?,?)
               ON CONFLICT(series_key) DO UPDATE SET rate=excluded.rate,
               volume_mn=excluded.volume_mn, updated_at=excluded.updated_at""",
            [(i.series_key, i.rate, i.volume_mn, db.now_iso()) for i in items])
    return get_pricing()


@app.get("/api/scenario")
def scenario(shock_bp: float = Query(-100, ge=-1000, le=1000),
             horizon_weeks: int = Query(8, ge=0, le=26)):
    w, _ = _weekly()
    snap = metrics.snapshot(w)
    pts = metrics.pass_through(w, lags=max(8, horizon_weeks))
    return pricing.scenario(snap, _book(snap), pts, shock_bp, horizon_weeks)


@app.post("/api/commentary")
def create_commentary(mode: str | None = Query(None, pattern="^(llm|rule)$")):
    w, src = _weekly()
    snap = metrics.snapshot(w)
    facts = commentary.build_facts(snap, metrics.pass_through(w), metrics.anomalies(w),
                                   pricing.position(snap, _book(snap)), src)
    res = commentary.generate(facts, mode=mode)
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO commentaries (created_at, as_of, engine, text, validation) VALUES (?,?,?,?,?)",
            (db.now_iso(), snap["as_of"], res["engine"], res["text"],
             json.dumps(res["validation"], ensure_ascii=False)))
        res["id"] = cur.lastrowid
    res["as_of"] = snap["as_of"]
    res["facts"] = facts
    return res


@app.get("/api/commentary/latest")
def latest_commentary():
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM commentaries ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    d = dict(r)
    d["validation"] = json.loads(d["validation"])
    return d


@app.get("/api/runs")
def runs(n: int = Query(10, ge=1, le=100)):
    with db.connect() as conn:
        return db.last_runs(conn, n)


@app.post("/api/ingest")
def run_ingest(source: str = Query("demo", pattern="^(demo|evds)$"), incremental: bool = True):
    try:
        return ingest.run(source, incremental=incremental)
    except Exception as exc:
        raise HTTPException(502, f"Veri çekme başarısız: {exc}") from exc


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(Path(WEB_DIR) / "index.html")


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
