"""Compressed evidence packets and the shared local data budget."""

import json
import os
from pathlib import Path
import zlib

from .db import connect

DATA_LIMIT = 20_000_000_000


def encode_packet(value) -> bytes:
    return zlib.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def decode_packet(value: str | bytes):
    try:
        return json.loads(zlib.decompress(value) if isinstance(value, bytes) else value)
    except zlib.error as exc:
        raise ValueError("An evidence packet could not be decompressed") from exc


def data_bytes(directory: Path) -> int:
    total = 0
    for root, _, filenames in os.walk(directory, followlinks=False):
        for filename in filenames:
            path = Path(root) / filename
            try:
                if path.is_file() and not path.is_symlink():
                    total += path.stat().st_size
            except FileNotFoundError:
                continue
    return total


def has_room(path: Path, payload_bytes: int) -> bool:
    # Leave room for SQLite's page allocation and write-ahead log as well as the payload.
    return data_bytes(path.parent) + 1_000_000 + 2 * payload_bytes <= DATA_LIMIT


def compress_older_packets(path: Path) -> int:
    packed = 0
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        for table, column in (("argus_research_log", "answer"), ("argus_watch_leads", "source")):
            rows = db.execute(f"SELECT rowid, {column} FROM {table} WHERE typeof({column}) = 'text' LIMIT 256").fetchall()
            db.executemany(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", (
                (encode_packet(decode_packet(row[column])), row["rowid"]) for row in rows
            ))
            packed += len(rows)
    return packed
