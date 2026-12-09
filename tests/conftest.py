from datetime import date

import pytest

from app import config, db
from app.analytics import metrics
from app.pipeline import demo_source, ingest

END = date(2026, 12, 4)


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    return path


@pytest.fixture()
def loaded_db(tmp_db):
    ingest.run("demo", end=END, db_path=tmp_db)
    return tmp_db


@pytest.fixture(scope="session")
def weekly():
    raw = demo_source.generate(date(2023, 1, 1), END)
    panel = raw.pivot(index="obs_date", columns="series_key", values="value").sort_index()
    return metrics.weekly_panel(panel)
