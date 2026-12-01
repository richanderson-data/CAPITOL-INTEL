from time import monotonic, sleep

from fastapi.testclient import TestClient

from app import argus_jobs
from app.db import connect
from app.main import app


def wait_for_job(client, job_id):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        response = client.get(f"/api/argus/jobs/{job_id}")
        assert response.status_code == 200
        job = response.json()
        if job["status"] in {"completed", "failed"}:
            return job
        sleep(0.01)
    raise AssertionError("ARGUS did not finish the review")


def test_review_saves_exact_archive_rows_across_application_restarts():
    with TestClient(app) as client:
        assert client.get("/api/argus/jobs").json() == []
        created = client.post("/api/argus/jobs", json={"workflow": "crypto_review"})
        assert created.status_code == 202
        assert created.json()["status"] == "queued"
        job_id = created.json()["id"]
        archive_rows = client.get("/api/transactions").json()
        completed = wait_for_job(client, job_id)
        assert completed["status"] == "completed"
        assert completed["started_at"] and completed["finished_at"]
        brief = completed["brief"]
        vault = client.get("/api/vault").json()
        assert brief["indexed_filings"] == len(vault["records"])
        assert brief["searched_rows"] == len(archive_rows)
        assert brief["filings_with_searchable_rows"] == len({row["filing_id"] for row in archive_rows})
        crypto_rows = {(row["filing_id"], row["row_number"]): row for row in archive_rows if row["asset_type_code"] == "CT"}
        assert brief["matching_rows"] == len(crypto_rows)
        assert brief["matching_filings"] == len({filing_id for filing_id, _ in crypto_rows})
        cited = {
            (row["filing_id"], row["row_number"]): row for group in brief["members"] for row in group["records"]
        }
        assert cited.keys() == crypto_rows.keys()
        for key, citation in cited.items():
            assert citation == {field: crypto_rows[key][field] for field in citation}
        for group in brief["members"]:
            assert {row["member_name"].removeprefix("Hon. ") for row in group["records"]} == {group["name"]}
            assert group["purchases"] == sum(row["action"] == "Purchase" for row in group["records"])
            assert group["sales"] == sum(row["action"] == "Sale" for row in group["records"])

    with TestClient(app) as client:
        assert [job["id"] for job in client.get("/api/argus/jobs").json()] == [job_id]
        assert client.get(f"/api/argus/jobs/{job_id}").json() == completed
        repeated = client.post("/api/argus/jobs", json={"workflow": "crypto_review"})
        assert repeated.status_code == 200
        assert repeated.json() == completed


def test_review_recovers_an_interrupted_claim_after_restart(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(argus_jobs.ReviewWorker, "process_review", lambda self: False)
        with TestClient(app) as client:
            job = client.post("/api/argus/jobs", json={"workflow": "crypto_review"}).json()
            repeat = client.post("/api/argus/jobs", json={"workflow": "crypto_review"}).json()
            assert repeat["id"] == job["id"]
            with connect(argus_jobs.JOBS_DB) as db:
                db.execute("UPDATE crypto_reviews SET status = 'running', attempt = 1, lease_until = 0 WHERE id = ?", (job["id"],))

    with TestClient(app) as client:
        recovered = wait_for_job(client, job["id"])
        assert recovered["status"] == "completed"
        assert recovered["brief"]["matching_rows"] == 2
    with connect(argus_jobs.JOBS_DB) as db:
        row = db.execute("SELECT attempt FROM crypto_reviews WHERE id = ?", (job["id"],)).fetchone()
        assert row["attempt"] == 2
