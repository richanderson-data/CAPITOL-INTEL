from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from app import market


def test_price_source_cache_fingerprint_and_security_validation(monkeypatch, tmp_path):
    monkeypatch.setattr(market, "MARKET_DIR", tmp_path / "market")
    monkeypatch.setattr(market, "DATA_DIR", tmp_path)
    client = httpx.Client
    seen = []
    data = {"chart": {"result": [{"meta": {"symbol": "AAA", "currency": "USD", "instrumentType": "EQUITY"},
        "timestamp": [int((datetime(2021, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).timestamp()) for i in range(30)],
        "indicators": {"adjclose": [{"adjclose": [100 + i for i in range(30)]}]}}]}}
    def respond(request):
        seen.append(str(request.url))
        return httpx.Response(200, json=data)
    monkeypatch.setattr(market.httpx, "Client", lambda **args: client(transport=httpx.MockTransport(respond), **args))
    first = market.prices("AAA", "2021-01-01", "2022-01-01")
    second = market.prices("AAA", "2021-01-01", "2022-01-01", online=False)
    assert first == second and len(seen) == 1
    assert len(first["rows"]) == 30 and first["sha256"] == market.fingerprint(first["rows"])
    data["chart"]["result"][0]["meta"]["currency"] = "EUR"
    with pytest.raises(ValueError, match="USD security"):
        market.prices("AAA", "2021-01-02", "2022-01-01")
    with pytest.raises(ValueError, match="symbol"):
        market.prices("../secret", "2021-01-01", "2022-01-01")
