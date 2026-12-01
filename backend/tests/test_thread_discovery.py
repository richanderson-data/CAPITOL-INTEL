from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient

from app import thread_backtest, thread_discovery, thread_research
from app.main import app


def annual_index(directory: Path, year: int, counts: tuple[int, ...]):
    body = []
    for i, count in enumerate(counts):
        for j in range(count):
            body.append(f"<Member><First>Test</First><Last>Member {i}</Last><StateDst>AA0{i}</StateDst>"
                        f"<FilingType>P</FilingType><FilingDate>12/1/{year}</FilingDate>"
                        f"<DocID>{year}{i}{j:03d}</DocID></Member>")
    with ZipFile(directory / f"{year}FD.zip", "w") as archive:
        archive.writestr(f"{year}FD.xml", "<FinancialDisclosure>" + "".join(body) + "</FinancialDisclosure>")


def test_background_scan_proposes_queues_backtests_and_publishes(monkeypatch, tmp_path):
    for year, counts in [(2021, (1, 2, 4, 1)), (2022, (5, 2, 5, 1)), (2023, (6, 2, 6, 1))]:
        annual_index(tmp_path, year, counts)
    monkeypatch.setattr(thread_backtest, "RAW_DIR", tmp_path)
    monkeypatch.setattr(thread_backtest, "influence_snapshot", lambda: {"groups": []})
    monkeypatch.setattr(thread_discovery, "PACE", 0)
    monkeypatch.setattr(thread_discovery.DiscoveryWorker, "run", lambda self: None)
    window = {"start": 2021, "end": 2024, "automatic": False}
    with TestClient(app) as client:
        assert client.get("/api/thread/discovery").json()["settings"]["automatic"] == 0
        assert client.post("/api/thread/discovery/scan", json=window).status_code == 202
        worker = app.state.thread_discovery
        assert worker.scan()
        discovery = client.get("/api/thread/discovery").json()
        assert discovery["scan"]["coverage"]["unavailable_years"] == [2024]
        assert discovery["scan"]["coverage"]["years"] == {"2021": 8, "2022": 13, "2023": 15}
        assert [case["status"] for case in discovery["cases"]] == ["queued", "queued"]
        worker.advance_case()
        worker.advance_case()
        running = client.get("/api/thread/discovery").json()["cases"][0]
        assert (running["status"], running["done"], running["total"]) == ("running", 1, 2)
        assert running["estimate_seconds"] > 0
        for _ in range(7):
            worker.advance_case()
        published = client.get("/api/thread/discovery").json()
        ready = published["cases"]
        assert all(case["status"] == "completed" for case in ready)
        first = next(case for case in ready if "high filing" in case["title"])
        report = client.get(f"/api/thread/research/{first['board_id']}").json()["report"]
        assert [fold["test_year"] for fold in report["backtest"]["folds"]] == [2022, 2023]
        preview = next(item["brief"] for item in published["boards"] if item["id"] == first["board_id"])
        assert preview == report["brief"]
        assert preview["window"] == [2021, 2023] and preview["kind"] == "backtest"
        assert preview["lead"]["test_year"] == 2023
        assert "filing-count threshold" in preview["takeaway"]
        assert preview["comparison"]["selected"]["matches"] == report["backtest"]["totals"]["signal_hits"]
        assert preview["comparison"]["reference"]["checks"] == report["backtest"]["totals"]["comparison_n"]
        source = next(item for item in report["sources"] if item["id"] == preview["evidence_ids"][0])
        assert source["excerpt"].startswith(preview["evidence_preview"]["snippet"].rstrip("…"))
        assert preview["next_check"] == report["hypotheses"][0]
        assert set(preview["evidence_ids"]) <= {source["id"] for source in report["sources"]}
        carried = thread_research.gather_prior_sources(first["board_id"], worker.store.path)
        assert [source["id"] for source in carried[:len(preview["evidence_ids"])]] == preview["evidence_ids"]
        assert all(source["prior_case"] == first["board_id"] for source in carried)
        board = client.get(f"/api/thread/{first['board_id']}").json()
        assert {source["pin_id"] for source in report["sources"]} <= {pin["id"] for pin in board["pins"]}
        assert client.post("/api/thread/discovery/scan", json=window).status_code == 202
        assert worker.scan()
        unchanged = client.get("/api/thread/discovery").json()
        assert unchanged["scan"]["stage"] == "No new evidence in this window"
        assert len(unchanged["cases"]) == 2


def test_brief_says_which_group_had_the_higher_rate():
    replay = {"outcome": "Both PACs contributed to at least three of the same campaigns again", "rule": "",
              "totals": {"signal_n": 10, "signal_hits": 4, "comparison_n": 15, "comparison_hits": 9}}
    comparison, is_topic = thread_research.replay_takeaway(replay)
    assert is_topic is False
    assert comparison["headline"].endswith("less often")
    assert comparison["selected"]["rate"] == 40 and comparison["reference"]["rate"] == 60
    assert comparison["interpretation"] == "The selected group was 20 percentage points lower in the records tested."


def test_yearly_signal_uses_only_the_earlier_period():
    prior = {"2022": {"counts": {"A": 10, "B": 2, "C": 1}}}
    first = thread_backtest.fold_result("persistence", 2023, {"archive": {
        **prior, "2023": {"counts": {"A": 15, "B": 80, "new": 1000}},
    }})
    second = thread_backtest.fold_result("persistence", 2023, {"archive": {
        **prior, "2023": {"counts": {"A": 1, "B": 1, "new": 1001}},
    }})
    assert first["threshold"] == second["threshold"] == 10
    assert first["signal_n"] == second["signal_n"] == 1
    assert first["comparison_n"] == second["comparison_n"] == 2
    assert first["signal_hits"] == 1 and second["signal_hits"] == 0


def test_daily_mode_is_opt_in_and_schedules_without_prompt(monkeypatch, tmp_path):
    monkeypatch.setattr(thread_backtest, "RAW_DIR", tmp_path)
    monkeypatch.setattr(thread_backtest, "influence_snapshot", lambda: {"groups": []})
    monkeypatch.setattr(thread_discovery.DiscoveryWorker, "run", lambda self: None)
    with TestClient(app) as client:
        worker = app.state.thread_discovery
        assert not worker.scan()
        assert client.patch("/api/thread/discovery", json={"start": 2021, "end": 2025, "automatic": True}).status_code == 200
        assert worker.scan()
        status = client.get("/api/thread/discovery").json()
        assert status["scan"]["stage"] == "Needs evidence across comparable years"
        assert status["settings"]["next_scan"] > thread_discovery.time()
        assert status["cases"] == []


def test_discovery_builds_a_cited_narrative_and_deduplicates(monkeypatch):
    from app import thread_candidates
    monkeypatch.setattr(thread_discovery.DiscoveryWorker, "run", lambda self: None)
    monkeypatch.setattr(thread_research.ResearchWorker, "run", lambda self: None)
    monkeypatch.setattr(thread_research.argus, "installed_models", lambda: [])
    monkeypatch.setattr(thread_research.argus_web, "search", lambda query, **_: {
        "query": query, "retrieved_at": "2025-07-31T00:00:00Z", "sources": [], "unavailable": []})
    monkeypatch.setattr(thread_discovery, "collect", lambda *args: {
        "start": 2021, "end": 2025, "archive": {}, "documents": [], "missing": [], "political": {}})
    monkeypatch.setattr(thread_candidates, "candidates", lambda *args: [{
        "kind": "shared-asset", "topic": "Review the reported PLTR transactions in 2025",
        "filing": "20030711", "row": 1, "year": 2025, "fingerprint": "fixture-pltr",
        "reason": "Two original filings report the asset.", "score": 30,
        "entities": ["Palantir"], "local_context": []}])
    window = {"start": 2021, "end": 2025, "automatic": False}
    with TestClient(app) as client:
        worker = app.state.thread_discovery
        client.post("/api/thread/discovery/scan", json=window)
        assert worker.scan()
        jobs = client.get("/api/thread/research").json()
        assert len(jobs) == 1 and jobs[0]["status"] == "queued"
        assert app.state.thread_research.process()
        result = client.get(f"/api/thread/research/{jobs[0]['id']}").json()
        assert result["status"] == "completed"
        assert result["report"]["narrative"]["claims"]
        board = next(b for b in client.get("/api/thread/discovery").json()["boards"] if b["id"] == jobs[0]["id"])
        assert board["entities"] == ["Palantir"]
        assert board["score"] == 30
        client.post("/api/thread/discovery/scan", json=window)
        assert worker.scan()
        assert len(client.get("/api/thread/research").json()) == 1
        assert client.get("/api/thread/discovery").json()["settings"]["automatic"] == 0


def test_daily_case_refresh_is_opt_in_and_preserves_versions(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app import thread_candidates
    from app.db import connect
    monkeypatch.setattr(thread_discovery.DiscoveryWorker, "run", lambda self: None)
    monkeypatch.setattr(thread_research.ResearchWorker, "run", lambda self: None)
    monkeypatch.setattr(thread_research.argus, "installed_models", lambda: [])
    monkeypatch.setattr(thread_research.argus_web, "search", lambda query, **_: {
        "query": query, "sources": [], "unavailable": [], "retrieved_at": "2025-07-31T00:00:00Z"})
    monkeypatch.setattr(thread_discovery, "collect", lambda *args: {
        "start": 2021, "end": 2025, "archive": {}, "documents": [], "missing": [], "political": {}})
    monkeypatch.setattr(thread_candidates, "candidates", lambda *args: [{
        "kind": "repeated-trades", "topic": "Review the reported PLTR transactions in 2025",
        "filing": "20030711", "row": 1, "year": 2025, "fingerprint": "daily-pltr",
        "reason": "Original filing evidence.", "score": 30, "entities": ["Palantir"], "local_context": []}])
    window = {"start": 2021, "end": 2025, "automatic": False}
    with TestClient(app) as client:
        worker = app.state.thread_discovery
        client.post("/api/thread/discovery/scan", json=window)
        worker.scan()
        app.state.thread_research.process()
        root = client.get("/api/thread/research").json()[0]["id"]
        with connect(worker.store.path) as db:
            db.execute("UPDATE thread_research SET created_at=? WHERE id=?",
                       ((datetime.now(timezone.utc) - timedelta(days=2)).isoformat(), root))
        client.post("/api/thread/discovery/scan", json=window)
        worker.scan()
        assert len(client.get("/api/thread/research").json()) == 1
        client.patch("/api/thread/discovery", json={**window, "automatic": True})
        worker.scan()
        versions = client.get(f"/api/thread/research/{root}/versions").json()["versions"]
        assert len(versions) == 2
        assert {row["status"] for row in versions} == {"completed", "queued"}


def test_cross_record_case_retains_both_sides_when_archive_rows_fill_budget(monkeypatch):
    from app import main, thread_candidates
    from app.backfill import ARCHIVE
    from app.argus_storage import encode_packet
    from app.db import connect
    monkeypatch.setattr(main, "HISTORICAL_ARCHIVE", ARCHIVE)
    monkeypatch.setattr(thread_discovery.DiscoveryWorker, "run", lambda self: None)
    monkeypatch.setattr(thread_research.ResearchWorker, "run", lambda self: None)
    monkeypatch.setattr(thread_research.argus, "installed_models", lambda: [])
    monkeypatch.setattr(thread_research.argus_web, "search", lambda query, **_: {
        "query": query, "sources": [], "unavailable": [], "retrieved_at": "2025-07-31T00:00:00Z"})
    with TestClient(app) as client:
        store = app.state.argus_jobs
        candidate = next(c for c in thread_candidates.candidates(store, 2021, 2025) if c["kind"] == "issuer-records")
        job = thread_research.ResearchRequest(id=uuid4(), topic=candidate["topic"],
            online=True, filing=candidate["filing"], row=candidate["row"], year=candidate["year"])
        client.post("/api/thread/research", json=job.model_dump(mode="json"))
        with connect(store.path) as db:
            db.execute("INSERT INTO thread_candidate_context VALUES (?,?)", (str(job.id), encode_packet(candidate)))
        assert app.state.thread_research.process()
        result = client.get(f"/api/thread/research/{job.id}").json()
        assert result["status"] == "completed", result
        report = result["report"]
        official = [s for s in report["sources"] if s["kind"] == "Filed public record"]
        assert len(official) >= 2
        claims = report["narrative"]["claims"]
        assert any(set(c["sources"]) & {s["id"] for s in official} for c in claims)
        assert any(s.get("filing") for s in report["sources"])
