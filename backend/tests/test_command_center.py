import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app import command_center
from app.argus_storage import encode_packet
from app.db import connect, init_schema, replace_filing
from app.thread import init_thread
from app.thread_research import init_research
from app.vault import ARCHIVE


@pytest.fixture
def briefing(tmp_path, monkeypatch):
    snapshot = FastAPI()
    snapshot.include_router(command_center.router)
    release = json.loads(ARCHIVE.read_text())
    release["label"] = "July 2025"
    release["indices"] = [{"year": 2025}]
    snapshot.state.release = release
    snapshot.state.db_path = tmp_path / "archive.db"
    with connect(snapshot.state.db_path) as db:
        init_schema(db)
        for entry in release["entries"]:
            if entry["status"] == "Imported":
                replace_filing(db, entry["filing"])
    path = tmp_path / "runs.db"
    snapshot.state.argus_jobs = SimpleNamespace(path=path, archive_sha256="archive")
    init_thread(path, release)
    init_research(path)
    influence = {"members": {"a": {"candidate_id": "H0000000"}, "a1": {"candidate_id": "H0000000"},
                             "b": {"candidate_id": "H0000001"}}, "coverage": "Fixture coverage", "groups": [
        {"id": "C1", "name": "One PAC", "kind": "pac", "records": [{"member": member, "date": "2024-02-03"} for member in ("a", "a1", "b")]},
        {"id": "C2", "name": "Independent Group", "kind": "super-pac", "records": [{"member": "a", "date": "2023-02-03"}]},
    ]}
    monkeypatch.setattr(command_center, "influence_snapshot", lambda: influence)
    command_center.influence_reach.cache_clear()
    yield TestClient(snapshot), path
    command_center.influence_reach.cache_clear()


def test_briefing_shows_real_coverage_and_empty_workspaces(briefing):
    client, _ = briefing
    response = client.get("/api/command")
    assert response.status_code == 200
    payload = response.json()
    assert payload["archive"] == {"label": "July 2025", "start_year": 2025, "end_year": 2025, "indexed_filings": 45,
                                  "imported_filings": 20, "review_filings": 25, "unavailable_filings": 0,
                                  "transaction_rows": 44, "first_trade": payload["archive"]["first_trade"],
                                  "last_trade": payload["archive"]["last_trade"]}
    assert payload["archive"]["first_trade"] < payload["archive"]["last_trade"]
    assert payload["cases"] == [] and payload["lab"] is None
    leaders = payload["influence"]["leaders"]
    assert [(item["kind"], item["reach"], item["period"]) for item in leaders] == [("pac", 2, ["2024"]), ("super-pac", 1, ["2023"])]


def test_briefing_uses_latest_case_version_cited_finding_and_actual_runs(briefing):
    client, path = briefing
    with connect(path) as db:
        db.execute("""CREATE TABLE lab_runs (id TEXT PRIMARY KEY, status TEXT, stage TEXT, created_at TEXT, archive_sha256 TEXT,
                                              report BLOB, error TEXT, lease_until REAL)""")
        db.execute("INSERT INTO lab_runs VALUES (?, 'completed', 'Ready', '2026-04-08T01:00:00Z', 'older', ?, NULL, NULL)",
                   ("lab-id", encode_packet({"summary": {"events": 40, "mean_excess": 1.25},
                                             "settings": {"start": 2021, "end": 2025, "horizon": 20}})))
        for version, created in (("old-case", "2026-01-01"), ("new-case", "2026-02-01")):
            doc = {"narrative": {"title": f"Board {version}", "claims": [
                {"text": "The headline led to a still-unverified idea.", "sources": [2]},
                {"text": "Mixed preliminary citations do not support this finding.", "sources": [1, 2]},
                {"text": f"The public record documents {version}.", "sources": [1], "event_date": "2025-01-10"},
            ]}, "completed_at": created, "sources": [
                {"id": 1, "title": "Filing 45", "kind": "House transaction", "url": "https://www.congress.gov/test",
                 "publisher": "Clerk of the House", "excerpt": "A substantiated source excerpt.", "published": "2025-01-12"},
                {"id": 2, "title": "News lead", "kind": "News headline", "url": "https://example.com/test", "excerpt": "A lead."},
            ]}
            db.execute("INSERT INTO thread_boards VALUES (?,?,1,?,?)", (version, version, created, encode_packet({})))
            db.execute("""INSERT INTO thread_research (id,topic,framework,status,stage,request,created_at,archive_sha256,board_id,report)
                          VALUES (?,?,'chronology','completed','Ready',?,?,'archive',?,?)""",
                       (version, version, encode_packet({}), created, version, encode_packet(doc)))
        db.execute("INSERT INTO thread_versions VALUES ('old-case','new-case','2026-02-01')")
        for status in ("queued", "running", "failed"):
            db.execute("""INSERT INTO thread_research (id,topic,framework,status,stage,request,created_at,archive_sha256,error)
                          VALUES (?,?,'chronology',?,'Working',?,'2026-06-01','archive',?)""",
                       (status, status, status, encode_packet({}), "Incomplete source retrieval" if status == "failed" else None))
    payload = client.get("/api/command").json()
    assert [item["id"] for item in payload["cases"]] == ["new-case"]
    finding = payload["cases"][0]
    assert finding["finding"] == "The public record documents new-case."
    assert finding["evidence_from"] == "2025-01-10" and finding["evidence_through"] == "2025-01-12"
    assert [source["id"] for source in finding["citations"]] == [1]
    workers = payload["workers"]
    assert [workers[key] for key in ("queued", "running", "failed")] == [1, 1, 1]
    assert workers["failures"][0]["message"] == "Incomplete source retrieval"
    assert payload["lab"]["id"] == "lab-id" and payload["lab"]["events"] == 40
    assert payload["lab"]["previous_release"] is True
