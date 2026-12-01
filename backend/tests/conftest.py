import pytest

from app import argus_jobs
from app import main
from app import thread_context


@pytest.fixture(autouse=True)
def isolate_research_jobs(monkeypatch, tmp_path, request):
    monkeypatch.setattr(argus_jobs, "JOBS_DB", tmp_path / "argus-jobs.sqlite3")
    monkeypatch.setattr(main, "HF_SNAPSHOT", tmp_path / "events-not-installed.json.gz")
    monkeypatch.setattr(main, "HISTORICAL_ARCHIVE", tmp_path / "backlog-not-installed.json.gz")
    monkeypatch.setattr(thread_context, "collect_context", lambda *args, **kwargs: {"sources": [], "coverage": []})
    if request.node.path.name != "test_public_news.py":
        from app import public_news
        monkeypatch.setattr(public_news, "search_news", lambda *args, **kwargs: {
            "sources": [], "coverage": [], "unavailable": [], "coverage_note": "Offline test fixture"})
