from time import monotonic, sleep
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app import thread_research
from app.main import app


def test_case_sources_require_full_named_subject_and_preserve_context_families():
    trade = {"title": "Example Corporation", "kind": "House transaction", "url": "https://example.gov/filing/1",
             "filing": {"filing_id": "20000001", "row": 1}, "reporting_member": "Alex Example",
             "company_hint": "Example Corporation", "published": "2025-01-02", "excerpt": "Reported trade"}
    def page(title, family=None):
        return {"title": title, "kind": "Public page", "url": "https://example.org/" + title.replace(" ", "-"),
                "excerpt": title, **({"context_family": family} if family else {})}
    records = [trade, page("Alex baby names"), page("Example Corporation annual report", "company"),
               page("Unrelated PAC contribution in 2025"), page("Alex Example hearing", "committee")]
    relevant = thread_research.relevant_case_sources("Alex Example trades in 2025", records)
    assert len(relevant) == 3
    crowded = [*relevant, *[{**trade, "url": f"https://example.gov/{i}"} for i in range(40)]]
    selected = thread_research.select_case_sources(crowded, 6)
    assert {s.get("context_family") for s in selected} >= {"company", "committee"}
    assert [s["id"] for s in selected] == list(range(1, len(selected) + 1))


def run_case(client, topic, **options):
    job_id = str(uuid4())
    response = client.post("/api/thread/research", json={"id": job_id, "topic": topic, **options})
    assert response.status_code == 202
    deadline = monotonic() + 4
    while monotonic() < deadline:
        job = client.get(f"/api/thread/research/{job_id}").json()
        if job["status"] == "completed":
            return job, client.get(f"/api/thread/{job_id}").json()
        assert job["status"] != "failed", job
        sleep(.025)
    pytest.fail("THREAD did not finish the test case")


@pytest.mark.parametrize(("topic", "expected"), (
    ("What PLTR transactions appear in the House filing archive?", {("20030711", 1), ("20030647", 3)}),
    ("What crypto purchases did Mike Collins report?", {("20030622", 1), ("20030692", 1)}),
    ("What was reported for AVGO in the House archive?", {("20030630", 1)}),
))
def test_case_studies_generate_exact_filing_links_and_a_single_root(monkeypatch, topic, expected):
    monkeypatch.setattr(thread_research.argus, "installed_models", lambda: [])
    with TestClient(app) as client:
        job, board = run_case(client, topic)
        pins = {pin["id"]: pin for pin in board["pins"]}
        graph = {pin_id: [] for pin_id in pins}
        for link in board["connections"]:
            assert link["source"] in pins and link["target"] in pins
            graph[link["source"]].append(link["target"])
        visited, visiting = set(), set()
        def walk(pin_id):
            assert pin_id not in visiting, "Evidence graph has a cycle"
            if pin_id in visited:
                return
            visiting.add(pin_id)
            for child in graph[pin_id]:
                walk(child)
            visiting.remove(pin_id)
            visited.add(pin_id)
        walk(board["pins"][0]["id"])
        assert visited == set(pins)
        assert job["report"]["narrative"]["claims"]
        for claim in job["report"]["narrative"]["claims"]:
            for source_id in claim["sources"]:
                source = next(item for item in job["report"]["sources"] if item["id"] == source_id)
                assert any(link["source"] == claim["pin_id"] and link["target"] == source["pin_id"]
                           for link in board["connections"])
        assert {(pin["filing"]["filing_id"], pin["filing"]["row"]) for pin in board["pins"] if pin["filing"]} == expected
        for source in job["report"]["sources"]:
            assert pins[source["pin_id"]]["url"] == source["url"]
        assert client.post("/api/thread", json={"id": str(uuid4()), "title": "Manual case"}).status_code == 405
    with TestClient(app) as client:
        assert client.get(f"/api/thread/{job['id']}").json() == board
        assert client.get(f"/api/thread/research/{job['id']}").json()["report"] == job["report"]


def test_web_passes_exclude_invented_companies_and_leave_headlines_as_leads(monkeypatch):
    search_queries = []

    def search(query, **_):
        search_queries.append((query, _["recent"]))
        return {"query": query, "retrieved_at": "2025-07-08T00:00:00Z", "unavailable": [], "sources": [
            {"id": 9, "title": "Public contract award", "url": "https://example.gov/award",
             "kind": "Official public page", "publisher": "Test agency", "published": "2025-06-29",
             "excerpt": "Example Labs Inc. was named in the award notice."},
            {"id": 10, "title": "Example Labs Inc award headline", "url": "https://example.org/headline", "kind": "News headline",
             "publisher": "Test publication", "published": None, "excerpt": "Claim from a headline."},
            {"id": 11, "title": "Example Labs Inc award record", "url": "https://example.org/about", "kind": "Company description",
             "publisher": "Example Corp", "published": None, "excerpt": "About /sitemap.xml"},
        ]}

    def draft(*_):
        return thread_research.ModelDraft(companies=[
            thread_research.Mention(name="Example Labs Inc.", source=1, quote="Example Labs Inc. was named in the award notice."),
            thread_research.Mention(name="Invented Company", source=1, quote="Invented Company was named as well."),
            thread_research.Mention(name="Claim from a headline", source=2, quote="Claim from a headline."),
        ], hypotheses=[
            thread_research.Hypothesis(question="Could there be a reported 32.18% cost increase?", test="Review procurement records."),
            thread_research.Hypothesis(question="Could additional records change the sequence?", test="Compare award dates against dated corrections."),
        ]), "fixture"

    monkeypatch.setattr(thread_research.argus_web, "search", search)
    monkeypatch.setattr(thread_research, "model_draft", draft)
    with TestClient(app) as client:
        job, board = run_case(client, "What Example Labs Inc organizations appear in the 2025 public award record?", online=True)
        rerun, _ = run_case(client, "Review organizations in the Example Labs Inc award notice.")
    assert len(search_queries) == 4 and not any(recent for _, recent in search_queries)
    assert [entry["name"] for entry in job["report"]["companies"]] == ["Example Labs Inc."]
    assert len(job["report"]["sources"]) == 3
    assert job["report"]["sources"][2]["kind"] == "Search result"
    drafted = [item["question"] for item in job["report"]["hypotheses"]]
    assert drafted and job["report"]["narrative"]["alternatives"]
    assert all("32.18" not in question for question in drafted)
    assert rerun["report"]["sources"][0]["prior_case"] == job["id"]
    assert any(link["note"] == "Unverified discovery lead" for link in board["connections"])


def test_case_updates_preserve_original_and_reuse_an_active_update(monkeypatch):
    monkeypatch.setattr(thread_research.argus, "installed_models", lambda: [])
    monkeypatch.setattr(thread_research.ResearchWorker, "run", lambda self: None)
    with TestClient(app) as client:
        job_id = str(uuid4())
        client.post("/api/thread/research", json={"id": job_id, "topic": "Review PLTR trade records", "online": False})
        assert app.state.thread_research.process()
        original = client.get(f"/api/thread/research/{job_id}").json()
        assert original["status"] == "completed"
        update = client.post(f"/api/thread/research/{job_id}/refresh").json()
        assert update["status"] == "queued"
        assert client.post(f"/api/thread/research/{job_id}/refresh").json()["id"] == update["id"]
        assert app.state.thread_research.process()
        refreshed = client.get(f"/api/thread/research/{update['id']}").json()
        assert refreshed["status"] == "completed"
        assert refreshed["report"]["changes"]["added_sources"] == 0
        assert client.get(f"/api/thread/research/{job_id}").json()["report"] == original["report"]
        versions = client.get(f"/api/thread/research/{update['id']}/versions").json()
        assert {version["id"] for version in versions["versions"]} == {job_id, update["id"]}
        assert versions["latest_id"] == update["id"]
