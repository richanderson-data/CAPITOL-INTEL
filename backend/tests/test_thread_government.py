import httpx

from app import thread_government as government
from app.thread_research import relevant_case_sources

PACKAGE = "BILLS-118hr1553ih"


def metadata(package=PACKAGE, date="2023-03-10", role="COSPONSOR", name="Josh Gottheimer"):
    return f'''<mods xmlns="http://www.loc.gov/mods/v3">
      <identifier type="uri">https://www.govinfo.gov/app/details/{package}</identifier>
      <originInfo><dateIssued>{date}</dateIssued></originInfo>
      <extension><congMember bioGuideId="G000583" chamber="H" congress="118" role="{role}" state="NJ">
        <name type="authority-fnf">{name}</name></congMember>
        <congCommittee chamber="H"><name>Committee on Financial Services</name></congCommittee></extension>
      </mods>'''.encode()


def fake_search(query, cache_window=0):
    assert 'collection:BILLS AND "Gottheimer"' in query
    assert 'publishdate:range(2023-01-01,2023-06-01)' in query
    return {"iTotalCount": 10, "resultSet": [{"fieldMap": {"packageid": PACKAGE,
        "collectionCode": "BILLS", "title": "Helping Angels Lead Our Startups Act of 2023",
        "url": "https://untrusted.example/ignored"}}]}


def setup(monkeypatch):
    monkeypatch.setattr(government, "public_search", fake_search)
    monkeypatch.setattr(government, "metadata", lambda *args: metadata())
    monkeypatch.setattr(government.argus_public_search, "fetch_page", lambda url: (url,
        "<p>Mr. Gottheimer joined the introduction of the following bill about securities advertising. "
        "The bill describes the conditions for presentations made by an issuer and is referred to the committee.</p>"))


def test_cosponsorship_requires_exact_official_role_and_keeps_body_metadata_separate(monkeypatch):
    setup(monkeypatch)
    sources, coverage = government.government_family("legislation", ["Josh Gottheimer"], [], "2023-01-01", "2023-06-01", [])
    assert coverage["documents_read"] == 1 and coverage["retrieved"] == 2
    roles, body = sources
    assert roles["relationships"][0]["type"] == "cosponsor"
    assert roles["entities"][1]["id"] == "bioguide:G000583"
    assert body["relationships"] == []
    assert not any(e["kind"] == "person" for e in body["entities"])
    assert roles["url"].endswith("/mods.xml") and body["url"].endswith(f"/{PACKAGE}.htm")
    assert all(s["published"] is None and s["event_date"] == "2023-03-10" for s in sources)
    assert "cosponsor" in roles["excerpt"] and "cosponsor" not in body["excerpt"]
    seed = {"title": "Known member", "url": "https://example.gov/filing", "kind": "House transaction",
            "filing": {"filing_id": "20000001", "row": 1}, "reporting_member": "Josh Gottheimer", "excerpt": "Known row"}
    assert len(relevant_case_sources("Josh Gottheimer research", [seed, *sources])) == 3


def test_wrong_name_role_date_and_document_identifier_are_rejected(monkeypatch):
    setup(monkeypatch)
    for xml in (metadata(name="Jim Gottheimer"), metadata(role="MEMBER"), metadata(date="2024-03-10"), metadata(package="BILLS-118hr999ih")):
        monkeypatch.setattr(government, "metadata", lambda *args: xml)
        sources, _ = government.government_family("legislation", ["Josh Gottheimer"], [], "2023-01-01", "2023-06-01", [])
        assert not sources


def test_blocked_body_retains_structured_role_without_claiming_document_read(monkeypatch):
    setup(monkeypatch)
    def fail(url):
        raise httpx.ConnectError("Unavailable")
    monkeypatch.setattr(government.argus_public_search, "fetch_page", fail)
    sources, coverage = government.government_family("legislation", ["Josh Gottheimer"], [], "2023-01-01", "2023-06-01", [])
    assert len(sources) == 1 and sources[0]["content_status"] == "structured_data"
    assert coverage["status"] == "metadata_only" and coverage["documents_read"] == 0


def test_hearing_mentions_do_not_create_sponsorship_or_attendance(monkeypatch):
    package = "CHRG-119shrg61426"
    monkeypatch.setattr(government, "public_search", lambda *args: {"iTotalCount": 1, "resultSet": [{"fieldMap": {
        "packageid": package, "collectionCode": "CHRG", "title": "Winning the AI Race"}}]})
    monkeypatch.setattr(government, "metadata", lambda *args: metadata(package=package, date="2025-05-08", role="MEMBER"))
    monkeypatch.setattr(government.argus_public_search, "fetch_page", lambda url: (url,
        "<p>Microsoft Corporation provided testimony about the computing infrastructure needed to support artificial intelligence. "
        "The committee asked questions about investment, access to computing resources and technical development.</p>"))
    sources, coverage = government.government_family("committee", ["Josh Gottheimer"], ["Microsoft Corporation"], "2025-01-01", "2025-12-31", [])
    assert coverage["documents_read"] == 1
    assert {r["type"] for s in sources for r in s["relationships"]} == {"named-committee", "document-mention"}
    assert not any(e["kind"] == "person" for s in sources for e in s["entities"])
    seed = {"title": "Microsoft Corporation", "url": "https://example.gov/filing", "kind": "House transaction",
            "filing": {"filing_id": "20000001", "row": 1}, "company_hint": "Microsoft Corporation", "excerpt": "Known row"}
    assert len(relevant_case_sources("Microsoft Corporation", [seed, *sources])) == 3


def test_unrelated_member_legislation_is_not_used_as_company_trade_context(monkeypatch):
    setup(monkeypatch)
    monkeypatch.setattr(government, "public_search", lambda query, cache_window: {"iTotalCount": 1, "resultSet": [{
        "fieldMap": {"packageid": PACKAGE, "collectionCode": "BILLS", "title": "Local land restrictions"}}]})
    monkeypatch.setattr(government.argus_public_search, "fetch_page", lambda url: (url,
        "<p>Mr. Gottheimer introduced a bill to remove restrictions from a local parcel of land. "
        "The parcel is located in the district and is currently administered by a local public authority.</p>"))
    sources, _ = government.government_family("legislation", ["Josh Gottheimer"], ["Microsoft Corporation"],
                                              "2023-01-01", "2023-06-01", [])
    assert sources == []
    seed = {"title": "Known trade", "url": "https://example.gov/ptr", "kind": "House transaction",
            "filing": {"filing_id": "20000001", "row": 1}, "reporting_member": "Josh Gottheimer",
            "company_hint": "Microsoft Corporation", "excerpt": "Known row"}
    legacy = {"title": "Local land restrictions", "url": "https://www.govinfo.gov/metadata/pkg/" + PACKAGE + "/mods.xml",
              "kind": "Filed public record", "context_family": "legislation", "record_type": "GovInfo metadata",
              "record_id": PACKAGE, "excerpt": "GovInfo identifies Josh Gottheimer as a cosponsor of Local land restrictions."}
    assert relevant_case_sources("Josh Gottheimer Microsoft trades", [seed, legacy]) == [seed]
