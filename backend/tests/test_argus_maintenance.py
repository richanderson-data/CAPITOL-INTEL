from datetime import date
from time import time

from fastapi.testclient import TestClient

from app import argus_jobs, argus_maintenance, argus_storage, argus_watch, argus_web
from app.db import connect
from app.main import app


def test_local_audit_defaults_off_and_manual_runs_persist(monkeypatch):
    monkeypatch.setattr(argus_jobs, "check_maintenance_due", lambda *_: False)
    called = []

    def run_checks(*_):
        called.append(True)
        return [{"name": "Archive check", "status": "passed", "detail": "Sources matched."}]

    monkeypatch.setattr(argus_maintenance, "run_checks", run_checks)
    with TestClient(app) as client:
        worker = app.state.argus_jobs
        args = (worker.path, worker.archive_db, worker.release, worker.archive_sha256)
        assert not client.get("/api/argus/maintenance").json()["automatic"]
        assert not argus_maintenance.check_maintenance_due(*args)
        assert client.post("/api/argus/maintenance/check", json={}).status_code == 202
        assert argus_maintenance.check_maintenance_due(*args)
        state = client.get("/api/argus/maintenance").json()
        assert not state["automatic"]
        assert state["next_check"] > time() + 6 * 86400
        assert state["reports"][0]["checks"][0]["status"] == "passed"
        with connect(worker.path) as db:
            db.execute("UPDATE argus_maintenance SET next_check=0")
        assert client.patch("/api/argus/maintenance", json={"automatic": True}).status_code == 200
        assert argus_maintenance.check_maintenance_due(*args)
        assert len(called) == 2
    with TestClient(app) as client:
        state = client.get("/api/argus/maintenance").json()
        assert state["automatic"]
        assert len(state["reports"]) == 2


def test_history_backfill_uses_completed_years_and_dated_sources(monkeypatch):
    monkeypatch.setattr(argus_jobs, "check_history_due", lambda _: False)
    monkeypatch.setattr(argus_watch, "house_reference", lambda *_: [])
    year = date.today().year - 5

    def headlines(query, _):
        assert f"after:{year}-01-01 before:{year + 1}-01-01" in query
        return [argus_web.Source("Congress stock trading review", "News publisher", "https://news.google.com/example", "",
                                "News headline", date(year, 4, 1).isoformat()),
                argus_web.Source("Congress stock trading review", "Another publisher", "https://news.google.com/old", "",
                                "News headline", date(year - 1, 4, 1).isoformat())]

    def official(query, *, after, before):
        assert query == "congress stock trading"
        assert (after, before) == (f"{year}-01-01", f"{year + 1}-01-01")
        return []

    monkeypatch.setattr(argus_watch, "news_headlines", headlines)
    monkeypatch.setattr(argus_watch, "federal_register", official)
    with TestClient(app) as client:
        watch = client.post("/api/argus/watches", json={"terms": ["Congress", "stock trading"]}).json()
        queued = client.post(f"/api/argus/watches/{watch['id']}/backfill", json={}).json()
        assert queued["years"] == list(range(year, year + 5))
        assert argus_watch.check_history_due(argus_jobs.JOBS_DB)
        records = client.get(f"/api/argus/watches/{watch['id']}/history/{year}").json()
        assert [item["publisher"] for item in records] == ["News publisher"]
        assert client.get("/api/argus/watches").json()["leads"] == []
        with connect(argus_jobs.JOBS_DB) as db:
            assert db.execute("SELECT typeof(sources) FROM argus_watch_history WHERE year=?", (year,)).fetchone()[0] == "blob"


def test_evidence_compression_reads_legacy_records_and_respects_the_budget(monkeypatch):
    with TestClient(app):
        path = argus_jobs.JOBS_DB
        with connect(path) as db:
            db.execute("INSERT INTO argus_research_log VALUES (?, ?, ?, ?, ?, ?, ?)",
                       ("note", "question", "summary", "today", "archive", 0, '{"records":[]}'))
        assert argus_storage.compress_older_packets(path) == 1
        with connect(path) as db:
            stored = db.execute("SELECT answer FROM argus_research_log").fetchone()[0]
        assert isinstance(stored, bytes)
        assert argus_storage.decode_packet(stored) == {"records": []}
        monkeypatch.setattr(argus_storage, "DATA_LIMIT", 0)
        assert not argus_storage.has_room(path, 0)
