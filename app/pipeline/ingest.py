from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta

from app import db
from app.pipeline import demo_source, evds_client, quality

log = logging.getLogger("ingest")

DEFAULT_START = date(2023, 1, 1)
INCREMENTAL_LOOKBACK = timedelta(weeks=8)


def run(source: str = "demo", start: date | None = None, end: date | None = None,
        incremental: bool = False, db_path=None) -> dict:
    end = end or date.today()
    with db.connect(db_path) as conn:
        if incremental:
            row = conn.execute("SELECT MAX(obs_date) FROM observations").fetchone()
            last = date.fromisoformat(row[0]) if row and row[0] else DEFAULT_START
            start = last - INCREMENTAL_LOOKBACK
        start = start or DEFAULT_START

        run_id = db.start_run(conn, source)
        try:
            if source == "evds":
                raw = evds_client.fetch(start, end)
            elif source == "demo":
                raw = demo_source.generate(start, end)
            else:
                raise ValueError(f"Bilinmeyen kaynak: {source}")

            clean, rep = quality.validate(raw, as_of=end)
            changed = db.upsert_observations(conn, clean, source) if not clean.empty else 0
            db.finish_run(conn, run_id, status=rep.status, rows_in=rep.rows_in,
                          rows_upserted=changed, quality=rep.to_dict())
            log.info("run=%s source=%s rows_in=%s upserted=%s status=%s",
                     run_id, source, rep.rows_in, changed, rep.status)
            return {"run_id": run_id, "upserted": changed, **rep.to_dict()}
        except Exception as exc:
            db.finish_run(conn, run_id, status="failed", error=str(exc))
            conn.commit()
            log.error("run=%s failed: %s", run_id, exc)
            raise


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(description="Mevduat faizi veri hattı")
    p.add_argument("--source", choices=["evds", "demo"], default="demo")
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--incremental", action="store_true")
    a = p.parse_args()
    res = run(a.source, a.start, a.end, a.incremental)
    print(f"Çalışma #{res['run_id']}: {res['rows_ok']}/{res['rows_in']} satır geçerli, "
          f"{res['upserted']} satır yazıldı, durum={res['status']}, "
          f"{res['errors']} hata / {res['warnings']} uyarı")


if __name__ == "__main__":
    main()
