from fastapi.testclient import TestClient

from app.influence import group_sources
from app.main import app
from app.thread_backtest import fold_result


def test_influence_keeps_super_pac_spending_and_campaign_gifts_distinct():
    client = TestClient(app)
    data = client.get("/api/influence").json()
    assert data["covered_members"] >= 400
    assert data["covered_members"] == len(data["members"])
    assert all(person["candidate_id"] and person["source"].startswith("https://www.fec.gov/")
               for person in data["members"].values())
    groups = data["groups"]
    assert sum(item["kind"] == "super-pac" for item in groups) >= 19
    assert all(row["member"] in data["members"] for group in groups for row in group["records"])
    assert all(
        row["relation"].startswith("Independent spending") and row["url"].startswith("https://docquery.fec.gov/")
        for item in groups if item["kind"] == "super-pac" for row in item["records"]
    )
    assert all(row["relation"] == "Direct campaign contribution"
               for item in groups if item["kind"] == "pac" for row in item["records"])
    selected = next(group for group in groups if group["kind"] == "super-pac"
                    and any(row["date"].startswith("2024") for row in group["records"]))
    cited = group_sources(selected["id"], 2024)
    assert cited and all(row["published"].startswith("2024") for row in cited)
    assert {row["url"] for row in cited} <= {row["url"] for row in selected["records"]}


def test_pac_overlap_does_not_count_later_recipients_as_repeat_links():
    def group(name, letters):
        return {"name": name, "records": [{"member": member} for member in letters]}
    corpus = {"political": {
        "2023": {"A": group("PAC A", "1234"), "B": group("PAC B", "1235"), "C": group("PAC C", "1236789")},
        "2024": {"A": group("PAC A", "1234"), "B": group("PAC B", "1235"), "C": group("PAC C", "456789")},
    }}
    test = fold_result("shared-pacs", 2024, corpus)
    assert test["signal_n"] == test["signal_hits"] == 1
    assert test["comparison_n"] == 2 and test["comparison_hits"] == 0
    assert test["examples"][0]["members"] == ["1", "2", "3"]
