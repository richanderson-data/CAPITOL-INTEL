from types import SimpleNamespace

from app import thread_candidates
from app.db import connect, init_schema, replace_filing


def archive_row(filing_id, member, district, traded, asset="Acme Incorporated - Common Stock", action="Purchase"):
    return {
        "filing_id": filing_id,
        "member_name": member,
        "state_district": district,
        "source_url": f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/2024/{filing_id}.pdf",
        "source_sha256": "1" * 64,
        "signed_date": traded,
        "raw_filename": f"house-2024-{filing_id}.pdf",
        "transactions": [{
            "row_number": 1, "ticker": "ACME", "asset_name": asset, "asset_type_code": "ST", "action": action,
            "trade_date": traded, "notification_date": traded, "amount_min_usd": 1001, "amount_max_usd": 15000,
        }],
    }


def test_cases_reconcile_trade_groups_and_named_issuer_records(tmp_path, monkeypatch):
    path = tmp_path / "archive.sqlite3"
    with connect(path) as db:
        init_schema(db)
        for filing in (
            archive_row("200001", "Hon. Alex R. Example", "CA01", "2024-01-09"),
            archive_row("200002", "Hon. Alex R. Example", "CA01", "2024-01-24"),
            archive_row("200003", "Hon. Alex R. Example", "CA01", "2024-03-15", action="Sale"),
            archive_row("200004", "Hon. Sofia Sample", "CA02", "2024-02-10"),
            archive_row("200005", "Hon. Edward Test", "CA03", "2024-02-16"),
            archive_row("200006", "Hon. New Occupant", "CA01", "2024-02-02"),
            archive_row("200007", "Hon. Alex R. Example", "CA01", "2022-01-24"),
        ):
            replace_filing(db, filing)

    def group(identifier, company, member, when="2024-02-03", kind="pac", relation="Direct campaign contribution"):
        return {"id": identifier, "kind": kind, "name": identifier + " Example PAC", "organization": company,
                "records": [{"member": member, "date": when, "relation": relation, "amount": 420,
                             "url": "https://docquery.fec.gov/cgi-bin/fecimg/?123456789"}]}

    people = {
        "H4CA01010": {"district": "CA01", "name": "EXAMPLE, ALEX ROBERT", "candidate_id": "H4CA01010",
                      "source": "https://www.fec.gov/data/candidate/H4CA01010/?cycle=2024"},
        "H4CA02010": {"district": "CA02", "name": "WAS MEMBER, SOFIA", "candidate_id": "H4CA02010",
                      "source": "https://www.fec.gov/data/candidate/H4CA02010/?cycle=2024"},
        "H4CA03010": {"district": "CA03", "name": "TEST, EDWARD", "candidate_id": "H4CA03010",
                      "source": "https://www.fec.gov/data/candidate/H4CA03011/?cycle=2024"},
    }
    groups = [group("C00000001", "Acme Inc.", "H4CA01010"),
              group("C00000002", "Acme Inc.", "H4CA02010"),  # Same given name and district, different person.
              group("C00000003", "Acme Inc.", "H4CA03010"),  # Registry URL does not identify this candidate.
              group("C00000004", "Acme Industries, Inc.", "H4CA01010"),
              group("C00000005", "Acme Inc.", "H4CA01010", when="2024-12-06"),
              group("C00000006", "Acme Inc.", "H4CA01010", kind="super-pac", relation="Independent spending · supports")]
    monkeypatch.setattr(thread_candidates, "influence_snapshot", lambda: {"members": people, "groups": groups})
    store = SimpleNamespace(archive_db=path)
    result = thread_candidates.candidates(store, 2023, 2024)
    assert result == thread_candidates.candidates(store, 2023, 2024)
    assert result == sorted(result, key=thread_candidates.rank)
    assert {item["kind"] for item in result} == {"repeated-trades", "shared-asset", "issuer-records"}
    issuer = next(item for item in result if item["kind"] == "issuer-records")
    assert issuer["group"] == "C00000001"
    assert sum(item["kind"] == "issuer-records" for item in result) == 1
    assert issuer["score"] > 0 and len(issuer["fingerprint"]) == 64
    assert {entry["filing"]["filing_id"] for entry in issuer["local_context"] if entry.get("filing")} == {"200001", "200002", "200003"}
    assert {entry["kind"] for entry in issuer["local_context"]} == {"House transaction", "Filed public record"}
    assert {entry["url"] for entry in issuer["local_context"] if entry["kind"] == "Filed public record"} == {
        "https://docquery.fec.gov/cgi-bin/fecimg/?123456789", "https://www.fec.gov/data/committee/C00000001/?cycle=2024",
    }
    relationships = [relation for entry in issuer["local_context"] for relation in entry["relationships"]]
    assert {item["type"] for item in relationships} == {"contribution", "connected-organization", "reported-transaction", "reported-issuer"}
    for entry in issuer["local_context"]:
        ids = {entity["id"] for entity in entry["entities"]}
        assert all({item["from_id"], item["to_id"]} <= ids for item in entry["relationships"])
    assert issuer["score"] == sum(part["points"] for part in issuer["score_parts"])
    assert issuer["latest_evidence_date"] == "2024-03-15"
    assert "New Occupant" not in issuer["entities"]
    assert all("200007" not in {entry.get("filing", {}).get("filing_id") for entry in item["local_context"]} for item in result)


def test_missing_influence_snapshot_keeps_filing_cases_available(tmp_path, monkeypatch):
    path = tmp_path / "archive.sqlite3"
    with connect(path) as db:
        init_schema(db)
        for ordinal, day in enumerate(("2024-02-03", "2024-02-05", "2024-05-12"), 100):
            replace_filing(db, archive_row(str(ordinal), "Hon. Noelle Finance", "CO01", day))

    def unavailable():
        raise FileNotFoundError

    monkeypatch.setattr(thread_candidates, "influence_snapshot", unavailable)
    item, = thread_candidates.candidates(SimpleNamespace(archive_db=path), 2024, 2025)
    assert item["kind"] == "repeated-trades"
    assert [source["published"] for source in item["local_context"]] == ["2024-02-03", "2024-02-05", "2024-05-12"]
