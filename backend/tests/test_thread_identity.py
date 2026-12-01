from app.thread_candidates import counting_rows
from app.thread_identity import reconcile_rows


def filed(number, **changes):
    return {"filing_id": str(number), "row_number": 1, "source_sha256": "1" * 64, "member_name": "Hon. Alex Example",
            "state_district": "NC01", "trade_date": "2024-06-01", "asset_type_code": "ST", "ticker": "ACME",
            "asset_name": "Acme Inc.", "owner_code": "SP", "action": "Purchase", "amount_min_usd": 1001,
            "amount_max_usd": 15000, "comments": None, **changes}


def issue_codes(row):
    return {item["code"] for item in row["identity"]["issues"]}


def test_only_dated_full_registry_identity_resolves_a_district():
    registry = {"members": {
        "GA10": {"district": "GA10", "name": "Mike Collins", "candidate_id": "H4GA10071",
                 "source": "https://www.fec.gov/data/candidate/H4GA10071/?cycle=2024"},
        "H4NC01010": {"district": "NC01", "name": "EXAMPLE, ALEX, JR", "candidate_id": "H4NC01010",
                      "source": "https://www.fec.gov/data/candidate/H4NC01010/?cycle=2024"},
    }}
    rows = [filed(1, state_district="GA10", member_name="Hon. Michael A. Collins Jr"),
            filed(2, state_district="GA10", member_name="Hon. Michael A. Collins Jr", trade_date="2022-06-01"),
            filed(3, state_district="GA10", member_name="Hon. Previous Occupant"),
            filed(4, member_name="Alex Example Jr"), filed(5, member_name="Alex Example Sr"), filed(6)]
    aliases, older, other, junior, senior, unclear = reconcile_rows(rows, registry)
    assert aliases["identity"]["member_key"] == "fec:H4GA10071"
    assert older["identity"]["member_status"] == other["identity"]["member_status"] == "filed-name"
    assert older["identity"]["member_key"] != other["identity"]["member_key"]
    assert junior["identity"]["member_key"] == "fec:H4NC01010"
    assert senior["identity"]["member_key"] != junior["identity"]["member_key"]
    assert unclear["identity"]["member_key"] is None
    assert issue_codes(unclear) == {"member-ambiguous"}
    assert all("identity" not in row for row in rows)


def test_ticker_and_issuer_resolve_spelling_variations_without_conflating_instruments():
    rows = [filed(1), filed(2, asset_name="Acme Incorporated - Common Stock"),
            filed(3, asset_name="Acme Incorporated - Class A Common Stock"),
            filed(4, asset_name="Acme Inc. Class B Common Stock", ticker="ACME.B"),
            filed(5, asset_name="Acme Inc. Class B Common Stock", ticker="ACME-B"),
            filed(6, asset_name="Acme Biotech Inc.", ticker="ACME"),
            filed(7, asset_type_code="OP", comments="Call option")]
    first, spelling, explicit, class_b, punctuation, other_issuer, option = reconcile_rows(rows)
    assert first["identity"]["security_key"] == spelling["identity"]["security_key"] == explicit["identity"]["security_key"]
    assert class_b["identity"]["security_key"] == punctuation["identity"]["security_key"] != first["identity"]["security_key"]
    assert other_issuer["identity"]["security_key"] != first["identity"]["security_key"]
    assert option["identity"]["security_key"] is None
    assert issue_codes(option) == {"contract-terms-unverified"}


def test_duplicate_and_amendment_rows_keep_source_identity_and_flag_disputed_terms():
    rows = [filed(1), filed(2),
            filed(3, comments="Filing status: Amended", asset_name="2000123456 SP Acme Incorporated - Common Stock", amount_min_usd=15001,
                  amount_max_usd=50000),
            filed(4, trade_date="2024-06-05"), filed(4, trade_date="2024-06-05", source_sha256="2" * 64)]
    original, possible_duplicate, amendment, first_version, second_version = reconcile_rows(rows)
    assert [row["filing_id"] for row in (original, possible_duplicate, amendment, first_version, second_version)] == ["1", "2", "3", "4", "4"]
    assert original["identity"]["observation_key"] == possible_duplicate["identity"]["observation_key"]
    assert issue_codes(original) == {"possible-duplicate", "amendment-overlap"}
    assert issue_codes(amendment) == {"amendment-as-filed", "amendment-overlap"}
    assert amendment["identity"]["amendment_reference"] == "2000123456"
    assert amendment["asset_name"].startswith("2000123456 SP")
    assert amendment["identity"]["security_key"] == original["identity"]["security_key"]
    assert all("source-version-conflict" in issue_codes(row) for row in (first_version, second_version))
    assert all(not row["identity"]["usable_for_count"] for row in (original, possible_duplicate, amendment, first_version, second_version))


def test_case_row_count_preserves_different_filed_rows_with_the_same_terms():
    rows = reconcile_rows([filed(1), filed(1), filed(2), filed(2, row_number=2)])
    assert len(rows) == 4
    assert all("possible-duplicate" in issue_codes(row) for row in rows)
    assert [(row["filing_id"], row["row_number"]) for row in counting_rows(rows)] == [("1", 1), ("2", 1), ("2", 2)]
