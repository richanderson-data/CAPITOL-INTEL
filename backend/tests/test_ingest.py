"""Regression checks against text extracted from two verified House PDFs."""

from pathlib import Path

import pytest

from app.db import SNAPSHOT_PATH, bootstrap, connect, init_schema, list_transactions, overview, replace_filing
from app.parser import ParseError, parse_house_ptr_text


FIXTURES = Path(__file__).parent / "fixtures"


def filing(filing_id: str):
    text = (FIXTURES / f"house-2025-{filing_id}.txt").read_text()
    return parse_house_ptr_text(
        text,
        source_url=f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2025/{filing_id}.pdf",
        source_sha256="fixture-backed-source-hash",
        raw_filename=f"house-2025-{filing_id}.pdf",
    )


def test_option_exercise_keeps_reported_range_and_context():
    result = filing("20030630")
    assert result.member_name == "Hon. Nancy Pelosi"
    assert len(result.transactions) == 2
    broadcom, fund = result.transactions
    assert (broadcom.owner_code, broadcom.ticker, broadcom.action) == ("SP", "AVGO", "Purchase")
    assert (broadcom.amount_min_usd, broadcom.amount_max_usd) == (1_000_001, 5_000_000)
    assert "Exercised 200 call options" in broadcom.description
    assert (fund.amount_min_usd, fund.amount_max_usd) == (15_001, 50_000)
    assert fund.comments == "Loss of $28,948 on sale."


def test_repeated_treasury_rows_are_not_collapsed(tmp_path):
    result = filing("20030711")
    assert len(result.transactions) == 5
    treasury = result.transactions[2:]
    assert [tx.asset_name for tx in treasury] == ["US Treasury Bill"] * 3
    assert [tx.ticker for tx in treasury] == [None] * 3
    assert [tx.trade_date for tx in treasury] == ["2025-07-15", "2025-07-15", "2025-07-14"]
    assert [(tx.amount_min_usd, tx.amount_max_usd) for tx in treasury] == [(100_001, 250_000)] * 3

    with connect(tmp_path / "test.sqlite3") as db:
        init_schema(db)
        replace_filing(db, result)
        replace_filing(db, result)
        stored = list_transactions(db)
    assert len(stored) == 5
    assert sorted(row["row_number"] for row in stored) == [1, 2, 3, 4, 5]


def test_incomplete_amount_range_fails_closed():
    text = (FIXTURES / "house-2025-20030711.txt").read_text()
    text = text.replace("$250,000\nF S: New", "F S: New", 1)
    with pytest.raises(ParseError, match="incomplete amount range"):
        parse_house_ptr_text(
            text,
            source_url="https://example.invalid/source.pdf",
            source_sha256="fixture-backed-source-hash",
            raw_filename="source.pdf",
        )


def test_historical_snapshot_starts_without_network(tmp_path):
    path = tmp_path / "offline.sqlite3"
    bootstrap(path, SNAPSHOT_PATH)
    with connect(path) as db:
        summary = overview(db)
        rows = list_transactions(db)
    assert (summary["filing_count"], summary["transaction_count"]) == (2, 7)
    assert all(row["source_url"].startswith("https://disclosures-clerk.house.gov/") for row in rows)
