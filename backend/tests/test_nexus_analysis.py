from collections import defaultdict
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.db import connect, init_schema, replace_filing
from app.nexus_analysis import compare_pairs, router, summarize


def test_overlap_adjusts_over_every_pair_including_zero_overlap():
    securities = {"A": {"1", "2"}, "B": {"1", "2"}, "C": {"3", "4"}, "D": {"5", "6"}}
    result = compare_pairs(securities)
    assert len(result) == 6
    strongest = result[0]
    assert (strongest.left, strongest.right, strongest.observed) == ("A", "B", 2)
    assert strongest.expected == pytest.approx(4 / 6)
    assert strongest.p_value == pytest.approx(1 / 15)
    assert strongest.adjusted_p == pytest.approx(6 / 15)
    assert all(pair.observed == 0 and pair.adjusted_p == 1 for pair in result[1:])


def test_selected_filing_index_year_normalizes_securities_and_cites_each_member(tmp_path):
    app = FastAPI()
    app.include_router(router)
    app.state.db_path = tmp_path / "archive.sqlite3"
    app.state.argus_jobs = SimpleNamespace(archive_sha256="testing")
    registry = defaultdict(list)

    def fixture(identifier, index, name, district, assets):
        return {"filing_id": identifier, "index_year": index, "status": "Imported"}, {
            "filing_id": identifier, "member_name": name, "state_district": district, "signed_date": "2024-01-12",
            "source_url": f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{index}/{identifier}.pdf",
            "source_sha256": "a" * 64, "raw_filename": "fixture.pdf",
            "transactions": [{"row_number": i, "asset_name": asset, "asset_type_code": code, "ticker": ticker,
                              "action": "Purchase", "trade_date": "2023-12-20", "notification_date": "2024-01-12",
                              "amount_min_usd": 1001, "amount_max_usd": 15000}
                             for i, (ticker, asset, code) in enumerate(assets, 1)],
        }

    pair = [fixture("2001", 2024, "Alex Example", "NC01", [("ACME", "Acme Inc.", "ST"), ("ACME", "Acme Inc.", "ST")]),
            fixture("2002", 2024, "Sam Sample", "NC02", [("ACME", "Acme Incorporated - Common Stock", "ST"),
                                                          ("ACME", "Acme Incorporated", "OP")]),
            fixture("2003", 2024, "Chris Test", "NC03", [("ELSE", "Else Company", "ST")]),
            fixture("2004", 2023, "Arnold Older", "NC04", [("ACME", "Acme Incorporated", "ST")])]
    with connect(app.state.db_path) as db:
        init_schema(db)
        for entry, filing in pair:
            registry[entry["index_year"]].append(entry)
            replace_filing(db, filing)
    app.state.release = {"indices": [{"year": year} for year in registry],
                         "entries": [entry for entries in registry.values() for entry in entries]}
    client = TestClient(app)
    response = client.get("/api/nexus/analysis?year=2024&limit=1")
    assert response.status_code == 200
    payload = response.json()
    assert (payload["index_year"], payload["member_count"], payload["security_count"], payload["pair_count"]) == (2024, 3, 2, 3)
    assert (payload["rows_scanned"], payload["eligible_rows"]) == (5, 4)
    first, = payload["pairs"]
    assert first["overlap"] == 1 and first["expected"] == 0.5
    assert first["members"][0]["security_count"] == 1
    assert first["adjusted_p"] == 1
    shared, = first["shared_assets"]
    assert [example["filing_id"] for example in shared["evidence"]] == ["2001", "2002"]
    assert all(example["trade_date"] == "2023-12-20" for example in shared["evidence"])
    assert all(f"/2024/{example['filing_id']}.pdf" in example["url"] for example in shared["evidence"])
    assert client.get("/api/nexus/analysis?year=2024&offset=1&limit=1").json()["pairs"][0]["overlap"] == 0
    assert client.get("/api/nexus/analysis?year=2023").json()["status"] == "insufficient-data"
    assert client.get("/api/nexus/analysis?year=2027").status_code == 404


def test_attested_name_variants_cannot_create_a_self_pair():
    def row(filing, name, district="FL18"):
        return {"filing_id": filing, "row_number": 1, "member_name": name, "state_district": district,
                "asset_name": "Acme Incorporated", "asset_type_code": "ST", "ticker": "ACME", "action": "Purchase",
                "trade_date": "2023-03-01", "amount_min_usd": 1001, "amount_max_usd": 15000, "source_sha256": "b" * 64,
                "source_url": f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2023/{filing}.pdf"}

    rows = [row("2001", "Hon. C. Scott Franklin"), row("2002", "Hon. Scott Mr Franklin"),
            row("2003", "Hon. Lena Marie Finch", "NC06"), row("2004", "Hon. Lena Finch", "NC06"),
            row("2005", "Hon. Sam Sample", "NC02"),
            row("2006", "Hon. Chris Unknown", "NC03"), row("2007", "Hon. Chris Unknown", "NC04")]
    result = summarize(rows, {item["filing_id"] for item in rows}).page(2023, 0, 5)
    assert result["member_count"] == 2 and result["pair_count"] == 1 and result["ambiguous_identity_rows"] == 4
    pair, = result["pairs"]
    assert {member["name"] for member in pair["members"]} == {"Scott Franklin", "Sam Sample"}
    official = next(member for member in pair["members"] if member["name"] == "Scott Franklin")
    assert len(official["identity_sources"]) == 2
