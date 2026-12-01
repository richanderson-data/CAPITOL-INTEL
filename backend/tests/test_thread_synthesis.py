import json

from app import thread_synthesis


def record(i, title, excerpt, kind="Official public page", published=None):
    return {"id": i, "title": title, "excerpt": excerpt, "kind": kind, "published": published,
            "publisher": f"Source {i}", "url": f"https://example.gov/records/{i}"}


def test_offline_synthesis_keeps_named_details_and_excludes_leads():
    sources = [
        record(1, "Contract award notice", "Example Research Labs received the $1,250,000 award on June 29, 2025.",
               published="2025-07-02"),
        record(2, "Contract scope", "Example Research Labs will operate a testing facility under the contract.",
               published="2025-07-08"),
        record(3, "Unverified claim", "Example Research Labs made a corrupt bargain worth $9,999,999.", kind="News headline"),
    ]
    narrative = thread_synthesis.synthesize_case("Track Example Research Labs and the public award record", sources)
    assert "Example Research Labs" in narrative["title"]
    assert "$1,250,000" in narrative["summary"] and "testing facility" in narrative["summary"]
    assert "corrupt bargain" not in str(narrative)
    assert [claim["date"] for claim in narrative["claims"][:2]] == ["2025-06-29", None]
    assert [claim["sources"] for claim in narrative["claims"][:2]] == [[1], [2]]
    assert narrative["claims"][-1]["kind"] == "inference"
    assert set(narrative["claims"][-1]["sources"]) == {1, 2}
    assert narrative["claims"][0]["evidence"][0]["quote"] == sources[0]["excerpt"]


def test_model_selects_only_supported_spans_and_cannot_supply_made_up_claims(monkeypatch):
    sources = [
        record(1, "Example Labs agreement", "Example Labs registered its new testing facility with the agency."),
        record(2, "Regional suppliers", "Delta Research filed an unrelated registration for another facility."),
        record(3, "Headline claim", "Hidden Ventures paid $99 billion on July 18, 2025.", kind="Search result"),
    ]
    selection = {"spans": [99, 1], "shared_name": {"name": "Hidden Ventures", "spans": [1, 2]}, "next_check": "revision"}
    monkeypatch.setattr(thread_synthesis.argus, "ollama_request", lambda *_: {"message": {"content": json.dumps(selection)}})
    narrative = thread_synthesis.synthesize_case("Example Labs facility registration", sources, model="qwen3.5:9b")
    assert "Hidden Ventures" not in str(narrative)
    assert "$99 billion" not in str(narrative)
    assert "amendments" in narrative["gap"]
    assert all(claim["sources"] in ([1], [2]) for claim in narrative["claims"])


def test_trade_sequence_uses_observed_rows_and_does_not_count_other_years():
    def trade(i, day, action):
        return record(i, "Example Crypto", f"Alex Example reported a {action} of Example Crypto on {day}, "
                      "in the disclosed range $1,001–$15,000. The report was filed 2025-06-24.", "House transaction", day)

    sources = [trade(1, "2025-02-04", "purchase"), trade(2, "2025-03-06", "sale"),
               trade(3, "2025-05-01", "purchase"), trade(4, "2024-11-05", "purchase")]
    narrative = thread_synthesis.synthesize_case("Alex Example’s disclosed Example Crypto trading in 2025", sources)
    assert narrative["title"] == "Alex Example reported repeated trades in Example Crypto"
    assert "3 Example Crypto transaction rows" in narrative["summary"]
    assert "2025-02-04 to 2025-05-01" in narrative["summary"]
    assert [claim["date"] for claim in narrative["claims"][1:]] == ["2025-02-04", "2025-03-06", "2025-05-01"]
    assert narrative["claims"][0]["sources"] == [1, 2, 3]
    assert "position history" in narrative["gap"]


def test_only_leads_produce_a_pending_finding():
    narrative = thread_synthesis.synthesize_case("Example Labs contract story", [
        record(1, "Headline", "Example Labs allegedly won the contract.", kind="News headline"),
    ])
    assert narrative["claims"] == []
    assert "verifiable finding" in narrative["summary"]


def test_same_member_brief_uses_distinct_assets_and_keeps_named_public_context():
    def trade(i, day, action, asset):
        return record(i, asset, f"Alex Example Jr reported a {action} of {asset} on {day}, "
                      "in the disclosed range $1,001–$15,000.", "House transaction", day)

    sources = [trade(1, "2025-02-04", "purchase", "Coastal Token"), trade(2, "2025-03-06", "purchase", "Mountain Coin"),
               trade(3, "2025-05-01", "sale", "Coastal Token"),
               record(4, "Coastal Token notice", "The regulator published its proposed Coastal Token rule on March 1, 2025."),
               record(5, "Unrelated notice", "The regulator published its warehouse construction notice on February 6, 2025.")]
    narrative = thread_synthesis.synthesize_case("What crypto purchases did Alex Example Jr report in 2025?", sources)
    assert narrative["title"] == "Alex Example Jr reported purchases in Coastal Token and Mountain Coin"
    assert "2 transaction rows" in narrative["summary"] and "proposed Coastal Token rule" in narrative["summary"]
    assert "warehouse construction" not in str(narrative)
    assert all(claim["kind"] == "fact" for claim in narrative["claims"])
    assert narrative["claims"][-1]["date"] == "2025-03-01"
    assert narrative["claims"][-1]["sources"] == [4]
    assert narrative["alternatives"][-1]["sources"] == [1, 4]


def test_same_asset_brief_identifies_distinct_reporting_members():
    sources = [
        record(1, "Example Technology", "Alex Example reported a purchase of Example Technology on 2025-02-11, "
               "in the disclosed range $1,001–$15,000.", "House transaction", "2025-02-11"),
        record(2, "Example Technology", "Taylor Example reported a sale of Example Technology on 2025-04-10, "
               "in the disclosed range $15,001–$50,000.", "House transaction", "2025-04-10"),
    ]
    narrative = thread_synthesis.synthesize_case("Who reported trading Example Technology?", sources)
    assert narrative["title"] == "Alex Example and Taylor Example reported trades in Example Technology"
    assert narrative["claims"][0]["sources"] == [1, 2]
    assert "purchase and sale" in narrative["why"]


def test_trade_story_does_not_add_generic_company_accounting_as_event_context():
    sources = [
        record(1, "Harley-Davidson", "Tim Moore reported a purchase of Harley-Davidson on 2025-05-01, in the disclosed range $1,001–$15,000.",
               kind="House transaction"),
        record(2, "Harley-Davidson", "Tim Moore reported a sale of Harley-Davidson on 2025-05-08, in the disclosed range $1,001–$15,000.",
               kind="House transaction"),
        record(3, "Harley-Davidson history", "Harley-Davidson records a sale when a product is delivered to a dealer.", kind="Public page"),
    ]
    narrative = thread_synthesis.synthesize_case("Tim Moore Harley-Davidson trades in 2025", sources)
    assert "delivered to a dealer" not in str(narrative)
    assert all(3 not in claim["sources"] for claim in narrative["claims"])


def test_public_excerpt_sentences_preserve_middle_initials_and_suffixes():
    excerpt='On January 2, 2025, Michael A. Collins Jr. disclosed a purchase in the filed report. The agency recorded the disclosure on January 5, 2025.'
    assert list(thread_synthesis.complete_sentences(excerpt)) == [
        'On January 2, 2025, Michael A. Collins Jr. disclosed a purchase in the filed report.',
        'The agency recorded the disclosure on January 5, 2025.']


def test_unresolved_crypto_labels_are_not_claimed_as_distinct_investments():
    sources=[]
    for i,(asset,day) in enumerate([('Ethereum','2025-01-03'),('Ethereum Crypto currency','2025-02-03'),('Ski Mask Dog','2025-03-03')],1):
        source=record(i,asset,f'Michael A. Collins Jr reported a purchase of {asset} on {day}, in the disclosed range $1,001–$15,000.','House transaction',day)
        source['identity']={'security_status':'filed-crypto-label','security_key':f'crypto::{asset.lower()}'}
        sources.append(source)
    narrative=thread_synthesis.synthesize_case('What crypto purchases did Michael A. Collins Jr report?',sources)
    assert '3 filed asset labels' in narrative['summary']
    assert '3 assets' not in narrative['title']
    assert 'not a verified count' in narrative['why']
    assert 'Reconcile asset identifiers' in narrative['gap']
