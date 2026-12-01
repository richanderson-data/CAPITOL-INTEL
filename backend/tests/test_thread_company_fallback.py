import httpx

from app import thread_company_fallback as fallback


def filing():
    return dict(record_id="0000950170-25-010491", published="2025-01-29", form="10-Q", report_period="2024-12-31",
                document_url="https://www.sec.gov/Archives/edgar/data/789019/filing.htm")


def observation(value, **changes):
    return {"accn": filing()["record_id"], "filed": "2025-01-29", "form": "10-Q", "start": "2024-10-01",
            "end": "2024-12-31", "val": value, "fy": 2025, "fp": "Q2", **changes}


def packet():
    return {"cik": 789019, "entityName": "MICROSOFT CORP", "facts": {"us-gaap": {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
            observation(69632000000), observation(135217000000, start="2024-07-01"),
            observation(62020000000, start="2023-10-01", end="2023-12-31"),
            observation(1, accn="wrong"), observation(2, filed="2025-02-01")]}},
        "NetIncomeLoss": {"units": {"USD": [observation(24108000000)]}},
    }}}


def test_financial_facts_match_accession_dates_units_and_quarter(monkeypatch):
    monkeypatch.setattr(fallback, "read_json", lambda url: packet())
    result = fallback.financial_context("Microsoft Corporation", "0000789019", [filing()])
    source, = result["sources"]
    assert result["coverage"]["status"] == "structured_data"
    assert source["content_status"] == "structured_data"
    assert [m["value"] for m in source["metrics"]] == ["69632000000", "24108000000"]
    assert all(m["start"] == "2024-10-01" and m["unit"] == "USD" for m in source["metrics"])
    assert "$69,632,000,000.00" in source["excerpt"] and "2024-10-01 through 2024-12-31" in source["excerpt"]
    assert source["event_date"] == "2025-01-29" and source["report_period"] == "2024-12-31"
    assert source["relationships"][0]["type"] == "reports-financials"


def test_conflicting_values_and_wrong_issuer_cannot_supply_a_number(monkeypatch):
    data = packet()
    data["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"].append(observation(42))
    monkeypatch.setattr(fallback, "read_json", lambda url: data)
    result = fallback.financial_context("Microsoft Corporation", "0000789019", [filing()])
    assert [m["label"] for m in result["sources"][0]["metrics"]] == ["net income"]
    data["cik"] = 123456
    result = fallback.financial_context("Microsoft Corporation", "0000789019", [filing()])
    assert result["sources"] == [] and result["coverage"]["status"] == "issuer_mismatch"


def test_annual_report_uses_full_year_and_unavailable_api_stays_explicit(monkeypatch):
    data = packet()
    data["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"] = [
        observation(10, form="10-K", start="2024-10-01"), observation(99, form="10-K", start="2024-01-01")]
    monkeypatch.setattr(fallback, "read_json", lambda url: data)
    result = fallback.financial_context("Microsoft Corporation", "0000789019", [{**filing(), "form": "10-K"}])
    assert result["sources"][0]["metrics"][0]["value"] == "99"
    def failed(url):
        raise httpx.ConnectError("Unavailable")
    monkeypatch.setattr(fallback, "read_json", failed)
    assert fallback.financial_context("Microsoft Corporation", "0000789019", [filing()])["coverage"]["status"] == "unavailable"


def test_issuer_release_requires_dated_body_and_period_matching_actual_report(monkeypatch):
    monkeypatch.setattr(fallback, "read_json", lambda url: packet())
    financial = fallback.financial_context("Microsoft Corporation", "0000789019", [filing()])["sources"]
    report = {**filing(), "form": "8-K", "record_id": "0000950170-25-010484"}
    calls = []
    def page(url):
        calls.append(url)
        return url, ("<nav>Microsoft has the greatest numbers in 2030.</nav><main>"
            "<p>REDMOND, Wash. — January 29, 2025 — Microsoft Corp. today announced results for the quarter ended December 31, 2024.</p>"
            "<p>Revenue was $69.6 billion and increased 12 percent compared with the same quarter a year ago. "
            "The company reported operating income of $31.7 billion and net income of $24.1 billion for the quarter.</p>"
            "<p>Another long paragraph that should be shortened only at an actual paragraph boundary. " * 20 + "</p></main>")
    monkeypatch.setattr(fallback.argus_public_search, "fetch_page", page)
    sources = fallback.issuer_releases("Microsoft Corporation", "0000789019", financial, [report])
    assert len(calls) == 1 and "FY-2025-Q2" in calls[0]
    source, = sources
    assert source["content_status"] == "document_read" and source["published"] == "2025-01-29"
    assert "greatest numbers" not in source["excerpt"] and "$69.6 billion" in source["excerpt"]
    assert source["excerpt"].endswith(".")
    assert source["related_accession"] == report["record_id"]
    assert source["relationships"][1]["type"] == "same-date-filing"
    assert fallback.issuer_releases("Microsoft Corporation", "0000789019", financial, [{**report, "published": "2025-01-30"}]) == []
    financial[0]["report_period"] = "2024-11-30"
    assert fallback.issuer_releases("Microsoft Corporation", "0000789019", financial, [report]) == []
