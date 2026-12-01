from datetime import date
from time import time

import httpx
from fastapi.testclient import TestClient

from app import argus, argus_jobs, argus_watch, argus_web
from app.db import connect
from app.main import app


def archived_plan(**overrides):
    data = dict(intent="records", members=["Mike Collins"], assets=[], filing_id=None,
                action="Purchase", trade_period=None, house_code="CT")
    return argus.Plan(**{**data, **overrides})


def test_archive_only_request_with_web_enabled_does_not_send_search_terms(monkeypatch):
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])
    monkeypatch.setattr(argus, "query_plan", lambda _: archived_plan())

    def unexpected_search(*args, **kwargs):
        raise AssertionError("A local archive question should never trigger a public lookup")

    monkeypatch.setattr(argus_web, "search", unexpected_search)
    with TestClient(app) as client:
        answer = client.post("/api/argus/ask", json={"question": "What crypto did Mike Collins buy?", "use_web": True}).json()
    assert "web" not in answer
    assert {row["filing_id"] for row in answer["records"]} == {"20030622", "20030692"}


def test_research_rejects_invalid_citations_and_keeps_packet_after_restart(monkeypatch):
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])
    monkeypatch.setattr(argus, "query_plan", lambda _: archived_plan(web_query="stock act rules"))
    source = {"id": 1, "kind": "Official reference", "publisher": "GPO", "title": "STOCK Act", "excerpt": "Within 45 days.",
              "url": "https://www.govinfo.gov/example", "published": "2012-04-04"}
    monkeypatch.setattr(argus_web, "search", lambda query, **_: {
        "query": query, "sources": [source], "unavailable": ["Federal Register"], "retrieved_at": "2026-06-01T12:00:00+00:00",
    })
    monkeypatch.setattr(argus, "ollama_request", lambda *_: {"message": {"content": """{"claims":[
        {"text":"Disclose within 45 days.","sources":[1]},
        {"text":"Disclose within 90 days.","sources":[1]},
        {"text":"This cites a nonexistent source.","sources":[1,9]}]}"""}})

    with TestClient(app) as client:
        result = client.post("/api/argus/ask", json={"question": "What did Mike Collins buy and what are the reporting rules?",
                                                    "use_web": True, "save": True})
        assert result.status_code == 200
        answer = result.json()
        assert answer["matched_count"] == 2
        assert answer["web"]["claims"] == [{"text": "Disclose within 45 days.", "sources": [1], "assessment": "Official source cited"}]
        assert answer["web"]["unavailable"] == ["Federal Register"]
        note_id = answer.pop("saved_id")

    with TestClient(app) as client:
        assert client.get("/api/argus/log").json()["entries"][0]["evidence_count"] == 3
        note = client.get(f"/api/argus/log/{note_id}").json()
        assert note["answer"] == answer
        assert note["current_archive"]


def test_public_lookup_degrades_if_ollama_or_a_provider_is_unavailable(monkeypatch):
    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(argus, "installed_models", lambda: [])
    monkeypatch.setattr(argus_web, "official_reference", unavailable)
    monkeypatch.setattr(argus_web, "federal_register", lambda _: [])
    monkeypatch.setattr(argus_web, "discover_public", lambda _: [])
    monkeypatch.setattr(argus_web, "wikipedia", lambda _: [argus_web.Source(
        "An ETF", "Wikipedia", "https://en.wikipedia.org/wiki/Exchange-traded_fund", "An ETF can trade on a stock exchange.", "Background",
    )])
    with TestClient(app) as client:
        result = client.post("/api/argus/ask", json={"question": "What is an ETF?", "use_web": True})
    assert result.status_code == 200
    research = result.json()["web"]
    assert len(research["sources"]) == 1
    assert research["claims"] == []
    assert research["unavailable"] == ["Official references"]


def test_claim_check_preserves_deadline_triggers_and_proposal_status():
    deadline = {"kind": "Official reference", "title": "House financial disclosure", "excerpt": (
        "Use the earlier of these two dates: 30 days from being made aware of the transaction, or 45 days from the transaction."
    )}
    assert not argus.supported_claim("There is a 30 to 45 days reporting window.", [deadline])
    assert argus.supported_claim("File by the earlier of 30 days after notice or 45 days after the transaction.", [deadline])
    proposal = {"kind": "Proposed Rule", "title": "Disclosure proposal", "excerpt": "The agency proposes disclosures."}
    assert not argus.supported_claim("The agency requires disclosures.", [proposal])
    assert argus.supported_claim("The proposed rule would require disclosures.", [proposal])


def test_general_public_questions_reach_web_search_without_a_plan_query(monkeypatch):
    monkeypatch.setattr(argus, "installed_models", lambda: ["qwen2.5:7b"])
    monkeypatch.setattr(argus, "query_plan", lambda _: archived_plan(
        intent="unsupported", members=[], action="", house_code="", web_query=None,
    ))
    calls = []

    def search(query, **_):
        calls.append(query)
        return {"query": query, "sources": [], "unavailable": [], "retrieved_at": "2026-06-01T12:00:00+00:00"}

    monkeypatch.setattr(argus_web, "search", search)
    with TestClient(app) as client:
        answer = client.post("/api/argus/ask", json={"question": "What is the weather in Paris?", "use_web": True,
                                                    "previous_question": "What is a congressional trading disclosure?"}).json()
    assert calls == ["What is the weather in Paris"]
    assert answer["web"]["sources"] == []
    assert "didn’t find" in answer["summary"]


def test_watches_require_all_terms_deduplicate_and_preserve_earlier_leads(monkeypatch):
    monkeypatch.setattr(argus_jobs, "check_due", lambda _: False)
    monkeypatch.setattr(argus_jobs, "check_maintenance_due", lambda *_: False)
    today = date.today().isoformat()
    match = argus_web.Source("Congress reviews stock trading", "News publisher", "https://news.google.com/example", "", "News headline", today)
    partial = argus_web.Source("Stock trading update", "Federal Register", "https://www.federalregister.gov/example", "A new notice.", "Notice", today)
    monkeypatch.setattr(argus_watch, "news_headlines", lambda *_: [match])
    monkeypatch.setattr(argus_watch, "federal_register", lambda _: [partial])

    with TestClient(app) as client:
        params = {"terms": ["Congress", "Stock trading"]}
        response = client.post("/api/argus/watches", json=params)
        assert response.status_code == 201
        watch_id = response.json()["id"]
        assert client.post("/api/argus/watches", json=params).status_code == 409
        assert not argus_watch.check_due(argus_jobs.JOBS_DB)
        assert client.post("/api/argus/watches/refresh", json={}).json()["queued"] == 1
        assert argus_watch.check_due(argus_jobs.JOBS_DB)
        assert client.patch("/api/argus/maintenance", json={"automatic": True}).status_code == 200
        with connect(argus_jobs.JOBS_DB) as db:
            db.execute("UPDATE argus_watches SET next_run = ? WHERE id = ?", (time() - 1, watch_id))
        assert argus_watch.check_due(argus_jobs.JOBS_DB)
        assert client.patch(f"/api/argus/watches/{watch_id}", json={"enabled": False}).status_code == 200
        assert not argus_watch.check_due(argus_jobs.JOBS_DB)
        snapshot = client.get("/api/argus/watches").json()
        assert snapshot["activity"] == [["congress", 1], ["stock trading", 1]]
        assert [lead["source"]["title"] for lead in snapshot["leads"]] == [match.title]


def test_research_instructions_do_not_make_irrelevant_pages_citable(monkeypatch):
    fed = argus_web.Source('Federal Reserve publishes bank reserve survey', 'Federal Reserve',
                           'https://www.federalreserve.gov/survey', 'Banks report strategies for managing reserves.',
                           'Official public page', '2026-11-20')
    noise = argus_web.Source('Free text summarizer', 'Unrelated tools', 'https://example.com/summarize',
                             'Summarize original sources and cite recent research.', 'Public page')
    official_noise = argus_web.Source('Original sources for a census report', 'Unrelated agency',
                                     'https://www.census.gov/example', 'Summarize this report.', 'Official public page')
    for provider in ('official_reference', 'wikipedia', 'federal_register', 'news_headlines'):
        monkeypatch.setattr(argus_web, provider, lambda *_args, **_kwargs: [])
    monkeypatch.setattr(argus_web, 'discover_public', lambda _: [noise, official_noise])
    monkeypatch.setattr(argus_web, 'publisher_news', lambda _: [fed])
    result = argus_web.search('Summarize recent Federal Reserve press releases, citing the original sources', recent=True)
    assert [source['url'] for source in result['sources']] == [fed.url]
