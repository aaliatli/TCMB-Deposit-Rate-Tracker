from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

import pandas as pd

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    series_key  TEXT NOT NULL,
    obs_date    TEXT NOT NULL,
    value       REAL NOT NULL,
    source      TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    revisions   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (series_key, obs_date)
);
CREATE TABLE IF NOT EXISTS ingest_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    source      TEXT NOT NULL,
    status      TEXT NOT NULL,
    rows_in     INTEGER DEFAULT 0,
    rows_upserted INTEGER DEFAULT 0,
    quality     TEXT,
    error       TEXT
);
CREATE TABLE IF NOT EXISTS bank_pricing (
    series_key  TEXT PRIMARY KEY,
    rate        REAL NOT NULL,
    volume_mn   REAL NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS commentaries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    as_of       TEXT NOT NULL,
    engine      TEXT NOT NULL,
    text        TEXT NOT NULL,
    validation  TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = Path(db_path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def upsert_observations(conn: sqlite3.Connection, df: pd.DataFrame, source: str) -> int:
    ts = now_iso()
    rows = [
        (r.series_key, pd.Timestamp(r.obs_date).date().isoformat(), float(r.value), source, ts)
        for r in df.itertuples(index=False)
    ]
    before = conn.total_changes
    conn.executemany(
        """
        INSERT INTO observations (series_key, obs_date, value, source, ingested_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(series_key, obs_date) DO UPDATE SET
            revisions   = observations.revisions + (observations.value <> excluded.value),
            value       = excluded.value,
            source      = excluded.source,
            ingested_at = excluded.ingested_at
        WHERE observations.value <> excluded.value OR observations.source <> excluded.source
        """,
        rows,
    )
    return conn.total_changes - before


def load_panel(conn: sqlite3.Connection, keys: Iterable[str] | None = None) -> pd.DataFrame:
    q = "SELECT series_key, obs_date, value FROM observations"
    params: list = []
    if keys:
        keys = list(keys)
        q += f" WHERE series_key IN ({','.join('?' * len(keys))})"
        params = keys
    df = pd.read_sql_query(q, conn, params=params, parse_dates=["obs_date"])
    if df.empty:
        return pd.DataFrame()
    return df.pivot(index="obs_date", columns="series_key", values="value").sort_index()


def start_run(conn: sqlite3.Connection, source: str) -> int:
    cur = conn.execute(
        "INSERT INTO ingest_runs (started_at, source, status) VALUES (?, ?, 'running')",
        (now_iso(), source),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(conn: sqlite3.Connection, run_id: int, *, status: str, rows_in: int = 0,
               rows_upserted: int = 0, quality: dict | None = None, error: str | None = None) -> None:
    conn.execute(
        """UPDATE ingest_runs SET finished_at=?, status=?, rows_in=?, rows_upserted=?,
           quality=?, error=? WHERE id=?""",
        (now_iso(), status, rows_in, rows_upserted,
         json.dumps(quality, ensure_ascii=False) if quality else None, error, run_id),
    )


def last_runs(conn: sqlite3.Connection, n: int = 10) -> list[dict]:
    rows = conn.execute("SELECT * FROM ingest_runs ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["quality"] = json.loads(d["quality"]) if d["quality"] else None
        out.append(d)
    return out
