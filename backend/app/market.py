"""Bounded, cached historical adjusted closes for research event studies."""
from datetime import date, datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import httpx

from .argus_public_search import HEADERS, bounded_read
from .argus_storage import has_room
from .db import DATA_DIR

MARKET_DIR = DATA_DIR / "market"
SYMBOL = re.compile(r"^[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,3})?$")


def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def prices(symbol, start, end, online=True):
    symbol = symbol.upper()
    if not SYMBOL.fullmatch(symbol):
        raise ValueError("Unsupported listed stock symbol")
    date.fromisoformat(start)
    date.fromisoformat(end)
    path = MARKET_DIR / f"{symbol}-{start}-{end}.json.gz"
    if path.is_file():
        try:
            packet = json.loads(gzip.decompress(path.read_bytes()))
            if (packet["symbol"] == symbol and packet["start"] == start and packet["end"] == end
                    and packet["sha256"] == fingerprint(packet["rows"])):
                return packet
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if not online:
        raise ValueError("Historical prices are not cached for this symbol and window")
    yahoo_symbol = symbol.replace(".", "-")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}"
    seconds = lambda day: int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
    with httpx.Client(timeout=httpx.Timeout(12, connect=3), trust_env=False, headers=HEADERS) as client:
        with client.stream("GET", url, params={"period1": seconds(start), "period2": seconds(end), "interval": "1d", "events": "div,splits"}) as response:
            response.raise_for_status()
            source_url = str(response.request.url)
            data = json.loads(bounded_read(response, 2_000_000))
    result = data["chart"]["result"][0]
    meta = result["meta"]
    expected = "ETF" if symbol == "SPY" else "EQUITY"
    if meta.get("symbol", "").upper() != yahoo_symbol or meta.get("currency") != "USD" or meta.get("instrumentType") != expected:
        raise ValueError("The price source did not confirm the expected USD security")
    timestamps, values = result["timestamp"], result["indicators"]["adjclose"][0]["adjclose"]
    if len(timestamps) != len(values):
        raise ValueError("Price timestamps and values differ")
    observed = {}
    for timestamp, value in zip(timestamps, values):
        day = datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()
        if value is not None and math.isfinite(value) and value > 0 and start <= day < end and day < date.today().isoformat():
            if day in observed and observed[day] != value:
                raise ValueError("Conflicting closing prices for the same date")
            observed[day] = value
    rows = [{"date": day, "close": observed[day]} for day in sorted(observed)]
    if len(rows) < 25:
        raise ValueError("Too few valid completed market sessions")
    packet = dict(schema=1, symbol=symbol, start=start, end=end, rows=rows, sha256=fingerprint(rows),
                  source_url=source_url, provider="Yahoo Finance chart", currency="USD", instrument=expected,
                  retrieved_at=datetime.now(timezone.utc).isoformat(), adjustment="Provider-adjusted daily closing prices")
    payload = gzip.compress(json.dumps(packet, separators=(",", ":")).encode(), mtime=0)
    if not has_room(DATA_DIR / "argus-jobs.sqlite3", len(payload)):
        raise ValueError("The shared data budget has been reached")
    MARKET_DIR.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=MARKET_DIR, delete=False) as target:
        target.write(payload)
        temporary = Path(target.name)
    temporary.replace(path)
    return packet
