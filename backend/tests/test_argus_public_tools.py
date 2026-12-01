from datetime import datetime, timezone

from fastapi.testclient import TestClient
import pytest

from app import argus, argus_public_search as web, argus_tools
from app.main import app


@pytest.mark.parametrize("question", ["whats the day today", "What's the date today?", "What day is it?",
                                      "What day of the week is today?", "What's today's date?"])
def test_clock_uses_the_requested_timezone(question):
    instant = datetime(2026, 11, 29, 1, 7, tzinfo=timezone.utc)
    answer = argus_tools.local_answer(question, "America/Chicago", now=instant)
    assert answer["summary"] == "Today is Saturday, November 28, 2026."
    assert answer["origin"] == "Local clock · America/Chicago"


def test_financial_conversion_and_clock_do_not_need_web_or_ollama(monkeypatch):
    def unexpected():
        raise AssertionError("Local utilities do not need an installed model")

    monkeypatch.setattr(argus, "installed_models", unexpected)
    with TestClient(app) as client:
        clock = client.post("/api/argus/ask", json={"question": "whats the day today", "time_zone": "America/Chicago"}).json()
        conversion = client.post("/api/argus/ask", json={"question": "How many basis points is 0.25%?"}).json()
    assert clock["summary"].startswith("Today is ")
    assert "25 basis points" in conversion["summary"]


@pytest.mark.parametrize("question", ["who is the ceo of nvidia", "Who's NVIDIA's CEO?", "CEO of NVDA", "who runs Nvidia?"])
def test_company_aliases_read_live_official_name_instead_of_model_memory(question, monkeypatch):
    def unexpected():
        raise AssertionError("A direct official lookup should not need Ollama")

    monkeypatch.setattr(argus, "installed_models", unexpected)
    monkeypatch.setattr(argus_tools, "get_public", lambda _: b"""
        <h1>Management Team</h1><h2>Founders</h2><p>Example Executive, Founder, President and CEO</p>""")
    with TestClient(app) as client:
        answer = client.post("/api/argus/ask", json={"question": question, "model": "qwen3.5:9b", "use_web": True}).json()
    assert answer["summary"] == "Example Executive is the CEO of NVIDIA."
    assert answer["web"]["sources"][0]["url"].startswith("https://investor.nvidia.com/")
    assert answer["model"] is None


def test_public_page_retrieval_rejects_private_dns_entries(monkeypatch):
    assert web.public_url("https://127.0.0.1/private") == ""
    assert web.public_url("https://foo:pass@example.com/") == ""
    assert web.public_url("https://example.com#section") == "https://example.com/"
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda *_, **__: [(2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="public addresses"):
        web.resolved_public_ip("example.com")


def test_unlisted_company_name_is_a_search_hint_and_not_the_answer(monkeypatch):
    monkeypatch.setattr(argus_tools, "issuer_ceo", lambda _: None)
    monkeypatch.setattr(argus_tools, "leadership_hint", lambda _: "Person From Registry")
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])
    calls = []

    def search(query, **_):
        calls.append(query)
        source = dict(id=1, title="Search result", publisher="Example search", url="https://example.com/",
                      excerpt="Person From Registry is CEO.", kind="Search result", published=None)
        return {"query": query, "sources": [source], "unavailable": [], "retrieved_at": "2026-11-28T18:30:00+00:00"}

    monkeypatch.setattr(argus.argus_web, "search", search)
    with TestClient(app) as client:
        answer = client.post("/api/argus/ask", json={"question": "Who is the CEO of Example Company?", "use_web": True}).json()
    assert calls == ["Example Company Person From Registry CEO leadership"]
    assert answer["status"] == "no_match"
    assert answer["web"]["claims"] == []
    assert "couldn’t verify" in answer["summary"]
