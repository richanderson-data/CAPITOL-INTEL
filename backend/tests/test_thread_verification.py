from app.thread_synthesis import synthesize_case
from app.thread_verification import case_member_keys, reconcile_sources, verify_case


def test_graph_bridges_dated_member_identity_and_keeps_cited_contribution_chain():
    from app.thread_graph import narrative_graph
    records = []
    for i, key in ((1, "house:NY01:alex-example"), (2, "fec:H6NY01001")):
        item = trade(i, filing_id=123450 + i, district="NY01", reporting_member="Alex Example",
                     identity={"member_key": key, "member_status": "matched"})
        item["entities"] = [{"id": key, "name": "Alex Example", "kind": "person"},
                            {"id": "issuer:example", "name": "Example Labs", "kind": "organization"}]
        item["relationships"] = [{"from_id": key, "to_id": "issuer:example", "type": "reported-transaction"}]
        records.append(item)
    records.append(source(3, "Example PAC contribution", "Example PAC reported a contribution to Alex Example.",
        entities=[{"id": "fec:H6NY01001", "name": "Alex Example", "kind": "person"},
                  {"id": "committee:example", "name": "Example PAC", "kind": "organization"}],
        relationships=[{"from_id": "committee:example", "to_id": "fec:H6NY01001", "type": "contribution"}]))
    board = narrative_graph({"title": "Example case", "summary": "A documented sequence.", "claims": []}, records)
    people = [pin for pin in board.pins if pin.source == "person"]
    assert len(people) == 1
    assert any(link.source == people[0].id and link.type == "reported-transaction" and link.sources == [1, 2]
               for link in board.connections)
    assert any(link.target == people[0].id and link.type == "contribution" and link.sources == [3]
               for link in board.connections)


def source(identifier, title, excerpt, **changes):
    return {"id": identifier, "title": title, "excerpt": excerpt,
            "url": f"https://records.example.gov/{identifier}", "kind": "Official public page",
            "publisher": "Records Office", **changes}


def trade(identifier, *, filing_id, amount="$1,001–$15,000", day="2025-02-10", **changes):
    return source(identifier, "Example Labs Inc. common stock", f"Alex Example reported a purchase of Example Labs Inc. common stock on {day}, "
                  f"in the disclosed range {amount}.", kind="House transaction", published=day,
                  **{"filing": {"filing_id": str(filing_id), "row": 1}, "company_hint": "Example Labs Inc.", **changes})


def test_conflicting_same_field_marks_the_narrative_without_blending_values():
    records = [
        source(1, "Contract ID AB-120000", "The award amount is $1.2 million for Example Labs Inc. under contract ID AB-120000."),
        source(2, "Contract ID AB-120000", "The award amount is $1,500,000 for Example Labs Inc. under contract ID AB-120000.",
               url="https://procurement.example.org/a2"),
        source(3, "Contract ID AB-160000", "The award amount is $6 million for Example Labs Inc. under contract ID AB-160000."),
        source(4, "Rumor on contract ID AB-120000", "The award amount is $7 million for Example Labs Inc. under contract ID AB-120000.",
               kind="News headline"),
    ]
    topic = "What amount does contract AB-120000 list for Example Labs?"
    narrative = synthesize_case(topic, records)
    verification = verify_case(topic, records, narrative)
    conflict, = verification["contradictions"]
    assert conflict["status"] == "conflicting"
    assert conflict["sources"] == [1, 2]
    assert {item["value"] for item in conflict["evidence"]} == {"$1,200,000", "$1,500,000"}
    assert "Sources disagree" in narrative["title"]
    assert narrative["claims"][0]["sources"] == [1, 2]
    assert all(item["quote"] in records[item["source_id"] - 1]["excerpt"] for item in conflict["evidence"])


def test_explicit_correction_preserves_prior_value_and_cross_publisher_does_not_supersede():
    original = source(1, "Contract ID AC-120000", "The award amount is $1.2 million for Example Labs Inc. under contract ID AC-120000.",
                      published="2025-04-01", snapshot_version="previous-case")
    current = source(2, "Correction to contract ID AC-120000", "This notice corrects the prior award amount on contract ID AC-120000. "
                     "The corrected amount is $1.5 million for Example Labs Inc.", published="2025-04-06")
    topic = "Trace Example Labs contract AC-120000 award corrections"
    narrative = synthesize_case(topic, [original, current])
    history = verify_case(topic, [original, current], narrative)
    correction, = history["corrections"]
    assert correction["status"] == "superseded"
    assert correction["superseded_sources"] == [1]
    assert correction["current_sources"] == [2]
    assert "$1,500,000" in narrative["summary"] and "$1,200,000" in narrative["summary"]
    assert {item["source_id"] for item in narrative["claims"][0]["evidence"]} == {1, 2}
    assert history["contradictions"] == []

    foreign = {**current, "url": "https://opinion.example.org/award"}
    disputed = reconcile_sources([original, foreign])
    assert disputed["corrections"] == []
    assert disputed["contradictions"]


def test_same_url_snapshots_can_differ_without_proving_a_correction():
    url = "https://records.example.gov/announcement"
    older = source(1, "Example Labs announcement", "The award amount was $1.2 million for the facility.",
                   url=url, snapshot_version="older-case", revision_of=url)
    newer = source(2, "Example Labs announcement", "The award amount was $1.8 million for the facility.", url=url)
    verification = verify_case("Example Labs announcement", [older, newer], {})
    assert verification["corrections"] == []
    assert verification["contradictions"][0]["sources"] == [1, 2]
    assert any(check["title"] == "Compare changed text at the same source URL" for check in verification["evidence_checks"])


def test_fingerprinted_old_filing_row_and_unlinked_amendment_are_separate_checks():
    older = trade(1, filing_id=123456, prior_case="past", filing={"filing_id": "123456", "row": 1, "sha256": "old"})
    newer = trade(2, filing_id=123456, amount="$15,001–$50,000",
                  filing={"filing_id": "123456", "row": 1, "sha256": "current"})
    amendment = trade(3, filing_id=999001, day="2025-03-04", filing_status="Amended")
    history = verify_case("Alex Example purchases", [older, newer, amendment], {})
    assert history["corrections"][0]["superseded_sources"] == [1]
    assert history["corrections"][0]["current_sources"] == [2]
    check = next(item for item in history["evidence_checks"] if "amendment against" in item["title"])
    assert check["status"] == "unresolved" and check["sources"] == [3]


def test_contract_performance_date_and_publication_date_are_not_substituted_for_event_dates():
    company = "Example Labs Inc."
    trade_record = trade(1, filing_id=123456, filing_date="2025-03-06")
    contract = source(2, "Example Labs Inc. contract", "USAspending lists Example Labs Inc. as recipient of contract ID AW-123456, "
                      "with a recorded performance start date of 2025-02-21 and a reported award amount of $500,000.",
                      event_date="2025-02-21", date_basis="Recorded contract performance start", kind="Filed public record",
                      entities=[{"kind": "organization", "name": company}], record_id="CONT_AWD_001", record_type="contract",
                      entity_id="EXAMPLE001")
    announcement = source(3, "Example Labs Inc. contract announcement", "The department gives the award date as March 8, 2025 "
                          "and the award amount as $500,000 for Example Labs Inc.", record_id="CONT_AWD_001",
                          record_type="contract", published="2025-03-12")
    newer_contract = source(4, "Another Example Labs Inc. contract", "USAspending lists Example Labs Inc. as recipient of contract ID AW-123456, "
                            "with a recorded performance start date of 2025-02-21 and a reported award amount of $600,000.",
                            event_date="2025-02-21", record_id="CONT_AWD_002", record_type="contract")
    topic = "Example Labs Inc. trades and associated public contracts"
    records = [trade_record, contract, announcement, newer_contract]
    narrative = synthesize_case(topic, records)
    verification = verify_case(topic, records, narrative)
    assert verification["contradictions"] == []
    comparison = next(item for item in verification["evidence_checks"] if "recipient’s contract" in item["title"])
    assert comparison["status"] == "supported"
    assert "11 days after" in comparison["finding"]
    assert comparison["sources"] == [1, 2]
    dates = next(item for item in verification["evidence_checks"] if "from reporting dates" in item["title"])
    assert "2025-02-10" in dates["finding"] and "2025-03-06" in dates["finding"]
    assert any(claim["event_date"] == "2025-02-21" and not claim["publication_dates"] for claim in narrative["claims"])


def test_single_notice_with_both_values_preserves_its_explicit_correction():
    notice = source(1, "Correction to an award notice", "An earlier version misstated the award amount as $130,000. "
                    "The correct amount is $150,000.")
    outcome = reconcile_sources([notice])
    correction, = outcome["corrections"]
    assert correction["status"] == "superseded"
    assert correction["current_sources"] == [1]
    assert [item["value"] for item in correction["evidence"]] == ["$130,000", "$150,000"]


def test_chained_corrections_keep_intermediate_values_without_calling_them_current():
    sources = [
        source(1, "Contract ID ABC-99999", "The award amount is $130,000 under contract ID ABC-99999.", published="2025-01-10"),
        source(2, "Correction to contract ID ABC-99999", "The corrected amount is $150,000 under contract ID ABC-99999.", published="2025-01-11"),
        source(3, "Correction to contract ID ABC-99999", "The corrected amount is $175,000 under contract ID ABC-99999.", published="2025-01-12"),
    ]
    history = reconcile_sources(sources)
    assert history["contradictions"] == []
    correction, = history["corrections"]
    assert correction["superseded_sources"] == [1, 2] and correction["current_sources"] == [3]
    assert {item["value"] for item in correction["evidence"]} == {"$130,000", "$150,000", "$175,000"}


def test_identity_checks_link_ambiguous_member_and_overlapping_amendment_rows():
    first = {"filing_id": "123456", "row": 1, "sha256": "first"}
    amended = {"filing_id": "123457", "row": 3, "sha256": "second"}
    missing = {"filing_id": "123400", "row": 1, "sha256": "not-retained"}
    original = trade(11, filing_id=123456, filing=first, identity={"usable_for_count": False, "issues": [{
        "code": "member-ambiguous", "detail": "The source name could match different members.", "source_refs": [],
    }]})
    overlap = trade(14, filing_id=123457, filing=amended, filing_status="Amended", identity={"usable_for_count": False, "issues": [{
        "code": "amendment-overlap", "detail": "An amended row overlaps the disclosure, with different terms.",
        "source_refs": [first, amended, missing],
    }]})
    topic = "Check colliding Example Labs filing rows"
    narrative = synthesize_case(topic, [original, overlap])
    issues = verify_case(topic, [original, overlap], narrative)["identity_issues"]
    by_code = {item["code"]: item for item in issues}
    assert by_code["member-ambiguous"]["status"] == "unresolved"
    assert by_code["member-ambiguous"]["sources"] == [11]
    assert by_code["amendment-overlap"]["status"] == "conflicting"
    assert by_code["amendment-overlap"]["sources"] == [11, 14]
    assert [item["source_id"] for item in by_code["amendment-overlap"]["source_refs"]] == [11, 14, None]
    assert narrative["title"].startswith("Filing differences to resolve")
    assert narrative["claims"][0]["sources"] == [11, 14]


def test_owner_codes_and_recurrence_checks_use_eligible_rows_and_canonical_member_key():
    def marked_trade(identifier, day, name, code, eligible=True):
        row = trade(identifier, filing_id=123450 + identifier, day=day, owner_code=code,
                    identity={"member_key": "FEC:ABC123" if eligible else "FEC:other", "security_key": "example-security",
                              "usable_for_count": eligible})
        row["excerpt"] = row["excerpt"].replace("Alex Example", name) + (f" The owner code is {code}." if code else "")
        return row

    records = [marked_trade(1, "2025-02-10", "Alex Example", "SP"), marked_trade(2, "2025-02-11", "Alexander Example", "JT"),
               marked_trade(3, "2025-02-12", "Alex Example", None), marked_trade(4, "2025-02-14", "Other Example", "DC", False)]
    topic = "Examine reported Example Labs activity"
    narrative = synthesize_case(topic, records)
    checks = verify_case(topic, records, narrative)["evidence_checks"]
    by_title = {item["title"]: item for item in checks}
    ownership = next(item for item in checks if "account owner" in item["title"])
    assert ownership["status"] == "supported" and ownership["sources"] == [1, 2]
    assert "SP on 1 row and JT on 1 row" in ownership["finding"]
    assert "1 row carries no owner code" in ownership["finding"]
    assert [entry["value"] for entry in ownership["evidence"]] == ["SP", "JT"]
    recurrence = next(item for item in checks if "one-time" in item["title"])
    assert recurrence["status"] == "supported" and recurrence["sources"] == [1, 2, 3]
    assert "3 distinct trade dates" in recurrence["finding"]
    assert "Test whether only one reporting member appears in the rows" not in by_title
    assert "3 Example Labs Inc. common stock transaction rows" in narrative["summary"]


def test_pre_cycle_house_name_and_dated_fec_identity_group_across_archive_year_boundary():
    records = [
        trade(1, filing_id=123451, day="2022-12-15", district="NJ05", reporting_member="Alex Example",
              identity={"member_key": "house:NJ05:alex example:", "member_status": "filed-name"}),
        trade(2, filing_id=123452, day="2023-01-12", district="NJ05", reporting_member="Alex Example",
              identity={"member_key": "fec:H6NJ05171", "member_status": "dated-fec-match"}),
        trade(3, filing_id=123453, day="2023-01-18", district="NJ05", reporting_member="Alex Example",
              identity={"member_key": "fec:H6NJ05171", "member_status": "dated-fec-match"}),
    ]
    topic = "Alex Example trades in Example Labs"
    narrative = synthesize_case(topic, records)
    checks = verify_case(topic, records, narrative)["evidence_checks"]
    assert "Alex Example reported 3 Example Labs Inc. common stock transaction rows" in narrative["summary"]
    assert "Alex Example and Alex Example" not in narrative["summary"]
    recurrence, = [item for item in checks if "one-time" in item["title"]]
    assert recurrence["sources"] == [1, 2, 3]
    assert not any("only one reporting member" in item["title"] for item in checks)


def test_bridge_keeps_district_and_exact_name_and_never_resolves_competing_registry_matches():
    def member(identifier, key, district="NJ05", name="Alex Example", status="filed-name"):
        return {"id": identifier, "district": district, "identity": {"member_key": key, "member_status": status}}, {"member": name}

    house = member(1, "house:nj05:alex example:")
    dated = member(2, "fec:h6nj05171", status="dated-fec-match")
    another_district = member(3, "house:nj06:alex example:", district="NJ06")
    another_name = member(4, "house:nj05:alex jr example:", name="Alex Jr Example")
    keys = case_member_keys([house, dated, another_district, another_name])
    assert keys[1] == keys[2]
    assert len(set(keys.values())) == 3
    rival = member(5, "fec:a-different-valid-match", status="dated-fec-match")
    assert len(set(case_member_keys([house, dated, rival]).values())) == 3
    ambiguous = member(6, None, status="ambiguous")
    assert len(set(case_member_keys([house, dated, ambiguous]).values())) == 3
