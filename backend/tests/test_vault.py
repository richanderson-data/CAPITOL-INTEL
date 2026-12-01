"""Reconcile archived filings against the results exposed by the API."""
import gzip
import hashlib
import json
from fastapi.testclient import TestClient
from app import main
from app.backfill import ARCHIVE as BACKLOG
from app.parser import normalize_house_ptr_layout, parse_house_ptr_text
from app.vault import ARCHIVE

app = main.app


def test_month_coverage_and_row_links():
    release = json.loads(ARCHIVE.read_text())
    with TestClient(app) as client:
        records = client.get("/api/vault").json()["records"]
        rows = client.get("/api/transactions").json()
        assert len(set(r["filing_id"] for r in records)) == len(records) == 45
        assert all(r["filed"].startswith("2025-07-") for r in records)
        assert {(r["filing_id"], tx["row_number"]) for r in records for tx in r["transactions"]} == {
            (row["filing_id"], row["row_number"]) for row in rows
        }
        for record in records:
            assert bool(record["transactions"]) == (record["status"] == "Imported")
            if record["cached_pdf_url"]:
                response = client.get(record["cached_pdf_url"])
                assert response.status_code == 200
                assert hashlib.sha256(response.content).hexdigest() == record["sha256"]
        assert {r["filing_id"] for r in client.get("/api/transactions?search=20030630").json()} == {"20030630"}
        assert len(records) == len(release["entries"])


def test_historical_layout_preserves_wrapped_asset_and_amount():
    text = """
                                                       Filing ID #20012345
Name:          Hon. Example Member
State/District:  Tx01
ID   Owner  Asset             Transaction   Date        Notification   Amount       Cap.
                              Type                      Date                        Gains >
                                                                                    $200?
     JT     Example Company   S (partial)   03/15/2021  03/16/2021      $15,001 -    gfedcb
            Class A (EXM) [ST]                                          $50,000
            FILINg STATUS: Amended
            DESCRIPTION: Sold 100 shares
* For the complete list of asset codes
"""
    filing = parse_house_ptr_text(normalize_house_ptr_layout(text), source_url="source",
                                  source_sha256="digest", raw_filename="house-2021-20012345.pdf")
    row, = filing.transactions
    assert (filing.filing_id, filing.state_district) == ("20012345", "TX01")
    assert (row.owner_code, row.asset_name, row.ticker, row.action) == ("JT", "Example Company Class A", "EXM", "Sale")
    assert (row.amount_min_usd, row.amount_max_usd, row.description) == (15001, 50000, "Sold 100 shares")
    assert row.comments == "Sale type: partial\nFiling status: Amended"


def test_five_year_backlog_routes_and_filing_links(monkeypatch):
    monkeypatch.setattr(main, "HISTORICAL_ARCHIVE", BACKLOG)
    release = json.loads(gzip.decompress(BACKLOG.read_bytes()))
    with TestClient(app) as client:
        overview = client.get("/api/overview").json()
        index = client.get("/api/vault").json()
        assert overview["archive_label"] == index["label"] == "2021–2025"
        brief = overview["purchase_brief"]
        purchases = client.get("/api/transactions", params={"action": "Purchase", "trade_year": brief["year"]}).json()
        stock_filings = {}
        for row in purchases:
            if row["asset_type_code"] == "ST" and row["ticker"]:
                stock_filings.setdefault(row["ticker"].upper(), set()).add(row["filing_id"])
        sources = {item["filing_id"] for item in brief["filings"]}
        assert sources == stock_filings[brief["ticker"]]
        assert len(sources) == max(map(len, stock_filings.values()))
        cited_rows = {(item["filing_id"], item["row"]) for item in brief["filings"]}
        eligible_rows = {(r["filing_id"], r["row_number"]) for r in purchases
                         if r["asset_type_code"] == "ST" and r["ticker"] == brief["ticker"]}
        assert cited_rows <= eligible_rows and len(eligible_rows) == brief["purchases"]
        assert [item["year"] for item in index["indices"]] == list(range(2021, 2026))
        records = index["records"]
        assert len({record["filing_id"] for record in records}) == len(release["entries"])
        assert {record["index_year"] for record in records if record["transactions"]} == set(range(2021, 2026))
        rows = client.get("/api/transactions?trade_year=2021").json()
        assert rows and all(row["trade_date"].startswith("2021-") for row in rows)
        amended = next(record for record in records if record["index_year"] != int(record["filed"][:4]))
        assert f"/ptr-pdfs/{amended['index_year']}/{amended['filing_id']}.pdf" in amended["source_url"]
        if cached_url := amended["cached_pdf_url"]:
            response = client.get(cached_url)
            assert response.status_code == 200
            assert hashlib.sha256(response.content).hexdigest() == amended["sha256"]


def test_narrative_preserves_each_filing_row_and_reuses_saved_case(monkeypatch):
    monkeypatch.setattr(main, "HISTORICAL_ARCHIVE", BACKLOG)
    with TestClient(app) as client:
        response = client.post("/api/thread/discovery/narrative")
        assert response.status_code == 201
        result = response.json()
        assert client.post("/api/thread/discovery/narrative").json() == result
        board = client.get(f"/api/thread/{result['board_id']}").json()
        report = client.get(f"/api/thread/research/{result['board_id']}").json()["report"]
        assert report["narrative"]["claims"] and report["brief"]["narrative"]
        rows = client.get("/api/transactions").json()
        by_key = {(row["filing_id"], row["row_number"]): row for row in rows}
        pins = {pin["id"]: pin for pin in board["pins"]}
        for claim in report["narrative"]["claims"]:
            for source_id in claim["sources"]:
                source = next(source for source in report["sources"] if source["id"] == source_id)
                ref = source["filing"]
                row = by_key[ref["filing_id"], ref["row"]]
                assert claim["date"] == row["trade_date"]
                assert source["url"] == row["source_url"]
                assert pins[source["pin_id"]]["filing"]["sha256"] == row["source_sha256"]
        assert all(link["source"] in pins and link["target"] in pins for link in board["connections"])
        assert any("Chronological" in link["note"] for link in board["connections"])
