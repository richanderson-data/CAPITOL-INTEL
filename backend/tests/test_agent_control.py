import json
from threading import Event
from time import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import agent_control
from app.argus_jobs import ReviewWorker
from app.argus_maintenance import init_maintenance
from app.argus_watch import init_watches
from app.db import connect
from app.laboratory import init_lab
from app.thread_discovery import init_discovery
from app.thread_research import init_research


def local_app(path, monkeypatch):
    monkeypatch.setattr("app.argus_jobs.JOBS_DB", path)
    jobs = ReviewWorker(path, {"label": "2021–2025", "entries": []}, "current")
    jobs.thread = SimpleNamespace(start=lambda: None)
    jobs.start()
    for init in (agent_control.init_agent_control, init_maintenance, init_watches, init_research, init_discovery, init_lab):
        init(path)
    app = FastAPI()
    app.include_router(agent_control.router)
    app.state.argus_jobs = jobs
    app.state.thread_research = SimpleNamespace(wake=Event())
    app.state.thread_discovery = SimpleNamespace(wake=Event())
    app.state.lab = SimpleNamespace(wake=Event())
    return app


def test_global_pause_persists_and_does_not_change_schedule_values(tmp_path, monkeypatch):
    path = tmp_path / "agent.sqlite3"
    app = local_app(path, monkeypatch)
    with connect(path) as db:
        db.execute("UPDATE argus_maintenance SET automatic=1, next_check=2000000000 WHERE id=1")
        db.execute("UPDATE thread_discovery_settings SET automatic=1, next_scan=2000000000 WHERE id=1")
    with TestClient(app) as client:
        initial = client.get("/api/agent-control").json()
        assert initial["paused"] is False and initial["changed_at"] is None
        assert client.patch("/api/agent-control", json={"paused": "yes"}).status_code == 422
        result = client.patch("/api/agent-control", json={"paused": True})
        assert result.status_code == 200 and result.json()["paused"] is True
        assert client.patch("/api/agent-control", json={"paused": True}).json() == result.json()
        assert client.get("/api/agent-control").json()["schedules"] == initial["schedules"]
    assert app.state.argus_jobs.wake.is_set()
    assert app.state.thread_research.wake.is_set()
    assert app.state.thread_discovery.wake.is_set()
    assert app.state.lab.wake.is_set()
    assert agent_control.is_paused(path)
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        assert agent_control.is_paused(db)
    with TestClient(local_app(path, monkeypatch)) as restarted:
        assert restarted.get("/api/agent-control").json()["paused"] is True
        assert restarted.patch("/api/agent-control", json={"paused": False}).json()["paused"] is False
    assert not agent_control.is_paused(path)


def test_overview_reports_real_queue_states_and_failure_reasons(tmp_path, monkeypatch):
    path = tmp_path / "agent.sqlite3"
    app = local_app(path, monkeypatch)
    now = time()
    created = "2025-03-01T00:00:00Z"
    with connect(path) as db:
        db.executemany("INSERT INTO crypto_reviews (id, archive_sha256, archive_month, status, queued_at, lease_until) "
                       "VALUES (?, ?, ?, ?, ?, ?)", [
                           ("crypto", "current", "2021–2025", "running", created, now + 120),
                           ("old-crypto", "previous", "July 2025", "queued", created, None),
                       ])
        db.execute("INSERT INTO thread_research (id,topic,framework,status,stage,request,created_at,archive_sha256,lease_until) "
                   "VALUES ('case-a','Pending research','chronology','running','Loading sources',x'00',?,'current',?)", (created, now - 10))
        db.execute("INSERT INTO thread_discovery_scans (id,start_year,end_year,status,created_at,stage,error) "
                   "VALUES ('scan-a',2021,2025,'failed',?,'Scan stopped','A required year could not be read.')", (now - 500,))
        db.execute("INSERT INTO thread_discovery_cases (id,scan_id,title,signal,status,stage,targets,results,done,total,due) "
                   "VALUES ('backtest-a','scan-a','Repeated disclosure','topics','running','Testing another year',x'00',x'00',1,2,?)", (now + 10,))
        db.execute("UPDATE argus_maintenance SET requested=1 WHERE id=1")
        db.execute("INSERT INTO argus_check_runs (completed_at,checks) VALUES (?, ?)", (now - 100, json.dumps([
            {"name": "Archived PDFs", "status": "failed"}, {"name": "Frontend checks", "status": "unavailable"},
        ])))
        db.execute("INSERT INTO argus_watches (id,terms,next_run,checked_at,warning) VALUES ('watch-a',?, ?, ?, 'Source unavailable')",
                   (json.dumps(["housing", "lending"]), now + 100, now - 20))
        db.execute("INSERT INTO argus_watch_history (watch_id,year) VALUES ('watch-a',2024)")
        db.execute("INSERT INTO lab_runs (id,status,stage,created_at,archive_sha256,request,error) "
                   "VALUES ('study-a','failed','Needs attention',?,'current',x'00','Market history unavailable.')", (created,))
    with TestClient(app) as client:
        client.patch("/api/agent-control", json={"paused": True})
        response = client.get("/api/agent-control")
        assert response.status_code == 200
    result = response.json()
    assert result["paused"] is True
    assert result["counts"] == {"running": 2, "queued": 3, "failed": 4, "needs_review": 1, "completed": 0}
    jobs = {item["id"]: item for item in result["jobs"]}
    assert jobs["crypto"]["status"] == "running"
    assert jobs["crypto"]["href"] == "#argus-review?job=crypto"
    assert jobs["old-crypto"]["href"] == "#argus-review?job=old-crypto"
    assert all(schedule["href"] == "#activity?tab=automation" for schedule in result["schedules"] if schedule["id"] in {"maintenance", "discovery"})
    assert jobs["old-crypto"]["error"] == "This review used an earlier archive."
    assert jobs["case-a"]["stage"] == "Waiting to retry"
    assert jobs["case-a"]["href"] == "#thread?case=case-a"
    assert jobs["study-a"]["href"] == "#lab?run=study-a"
    assert jobs["study-a"]["error"] == "Market history unavailable."
    assert jobs["watch-a"]["title"] == "housing · lending"
    assert "Archived PDFs" in jobs["1"]["error"]
    assert all(not schedule["automatic"] for schedule in result["schedules"])


def test_overview_can_read_without_optional_workflows(tmp_path):
    path = tmp_path / "minimal.sqlite3"
    agent_control.init_agent_control(path)
    result = agent_control.overview(path, "current")
    assert result["jobs"] == result["workflows"] == result["schedules"] == []
    assert result["counts"]["queued"] == 0
