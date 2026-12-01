import httpx
import pytest

from app import thread_company as company
from app import thread_context

collect_context = thread_context.collect_context


@pytest.fixture(autouse=True)
def isolate_company_fallback(monkeypatch):
    from app import thread_company_fallback
    monkeypatch.setattr(thread_company_fallback, "financial_context", lambda *args: {
        "sources": [], "coverage": {"family": "financials", "status": "no_match", "retrieved": 0}})


def columns(*records):
    fields = ("accessionNumber", "filingDate", "reportDate", "form", "primaryDocument", "items")
    return {key: [row.get(key, "") for row in records] for key in fields}


def row(number, day, form="8-K", **extra):
    return dict(accessionNumber=f"0000123456-25-{number:06}", filingDate=day, reportDate="2024-12-31",
                form=form, primaryDocument=f"notice{number}.htm", items="2.02,9.01", **extra)


def issuer_packet(recent=None, files=None):
    return {"cik": "0000123456", "name": "EXAMPLE CORP", "filings": {
        "recent": recent or columns(row(1, "2025-02-01"), row(2, "2025-03-01", "10-K")), "files": files or []}}


def test_issuer_resolution_requires_unique_exact_legal_name_and_confirmed_cik(monkeypatch):
    hits = [{"_source": {"display_names": ["Example Subsidiary Corp  (EXS)  (CIK 0000999999)"], "ciks": ["0000999999"]}},
            {"_source": {"display_names": ["EXAMPLE CORP  (EXM)  (CIK 0000123456)"], "ciks": ["0000123456"]}}]
    def read(url, parameters=()):
        return {"hits": {"hits": hits}} if "search-index" in url else issuer_packet()
    monkeypatch.setattr(company, "read_json", read)
    packet, status = company.resolve_issuer("Example Corporation", "2025-01-01", "2025-12-31")
    assert packet["cik"] == "0000123456" and status == "matched"
    hits.append({"_source": {"display_names": ["Example Corp  (EX2)  (CIK 0000111111)"], "ciks": ["0000111111"]}})
    assert company.resolve_issuer("Example Corporation", "2025-01-01", "2025-12-31") == (None, "ambiguous_issuer")
    assert company.company_key("Eli Lilly & Co") == company.company_key("Eli Lilly and Company")
    assert company.company_key("Example Subsidiary Corp") != company.company_key("Example Corporation")


def test_blocked_documents_preserve_verified_metadata_and_separate_report_period(monkeypatch):
    monkeypatch.setattr(company, "resolve_issuer", lambda *args: (issuer_packet(), "matched"))
    reads = []
    def blocked(url):
        reads.append(url)
        response = httpx.Response(403, request=httpx.Request("GET", url))
        response.raise_for_status()
    monkeypatch.setattr(company.argus_public_search, "fetch_page", blocked)
    packet = company.company_context("Example Corporation", "2025-01-01", "2025-12-31")
    assert len(reads) == 1
    assert len(packet["sources"]) == 2
    for source in packet["sources"]:
        assert source["content_status"] == "metadata_only"
        assert "document text was not read" in source["excerpt"]
        assert source["published"] != source["report_period"]
        assert "event_date" not in source
        assert source["url"].startswith("https://data.sec.gov/submissions/CIK0000123456.json#")
        assert source["relationships"][0]["from_id"] == "issuer:example corp"
    assert all(item["status"] == "metadata_only" and item["documents_read"] == 0
               for item in packet["coverage"] if item["family"] != "financials")


def test_historical_indices_have_bounded_reads_and_correct_citations(monkeypatch):
    files = [{"name": f"CIK0000123456-submissions-{i:03}.json", "filingFrom": "2021-01-01", "filingTo": "2021-12-31"}
             for i in (1, 2, 3)]
    monkeypatch.setattr(company, "resolve_issuer", lambda *args: (issuer_packet(files=files), "matched"))
    requests = []
    def historical(url):
        requests.append(url)
        return columns(row(len(requests), "2021-04-02", "10-K"))
    monkeypatch.setattr(company, "read_json", historical)
    monkeypatch.setattr(company.argus_public_search, "fetch_page", lambda url: (url,
        "<p>Example Corporation filed its annual financial report. The company describes its operations, "
        "financial statements and the accounting period covered by the report in the original document.</p>"))
    result = company.company_context("Example Corporation", "2021-01-01", "2021-12-31")
    assert len(requests) == 2
    assert len(result["sources"]) == 2
    assert all(s["url"].split("#")[0] in requests for s in result["sources"])
    assert all(s["content_status"] == "document_read" for s in result["sources"])
    assert all(item["incomplete"] for item in result["coverage"] if item["family"] != "financials")


def test_malformed_rows_and_outside_window_records_are_excluded(monkeypatch):
    malformed = columns(row(1, "2025-03-01"), row(2, "2024-02-01"),
                        {**row(3, "2025-03-01"), "primaryDocument": "../../outside.htm"},
                        {**row(4, "2025-03-01"), "accessionNumber": "bad"})
    monkeypatch.setattr(company, "resolve_issuer", lambda *args: (issuer_packet(recent=malformed), "matched"))
    monkeypatch.setattr(company.argus_public_search, "fetch_page", lambda url: ("https://unrelated.example/", "<p>Example Corporation announces a payment.</p>"))
    packet = company.company_context("Example Corporation", "2025-01-01", "2025-12-31")
    assert len(packet["sources"]) == 1
    assert packet["sources"][0]["content_status"] == "metadata_only"
    assert company.filing_rows({"accessionNumber": ["one"], "form": [], "filingDate": [], "primaryDocument": []}) == []


def test_collect_context_uses_sec_and_does_not_repeat_general_filing_search(monkeypatch):
    from app import thread_government
    monkeypatch.setattr(thread_government, "government_context", lambda *args: {"sources": [], "coverage": []})
    searched = []
    def pages(family, *args):
        searched.append(family)
        return [], {"family": family, "retrieved": 0, "status": "no_match"}
    monkeypatch.setattr(thread_context, "targeted_pages", pages)
    monkeypatch.setattr(thread_context, "contract_awards", lambda *args: [])
    monkeypatch.setattr(company, "company_context", lambda *args: {
        "sources": [{"title": "Example filing"}], "coverage": [
            {"family": family, "status": "metadata_only", "retrieved": 2, "documents_read": 0}
            for family in ("company", "announcements")]})
    result = collect_context("Example Corporation", [{"company_hint": "Example Corporation"}], 2025)
    assert "company" not in searched
    assert len(result["sources"]) == 1
    assert len([item for item in result["coverage"] if item["family"] == "announcements"]) == 1
    assert {item["family"]: item["status"] for item in result["coverage"]}["company"] == "metadata_only"


def test_metadata_is_not_used_as_read_document_text_for_relationship_checks():
    from app.thread_verification import verify_case
    records = [
        {"id": 1, "title": "Example Corporation", "kind": "House transaction", "url": "https://example.gov/ptr",
         "filing": {"filing_id": "20000001", "row": 1}, "published": "2025-02-01",
         "excerpt": "Alex Example reported a purchase of Example Corporation on 2025-02-01, in the disclosed range $1,001–$15,000."},
        {"id": 2, "title": "SEC index", "kind": "Filed public record", "url": "https://data.sec.gov/submissions/CIK0000123456.json",
         "content_status": "metadata_only", "excerpt": "Metadata mentions House filing ID 20000001, with original document text unavailable."},
    ]
    checked = verify_case("Example Corporation trades", records, {})
    assert any(c["title"] == "Read the original company filing text" and c["status"] == "unresolved" and c["sources"] == [2]
               for c in checked["evidence_checks"])
    assert not any(c["title"] == "Check for a direct public reference to a House filing" for c in checked["evidence_checks"])
