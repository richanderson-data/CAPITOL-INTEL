import json

import httpx

from app import argus_public_search, thread_context


def test_contracts_keep_exact_recipient_and_label_performance_date(monkeypatch):
    original_client = httpx.Client
    def respond(request):
        payload = json.loads(request.content)
        assert payload["filters"]["award_type_codes"] == ["A", "B", "C", "D"]
        return httpx.Response(200, json={"results": [
            {"Recipient Name": "Example Corporation", "Award ID": "AWD12345", "generated_internal_id": "CONT_AWD_12345",
             "Start Date": "2025-04-02", "Award Amount": 1200000, "Awarding Agency": "Test agency", "Recipient UEI": "UEIEXAMPLE"},
            {"Recipient Name": "Example Subsidiary", "Award ID": "AWD99999", "generated_internal_id": "CONT_AWD_99999",
             "Start Date": "2025-04-02", "Award Amount": 5000000},
        ]})
    monkeypatch.setattr(thread_context.httpx, "Client",
        lambda **options: original_client(transport=httpx.MockTransport(respond), **options))
    sources = thread_context.contract_awards("Example Corporation", "2025-01-01", "2025-12-31")
    assert len(sources) == 1
    source = sources[0]
    assert source["published"] is None
    assert source["event_date"] == "2025-04-02"
    assert source["date_basis"] == "Recorded contract performance start"
    assert source["record_id"] == "CONT_AWD_12345"
    assert "performance start date" in source["excerpt"]
    assert "$1,200,000.00" in source["excerpt"]
    assert source["relationships"][0]["type"] == "contract"
    assert source["entities"][0]["id"] == "issuer:" + thread_context.issuer_name("Example Corporation")
    assert source["url"] == "https://www.usaspending.gov/award/CONT_AWD_12345"


def test_legislation_context_rejects_nonofficial_and_unrelated_pages(monkeypatch):
    matches = [
        argus_public_search.SearchMatch("Sponsored article", "https://example.org/bill/123", ""),
        argus_public_search.SearchMatch("Bill 123", "https://www.congress.gov/bill/119th-congress/house-bill/123", ""),
    ]
    fetched = []
    def search(query):
        assert "site:congress.gov/bill" in query
        return matches
    monkeypatch.setattr(argus_public_search, "bing", search)
    monkeypatch.setattr(argus_public_search, "duckduckgo", search)
    def fetch(url):
        fetched.append(url)
        return url, ("<p>Alex Example introduced a proposal concerning Example Corporation on March 3, 2025. "
                     "The bill was referred to the committee for consideration and the record retains its original text.</p>")
    monkeypatch.setattr(argus_public_search, "fetch_page", fetch)
    records, coverage = thread_context.targeted_pages("legislation", "Example proposal", ["Alex Example"], ["Example Corporation"], 2025)
    assert len(fetched) == 1 and fetched[0].startswith("https://www.congress.gov/")
    assert len(records) == 1 and coverage["status"] == "retrieved"
    assert records[0]["published"] is None
    assert any(link["type"] == "legislation" for link in records[0]["relationships"])
    assert any(entity["id"] == "bill:119:house-bill:123" for entity in records[0]["entities"])


def test_publication_metadata_is_distinct_from_event_and_modified_dates():
    html = '<meta property="article:published_time" content="2025-03-12T08:00:00Z">'
    html += '<script type="application/ld+json">{"dateModified":"2025-04-20","datePublished":"2025-03-12"}</script>'
    html += '<p>The contract was awarded on March 8, 2025.</p>'
    assert thread_context.publication_metadata(html) == "2025-03-12"
    assert thread_context.publication_metadata(html + '<meta itemprop="datePublished" content="2025-03-14">') is None
