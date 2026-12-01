"""SQLite storage for source-backed filings and disclosed transactions."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Iterator

from .parser import Filing


ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
SNAPSHOT_PATH = DATA_DIR / "snapshots" / "stage01.json"
DEFAULT_DB_PATH = DATA_DIR / "capitol.sqlite3"


@contextmanager
def connect(path: Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA journal_mode = WAL")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_schema(db: sqlite3.Connection) -> None:
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS filings (
            filing_id TEXT PRIMARY KEY,
            member_name TEXT NOT NULL,
            state_district TEXT NOT NULL,
            signed_date TEXT,
            source_url TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            raw_filename TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY,
            filing_id TEXT NOT NULL REFERENCES filings(filing_id) ON DELETE CASCADE,
            row_number INTEGER NOT NULL,
            owner_code TEXT,
            asset_name TEXT NOT NULL,
            asset_type_code TEXT NOT NULL,
            ticker TEXT,
            action TEXT NOT NULL CHECK (action IN ('Purchase', 'Sale', 'Exchange')),
            trade_date TEXT NOT NULL,
            notification_date TEXT NOT NULL,
            amount_min_usd INTEGER NOT NULL,
            amount_max_usd INTEGER NOT NULL,
            description TEXT,
            comments TEXT,
            UNIQUE (filing_id, row_number)
        );
        CREATE INDEX IF NOT EXISTS idx_transactions_trade_date ON transactions(trade_date DESC);
        CREATE INDEX IF NOT EXISTS idx_transactions_asset ON transactions(asset_name);
        """
    )


def replace_filing(db: sqlite3.Connection, filing: Filing | dict) -> None:
    data = filing.to_dict() if isinstance(filing, Filing) else filing
    with db:
        db.execute(
            """
            INSERT INTO filings (
                filing_id, member_name, state_district, signed_date,
                source_url, source_sha256, raw_filename
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(filing_id) DO UPDATE SET
                member_name=excluded.member_name,
                state_district=excluded.state_district,
                signed_date=excluded.signed_date,
                source_url=excluded.source_url,
                source_sha256=excluded.source_sha256,
                raw_filename=excluded.raw_filename
            """,
            tuple(data[key] for key in (
                "filing_id", "member_name", "state_district", "signed_date",
                "source_url", "source_sha256", "raw_filename"
            )),
        )
        db.execute("DELETE FROM transactions WHERE filing_id = ?", (data["filing_id"],))
        for tx in data["transactions"]:
            db.execute(
                """
                INSERT INTO transactions (
                    filing_id, row_number, owner_code, asset_name, asset_type_code,
                    ticker, action, trade_date, notification_date, amount_min_usd,
                    amount_max_usd, description, comments
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (data["filing_id"],) + tuple(tx.get(key) for key in (
                    "row_number", "owner_code", "asset_name", "asset_type_code",
                    "ticker", "action", "trade_date", "notification_date",
                    "amount_min_usd", "amount_max_usd", "description", "comments"
                )),
            )


def bootstrap(path: Path = DEFAULT_DB_PATH, snapshot_path: Path = SNAPSHOT_PATH) -> None:
    with connect(path) as db:
        init_schema(db)
        if db.execute("SELECT COUNT(*) FROM filings").fetchone()[0] == 0 and snapshot_path.exists():
            snapshot = json.loads(snapshot_path.read_text())
            for filing in snapshot["filings"]:
                replace_filing(db, filing)


def export_snapshot(db: sqlite3.Connection, path: Path = SNAPSHOT_PATH) -> None:
    filings = []
    for row in db.execute("SELECT * FROM filings ORDER BY filing_id"):
        filing = dict(row)
        filing["transactions"] = [
            {key: value for key, value in dict(tx).items() if key not in ("id", "filing_id")}
            for tx in db.execute(
                "SELECT * FROM transactions WHERE filing_id = ? ORDER BY row_number", (filing["filing_id"],)
            )
        ]
        filings.append(filing)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"kind": "historical_house_ptr_sample", "filings": filings}, indent=2) + "\n")


def overview(db: sqlite3.Connection) -> dict:
    filing_count = db.execute("SELECT COUNT(*) FROM filings").fetchone()[0]
    transaction_count = db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    member_count = db.execute("SELECT COUNT(DISTINCT member_name) FROM filings").fetchone()[0]
    latest_trade_date = db.execute("SELECT MAX(trade_date) FROM transactions").fetchone()[0]
    return {
        "filing_count": filing_count,
        "transaction_count": transaction_count,
        "member_count": member_count,
        "latest_trade_date": latest_trade_date,
        "sample_label": "Historical House PTR sample · 2025",
        "coverage_note": "This is a small, source-backed sample. It is not a complete or live feed.",
    }


def list_filings(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        """
        SELECT f.*, COUNT(t.id) AS transaction_count
        FROM filings f LEFT JOIN transactions t ON t.filing_id = f.filing_id
        GROUP BY f.filing_id ORDER BY f.signed_date DESC, f.filing_id DESC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def list_transactions(
    db: sqlite3.Connection, *, search: str = "", member: str = "", action: str = "", trade_year: int | None = None
) -> list[dict]:
    where = []
    args: list[str] = []
    if search.strip():
        where.append("(t.asset_name LIKE ? OR COALESCE(t.ticker, '') LIKE ? OR f.member_name LIKE ? OR f.filing_id LIKE ?)")
        term = f"%{search.strip()}%"
        args.extend([term] * 4)
    if member:
        where.append("f.member_name = ?")
        args.append(member)
    if action:
        where.append("t.action = ?")
        args.append(action)
    if trade_year:
        where.append("t.trade_date >= ? AND t.trade_date < ?")
        args.extend((f"{trade_year:04d}-01-01", f"{trade_year + 1:04d}-01-01"))
    clause = "WHERE " + " AND ".join(where) if where else ""
    rows = db.execute(
        f"""
        SELECT t.*, f.member_name, f.state_district, f.source_url,
               f.source_sha256, f.raw_filename, f.signed_date
        FROM transactions t JOIN filings f ON f.filing_id = t.filing_id
        {clause}
        ORDER BY t.trade_date DESC, f.filing_id DESC, t.row_number
        """,
        args,
    ).fetchall()
    return [dict(row) for row in rows]


def pack_row(row: dict) -> dict:
    return {key: row[key] for key in (
        "filing_id", "row_number", "member_name", "asset_name", "ticker", "asset_type_code",
        "action", "trade_date", "amount_min_usd", "amount_max_usd", "source_url", "description", "comments",
    )}
