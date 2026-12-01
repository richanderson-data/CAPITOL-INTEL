"""Persistent local ARGUS jobs and source-backed briefs."""

from collections import defaultdict
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
from threading import Event, Thread
from time import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from .argus_maintenance import check_maintenance_due
from .argus_watch import check_due, check_history_due
from .db import DATA_DIR, connect, list_transactions, pack_row

router = APIRouter(prefix="/api/argus/jobs", tags=["ARGUS"])
JOBS_DB = DATA_DIR / "argus-jobs.sqlite3"
LEASE_SECONDS = 20
logger = logging.getLogger(__name__)


class JobRequest(BaseModel):
    workflow: Literal["crypto_review"]


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def crypto_brief(rows: list[dict], indexed_filings: int) -> dict:
    groups = defaultdict(list)
    for row in rows:
        if row["asset_type_code"] == "CT":
            groups[row["member_name"], row["state_district"]].append(pack_row(row))

    members = []
    matching_filings = set()
    for (name, district), records in sorted(groups.items()):
        purchases = sum(row["action"] == "Purchase" for row in records)
        matching_filings.update(row["filing_id"] for row in records)
        members.append({
            "name": name.removeprefix("Hon. "), "district": district,
            "purchases": purchases, "sales": len(records) - purchases, "records": records,
        })
    return {
        "indexed_filings": indexed_filings,
        "filings_with_searchable_rows": len({row["filing_id"] for row in rows}),
        "searched_rows": len(rows),
        "matching_rows": sum(len(group["records"]) for group in members),
        "matching_filings": len(matching_filings),
        "members": members,
    }


class ReviewWorker:
    def __init__(self, archive_db: Path, release: dict, archive_sha256: str):
        self.path = JOBS_DB
        self.archive_db = archive_db
        self.release = release
        self.month = release.get("month") or release["label"]
        self.archive_sha256 = archive_sha256
        self.indexed_filings = len(release["entries"])
        self.stopping = Event()
        self.wake = Event()
        self.thread = Thread(target=self.run, name="argus-review", daemon=True)

    def start(self):
        with connect(self.path) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS crypto_reviews (
                    id TEXT PRIMARY KEY,
                    archive_sha256 TEXT NOT NULL UNIQUE,
                    archive_month TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
                    queued_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    attempt INTEGER NOT NULL DEFAULT 0,
                    lease_until REAL,
                    error TEXT,
                    brief TEXT
                )
            """)
        self.thread.start()

    def close(self):
        self.stopping.set()
        self.wake.set()
        self.thread.join()

    def public_job(self, row: sqlite3.Row, *, include_brief: bool = False) -> dict:
        info = {key: row[key] for key in (
            "id", "archive_month", "status", "queued_at", "started_at", "finished_at", "error",
        )}
        info["current_archive"] = row["archive_sha256"] == self.archive_sha256
        if not info["current_archive"] and info["status"] in ("queued", "running"):
            info["status"] = "failed"
            info["error"] = "This review was started on an earlier archive. Start a review of the current archive."
        if include_brief:
            info["brief"] = json.loads(row["brief"]) if row["brief"] is not None else None
        return info

    def list_jobs(self) -> list[dict]:
        with connect(self.path) as db:
            rows = db.execute("""
                SELECT id, archive_sha256, archive_month, status, queued_at, started_at, finished_at, error
                FROM crypto_reviews ORDER BY archive_sha256 = ? DESC, queued_at DESC, id LIMIT 20
            """, (self.archive_sha256,)).fetchall()
        return [self.public_job(row) for row in rows]

    def detail(self, job_id: str) -> dict | None:
        with connect(self.path) as db:
            row = db.execute("SELECT * FROM crypto_reviews WHERE id = ?", (job_id,)).fetchone()
        return self.public_job(row, include_brief=True) if row else None

    def enqueue(self) -> dict:
        with connect(self.path) as db:
            db.execute("""
                INSERT INTO crypto_reviews (id, archive_sha256, archive_month, status, queued_at)
                VALUES (?, ?, ?, 'queued', ?)
                ON CONFLICT (archive_sha256) DO UPDATE SET
                    status = 'queued', queued_at = excluded.queued_at,
                    started_at = NULL, finished_at = NULL, lease_until = NULL, error = NULL
                WHERE crypto_reviews.status = 'failed'
            """, (str(uuid4()), self.archive_sha256, self.month, timestamp()))
            row = db.execute("SELECT * FROM crypto_reviews WHERE archive_sha256 = ?", (self.archive_sha256,)).fetchone()
        self.wake.set()
        return self.public_job(row, include_brief=True)

    def run(self):
        while True:
            self.wake.clear()
            if self.stopping.is_set():
                return
            from .agent_control import is_paused
            if is_paused(self.path):
                self.wake.wait(timeout=2)
                continue
            try:
                if (self.process_review() or check_due(self.path)
                        or check_maintenance_due(self.path, self.archive_db, self.release, self.archive_sha256)
                        or check_history_due(self.path)):
                    continue
            except sqlite3.Error:
                logger.exception("Could not process the ARGUS review queue")
            self.wake.wait(timeout=2)

    def process_review(self) -> bool:
        now = time()
        with connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            from .agent_control import is_paused
            if is_paused(db):
                return False
            pending = db.execute("""
                SELECT id FROM crypto_reviews
                WHERE archive_sha256 = ? AND (status = 'queued' OR (status = 'running' AND lease_until <= ?))
            """, (self.archive_sha256, now)).fetchone()
            if pending is None:
                return False
            claimed = db.execute("""
                UPDATE crypto_reviews
                SET status = 'running', started_at = COALESCE(started_at, ?), attempt = attempt + 1,
                    lease_until = ?
                WHERE id = ? AND (status = 'queued' OR (status = 'running' AND lease_until <= ?))
                RETURNING id, attempt
            """, (timestamp(), now + LEASE_SECONDS, pending["id"], now)).fetchone()
        if claimed is None:
            return False

        error = None
        brief = None
        try:
            with connect(self.archive_db) as db:
                rows = list_transactions(db)
            brief = json.dumps(crypto_brief(rows, self.indexed_filings))
        except Exception:
            logger.exception("Could not build the ARGUS crypto brief")
            error = "The archive review failed. Try running it again."

        with connect(self.path) as db:
            db.execute("""
                UPDATE crypto_reviews
                SET status = ?, finished_at = ?, error = ?, brief = ?, lease_until = NULL
                WHERE id = ? AND status = 'running' AND attempt = ?
            """, ("failed" if error else "completed", timestamp(), error, brief, claimed["id"], claimed["attempt"]))
        return True


@router.get("")
def list_jobs(request: Request):
    return request.app.state.argus_jobs.list_jobs()


@router.post("")
def start_review(_job: JobRequest, request: Request, response: Response):
    job = request.app.state.argus_jobs.enqueue()
    response.status_code = 200 if job["status"] == "completed" else 202
    return job


@router.get("/{job_id}")
def get_job(job_id: UUID, request: Request):
    job = request.app.state.argus_jobs.detail(str(job_id))
    if job is None:
        raise HTTPException(404, "This research job could not be found.")
    return job
