from datetime import date, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app import laboratory
from app.main import app


def event(filing="100001", filed="2021-02-01", ticker="AAA", member="Alex Example"):
    return dict(filing_id=filing, row_number=1, filed=filed, ticker=ticker, member_name=member, state_district="NY01",
        trade_date="2021-01-15", asset_name=f"{ticker} Corporation Common Stock", asset_type_code="ST", action="Purchase",
        owner_code=None, amount_min_usd=1001, amount_max_usd=15000, source_sha256="a" * 64,
        source_url="https://disclosures-clerk.house.gov/example.pdf", rows=[1])


def history(symbol="AAA", start=date(2021, 1, 1), count=130, growth=.01):
    return dict(symbol=symbol, rows=[dict(date=(start + timedelta(days=i)).isoformat(), close=100 * (1 + growth) ** i) for i in range(count)])


def test_entry_follows_filing_and_features_ignore_future_outcome_availability():
    earlier = event("100000", "2021-01-25", "MISSING")
    current = event()
    observed, omitted = laboratory.observations([earlier, current], {"AAA": history()}, history("SPY", growth=0), 20)
    assert len(observed) == 1 and omitted == {"Unavailable market history": 1}
    row = observed[0]
    assert row["entry"] == "2021-02-02" and row["exit"] == "2021-02-22"
    assert row["entry"] > current["filed"] > current["trade_date"]
    assert row["features"][3] == 1  # Earlier disclosed event counts even when its later prices are unavailable.
    assert abs(row["return_pct"] - 100 * (1.01 ** 20 - 1)) < .00001
    assert row["benchmark_pct"] == 0 and row["excess_pct"] == row["return_pct"]


def test_stock_universe_cannot_be_chosen_from_later_filings():
    rows = [event(), *[event(str(200000 + i), "2025-02-01", "BBB") for i in range(25)]]
    release = {"entries": [{"filing_id": row["filing_id"], "filed": row["filed"]} for row in rows]}
    selected, coverage = laboratory.select_events(rows, release, laboratory.StudyRequest())
    assert coverage["selected_symbols"] == ["AAA"]
    assert coverage["universe_cutoff"] == "2021-12-31"
    assert {row["ticker"] for row in selected} == {"AAA"}


def test_walk_forward_purges_unfinished_training_labels_and_keeps_baseline_training_only():
    observations = []
    for i in range(20):
        observations.append(dict(entry="2021-02-01", exit="2021-03-01", member=f"Member {i % 5}", district="NY01",
            ticker="AAA", filing_id=str(i), target=i % 2, excess_pct=(-1) ** i, features=[i, 2, 10, 0, 1, i / 100]))
    observations.extend(dict(entry="2021-12-20", exit="2022-01-20", member="Late Example", district="NY02",
        ticker="AAA", filing_id="late", target=1, excess_pct=1, features=[9] * 6) for _ in range(5))
    observations.extend(dict(entry="2022-02-01", exit="2022-03-01", member=f"Test {i}", district="CA01",
        ticker="AAA", filing_id=f"test-{i}", target=int(i > 2), excess_pct=(-1) ** i, features=[i, 2, 10, 1, 0, i / 100]) for i in range(10))
    report = laboratory.evaluate(observations)
    fold, = report["folds"]
    assert fold["train"] == 20 and fold["test"] == 10
    assert fold["last_training_exit"] < "2022-01-01" < fold["first_test_entry"]
    assert all(row["baseline_probability"] == .5 for row in report["predictions"])
    assert report["confidence_interval"] and len(report["coefficients"]) == 6


def test_lab_queue_pause_idempotency_persistence_and_export(monkeypatch):
    monkeypatch.setattr(laboratory.LabWorker, "run", lambda self: None)
    monkeypatch.setattr(laboratory, "run_study", lambda *args: {"summary": {"events": 1}, "events": []})
    identifier = str(uuid4())
    with TestClient(app) as client:
        response = client.post("/api/lab/runs", json={"id": identifier, "start": 2021, "end": 2025})
        assert response.status_code == 202
        assert client.post("/api/lab/runs", json={"id": identifier, "horizon": 60}).status_code == 409
        assert client.patch("/api/agent-control", json={"paused": True}).status_code == 200
        assert not app.state.lab.process()
        assert client.get(f"/api/lab/runs/{identifier}").json()["status"] == "queued"
        client.patch("/api/agent-control", json={"paused": False})
        assert app.state.lab.process()
        assert client.get(f"/api/lab/runs/{identifier}").json()["status"] == "completed"
        exported = client.get(f"/api/lab/runs/{identifier}/export")
        assert exported.json()["report"]["summary"]["events"] == 1 and "attachment" in exported.headers["content-disposition"]
    with TestClient(app) as client:
        assert client.get(f"/api/lab/runs/{identifier}").json()["report"]["summary"]["events"] == 1
