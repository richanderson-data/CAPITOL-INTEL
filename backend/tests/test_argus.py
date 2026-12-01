from collections import Counter

from fastapi.testclient import TestClient

from app import argus, main
from app.backfill import ARCHIVE
from app.main import app


def test_argus_citations_match_the_archive(monkeypatch):
    plan = argus.Plan(
        intent="records", members=["Mike Collins"], assets=[], filing_id=None,
        action="Purchase", trade_period=None, house_code="CT",
    )
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])
    monkeypatch.setattr(argus, "query_plan", lambda *_: plan)

    with TestClient(app) as client:
        response = client.post("/api/argus/ask", json={"question": "What crypto did Mike Collins buy?"})
        assert response.status_code == 200
        answer = response.json()
        archive = {(row["filing_id"], row["row_number"]): row for row in client.get("/api/transactions").json()}

    assert answer["status"] == "answered"
    keys = {(row["filing_id"], row["row_number"]) for row in answer["records"]}
    assert ("20030622", 1) in keys
    assert keys == {
        key for key, row in archive.items()
        if "Collins" in row["member_name"] and row["asset_type_code"] == "CT" and row["action"] == "Purchase"
    }
    for row in answer["records"]:
        source = archive[row["filing_id"], row["row_number"]]
        assert row == {field: source[field] for field in row}


def test_argus_does_not_widen_an_unmatched_member_query(monkeypatch):
    plan = argus.Plan(
        intent="count", members=["Missing Example"], assets=[], filing_id=None,
        action="", trade_period=None, house_code="",
    )
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])
    monkeypatch.setattr(argus, "query_plan", lambda *_: plan)

    with TestClient(app) as client:
        response = client.post("/api/argus/ask", json={"question": "How many trades did Missing Example report?"})

    assert response.status_code == 200
    answer = response.json()
    assert answer["status"] == "no_match"
    assert answer["matched_count"] == 0
    assert answer["records"] == []


def test_argus_leaves_profit_questions_outside_the_archive(monkeypatch):
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])

    with TestClient(app) as client:
        response = client.post("/api/argus/ask", json={"question": "How much profit did Nancy Pelosi make?"})

    assert response.status_code == 200
    assert response.json()["status"] == "outside_scope"
    assert response.json()["records"] == []


def test_argus_joins_direct_pac_records_to_house_rows_independently_of_model(monkeypatch):
    def unexpected_model_call():
        raise AssertionError("A supported campaign comparison must not call Ollama")

    monkeypatch.setattr(argus, "installed_models", unexpected_model_call)
    question = "what stocks are popular with aipac funded politicians"
    with TestClient(app) as client:
        qwen = client.post("/api/argus/ask", json={"question": question, "model": "qwen2.5:7b"})
        mimo = client.post("/api/argus/ask", json={"question": question, "model": "mimo-v2.6:9b"})
        purchases = client.post("/api/argus/ask", json={"question": "What stocks did AIPAC-funded lawmakers buy?"}).json()
        archive = {(row["filing_id"], row["row_number"]): row for row in client.get("/api/transactions").json()}

    assert qwen.status_code == mimo.status_code == 200
    answer = qwen.json()
    assert answer == mimo.json()
    assert answer["status"] == "answered"
    assert answer["model"] is None
    campaign = answer["campaign"]
    assert (campaign["covered_member_count"], campaign["matching_member_count"], campaign["stock_member_count"]) == (18, 14, 8)
    assert len(campaign["stocks"]) == 15
    assert campaign["stock_row_count"] == 18
    ranks = {stock["ticker"]: stock for stock in campaign["stocks"]}
    assert all(stock["member_count"] == 1 for stock in ranks.values())
    assert ranks["UPS"]["sales"] == 3
    assert ranks["PLTR"]["purchases"] == 0
    assert ranks["PLTR"]["records"][0]["filing_id"] == "20030647"
    assert all(row["action"] == "Purchase" for stock in purchases["campaign"]["stocks"] for row in stock["records"])
    assert "PLTR" not in {stock["ticker"] for stock in purchases["campaign"]["stocks"]}
    assert any(source["member"] == "Nancy Pelosi" and any(
        item["url"].endswith("202402209619844899") for item in source["contributions"]
    ) for source in campaign["sources"])
    for stock in campaign["stocks"]:
        for record in stock["records"]:
            source = archive[record["filing_id"], record["row_number"]]
            assert record == {field: source[field] for field in record}


def test_argus_does_not_substitute_direct_contributions_for_other_funding_types():
    with TestClient(app) as client:
        for question in (
            "What stocks are popular with politicians funded by a different PAC?",
            "What stocks did AIPAC-funded politicians buy with earmarked money?",
            "What stocks did AIPAC-funded politicians buy in 2026?",
        ):
            response = client.post("/api/argus/ask", json={"question": question})
            assert response.status_code == 200
            answer = response.json()
            assert answer["status"] == "outside_scope"
            assert "campaign" not in answer


def test_archive_rankings_and_comparisons_work_without_ollama_or_web(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise AssertionError("A local archive calculation should not use Ollama or the web")

    monkeypatch.setattr(main, "HISTORICAL_ARCHIVE", ARCHIVE)
    monkeypatch.setattr(argus, "installed_models", unavailable)
    monkeypatch.setattr(argus.argus_web, "search", unavailable)
    with TestClient(app) as client:
        archive = client.get("/api/transactions").json()
        ranked = client.post("/api/argus/ask", json={
            "question": "Which stocks were most traded by House members in 2025?", "use_web": True, "save": True,
        }).json()
        compared = client.post("/api/argus/ask", json={"question": "Compare trade activity in 2023 and 2025"}).json()
        bought = client.post("/api/argus/ask", json={"question": "Which House members bought NVDA the most in 2025?"}).json()
        assert client.get(f"/api/argus/log/{ranked['saved_id']}").json()["answer"]["analysis"] == ranked["analysis"]

    scope = [row for row in archive if row["trade_date"].startswith("2025-") and row["asset_type_code"] == "ST"]
    expected = Counter(row["ticker"] or row["asset_name"].casefold() for row in scope)
    scoped_rows = {(row["filing_id"], row["row_number"]): row for row in scope}
    assert ranked["status"] == "answered"
    assert ranked["model"] is None
    assert ranked["matched_count"] == len(scope)
    assert ranked["analysis"]["archive"] == "2021–2025"
    assert ranked["analysis"]["groups"][0]["rows"] == max(expected.values())
    for group in ranked["analysis"]["groups"]:
        assert group["rows"] == expected[group["ticker"] or group["label"].casefold()]
        assert group["rows"] == group["purchases"] + group["sales"] + group["exchanges"]
        citation = group["source"]
        assert scoped_rows[citation["filing_id"], citation["row_number"]]["ticker"] == group["ticker"]

    annual_rows = Counter(row["trade_date"][:4] for row in archive)
    assert [(group["label"], group["rows"]) for group in compared["analysis"]["groups"]] == [
        (year, annual_rows[year]) for year in ("2023", "2025")
    ]
    nvda_buys = [row for row in archive if row["ticker"] == "NVDA" and row["action"] == "Purchase"
                 and row["trade_date"].startswith("2025-")]
    assert bought["matched_count"] == len(nvda_buys)
    assert bought["analysis"]["group_by"] == "member"


def test_model_grouping_preserves_cohort_scope_and_exact_tickers(monkeypatch):
    plan = argus.Plan(intent="grouped", group_by="asset", members=[], assets=[], filing_id=None,
                      action="", trade_period=None, house_code="ST")
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])
    monkeypatch.setattr(argus, "query_plan", lambda *_: plan)
    with TestClient(app) as client:
        for question in ("Which stocks were most traded by Republicans?", "Rank reported stock purchases in 2024 and 2025"):
            answer = client.post("/api/argus/ask", json={"question": question}).json()
            assert answer["status"] == "outside_scope"
            assert "analysis" not in answer

    rows = [
        {"asset_name": "Alphabet Inc.", "ticker": "GOOG"},
        {"asset_name": "Alphabet Inc.", "ticker": "GOOGL"},
        {"asset_name": "Alphabet Inc. (GOOG)", "ticker": None},
    ]
    assert argus.resolve_asset("GOOG", rows) == {("Alphabet Inc.", "GOOG")}
