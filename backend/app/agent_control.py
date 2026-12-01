"""Background work status and persistent control of future worker claims."""

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from time import time

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, StrictBool

from .db import connect

router = APIRouter(prefix="/api/agent-control", tags=["Agent Control"])
STATUSES = ("running", "queued", "failed", "needs_review", "completed")
WORKFLOWS = {
    "crypto_review": ("Crypto disclosure review", "#argus-review"),
    "thread_research": ("THREAD research", "#thread"),
    "thread_scan": ("THREAD discovery scans", "#activity?tab=automation"),
    "thread_backtest": ("THREAD historical checks", "#activity?tab=automation"),
    "maintenance": ("Archive and evidence checks", "#activity?tab=automation"),
    "keyword_watch": ("Keyword watches", "#argus-watch"),
    "keyword_backfill": ("Historical keyword lookups", "#argus-watch"),
    "research_lab": ("Research Lab", "#lab"),
}


class WorkerControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paused: StrictBool


def utc_timestamp(value):
    if value is None or value == 0:
        return None
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds") if isinstance(value, (int, float)) else value


def init_agent_control(path: Path):
    with connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS agent_control_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
                changed_at REAL
            );
            INSERT OR IGNORE INTO agent_control_settings (id) VALUES (1);
        """)


def worker_state(db):
    try:
        row = db.execute("SELECT paused, changed_at FROM agent_control_settings WHERE id=1").fetchone()
    except sqlite3.OperationalError as error:
        if str(error) != "no such table: agent_control_settings":
            raise
        row = None
    return {"paused": bool(row[0]) if row else False, "changed_at": utc_timestamp(row[1]) if row else None}


def is_paused(path_or_connection: Path | sqlite3.Connection) -> bool:
    """Read the flag inside a claim transaction when the worker already holds one."""
    if isinstance(path_or_connection, sqlite3.Connection):
        return worker_state(path_or_connection)["paused"]
    with connect(path_or_connection) as db:
        return worker_state(db)["paused"]


def set_paused(path, paused):
    with connect(path) as db:
        db.execute("UPDATE agent_control_settings SET paused=?, changed_at=? WHERE id=1 AND paused != ?",
                   (paused, time(), paused))
        return worker_state(db)


def job(kind, identifier, title, status, stage=None, error=None, occurred_at=None, href=None):
    return {"id": str(identifier), "kind": kind, "title": title, "status": status, "stage": stage,
            "error": error, "occurred_at": utc_timestamp(occurred_at), "href": href or WORKFLOWS[kind][1]}


def ledger(db, query, parameters=()):
    counts = {row["status"]: row["total"] for row in db.execute(
        f"WITH activity AS ({query}) SELECT status, COUNT(*) AS total FROM activity GROUP BY status", parameters)}
    rows = [dict(row) for row in db.execute(f"""
        WITH activity AS ({query})
        SELECT * FROM activity ORDER BY status='running' DESC, status='queued' DESC, occurred_at DESC, id DESC LIMIT 16
    """, parameters)]
    return counts, rows


def runtime_jobs(db, now, archive_sha, tables):
    queries = {
        "crypto_review": ("crypto_reviews", """
            SELECT id, 'Crypto disclosure review · ' || archive_month AS title,
                CASE WHEN archive_sha256 != :archive AND status IN ('queued','running') THEN 'failed'
                     WHEN status='running' AND lease_until <= :now THEN 'queued' ELSE status END AS status,
                CASE WHEN status='running' AND lease_until <= :now AND archive_sha256=:archive THEN 'Waiting to retry' END AS stage,
                CASE WHEN archive_sha256 != :archive AND status IN ('queued','running') THEN 'This review used an earlier archive.'
                     ELSE error END AS error,
                COALESCE(finished_at, started_at, queued_at) AS occurred_at, NULL AS board_id FROM crypto_reviews
        """),
        "thread_research": ("thread_research", """
            SELECT id, topic AS title,
                CASE WHEN status='running' AND lease_until <= :now THEN 'queued' ELSE status END AS status,
                CASE WHEN status='running' AND lease_until <= :now THEN 'Waiting to retry' ELSE stage END AS stage,
                error, created_at AS occurred_at, board_id FROM thread_research
        """),
        "thread_scan": ("thread_discovery_scans", """
            SELECT id, 'House disclosure scan · ' || start_year || '–' || end_year AS title,
                CASE WHEN status='running' AND lease <= :now THEN 'queued' ELSE status END AS status,
                CASE WHEN status='running' AND lease <= :now THEN 'Waiting to retry' ELSE stage END AS stage,
                error, created_at AS occurred_at, NULL AS board_id FROM thread_discovery_scans
        """),
        "thread_backtest": ("thread_discovery_cases", """
            SELECT c.id, c.title, c.status, c.stage, c.error, s.created_at AS occurred_at, c.board_id
            FROM thread_discovery_cases c JOIN thread_discovery_scans s ON s.id=c.scan_id
        """),
        "keyword_backfill": ("argus_watch_history", """
            SELECT h.watch_id || ':' || h.year AS id, h.year || ' keyword lookup' AS title,
                CASE WHEN h.pending=1 AND h.claimed_until > :now THEN 'running'
                     WHEN h.pending=1 AND w.enabled=1 THEN 'queued'
                     WHEN h.pending=1 THEN 'paused'
                     WHEN h.warning IS NOT NULL THEN 'needs_review' ELSE 'completed' END AS status,
                'Keyword watch' AS stage, h.warning AS error, h.finished_at AS occurred_at, NULL AS board_id
            FROM argus_watch_history h JOIN argus_watches w ON w.id=h.watch_id
        """),
        "research_lab": ("lab_runs", """
            SELECT id, 'Disclosure event study' AS title,
                CASE WHEN status='running' AND lease_until <= :now THEN 'queued' ELSE status END AS status,
                CASE WHEN status='running' AND lease_until <= :now THEN 'Waiting to retry' ELSE stage END AS stage,
                error, created_at AS occurred_at, NULL AS board_id FROM lab_runs
        """),
    }
    result = {}
    for kind, (table, query) in queries.items():
        if table not in tables:
            continue
        counts, rows = ledger(db, query, {"now": now, "archive": archive_sha})
        activities = []
        for row in rows:
            board_id = row.pop("board_id")
            href = f"#thread?case={board_id}" if board_id else None
            if kind == "thread_research" and not board_id:
                href = f"#thread?case={row['id']}"
            if kind == "crypto_review":
                href = f"#argus-review?job={row['id']}"
            if kind == "research_lab":
                href = f"#lab?run={row['id']}"
            activities.append(job(kind, row.pop("id"), href=href, **row))
        result[kind] = (counts, activities)
    return result


def maintenance_jobs(db, now, tables):
    if "argus_maintenance" not in tables:
        return None, None
    settings = db.execute("SELECT automatic, next_check, requested, claimed_until FROM argus_maintenance WHERE id=1").fetchone()
    if not settings:
        return None, None
    activities = []
    if settings["claimed_until"] and settings["claimed_until"] > now:
        activities.append(job("maintenance", "current", "Archive and evidence checks", "running", "Local audit underway"))
    elif settings["requested"] or (settings["automatic"] and settings["next_check"] <= now):
        activities.append(job("maintenance", "current", "Archive and evidence checks", "queued"))
    if "argus_check_runs" in tables:
        for row in db.execute("SELECT id, completed_at, checks FROM argus_check_runs ORDER BY id DESC"):
            try:
                checks = json.loads(row["checks"])
                failed = [item["name"] for item in checks if item.get("status") == "failed"]
                unavailable = [item["name"] for item in checks if item.get("status") == "unavailable"]
                issues = []
                if failed:
                    issues.append("Failed · " + ", ".join(failed))
                if unavailable:
                    issues.append("Unavailable · " + ", ".join(unavailable))
                error = ". ".join(issues) or None
                status = "failed" if failed else "needs_review" if unavailable else "completed"
            except (ValueError, TypeError, KeyError, AttributeError):
                status, error = "needs_review", "Saved check details could not be read."
            activities.append(job("maintenance", row["id"], "Archive and evidence checks", status, error=error,
                                  occurred_at=row["completed_at"]))
    settings_view = {"id": "maintenance", "label": "Maintenance checks", "automatic": bool(settings["automatic"]),
                     "detail": "Weekly while the app runs", "next_at": utc_timestamp(settings["next_check"] or now),
                     "href": "#activity?tab=automation"}
    return (Counter(item["status"] for item in activities), activities[:12]), settings_view


def watch_jobs(db, now, automatic, tables):
    if "argus_watches" not in tables:
        return None, None
    rows = db.execute("""
        SELECT w.id, w.terms, w.enabled, w.next_run, w.checked_at, w.warning, w.claimed_until,
               EXISTS(SELECT 1 FROM argus_watch_refresh WHERE watch_id=w.id) AS requested
        FROM argus_watches w ORDER BY w.checked_at DESC, w.next_run
    """).fetchall()
    activities = []
    enabled = [row for row in rows if row["enabled"]]
    for row in rows:
        if row["enabled"] and row["claimed_until"] and row["claimed_until"] > now:
            status = "running"
        elif row["enabled"] and (row["requested"] or (automatic and row["next_run"] <= now)):
            status = "queued"
        elif row["checked_at"]:
            status = "needs_review" if row["warning"] else "completed"
        else:
            continue
        try:
            label = " · ".join(json.loads(row["terms"]))
        except (ValueError, TypeError):
            label = "Keyword watch"
        warning = row["warning"] if status == "needs_review" else None
        activities.append(job("keyword_watch", row["id"], label, status, "Keyword watch", warning, row["checked_at"]))
    settings = {"id": "keyword_watch", "label": "Keyword watches", "automatic": bool(automatic and enabled),
                "detail": f"{len(enabled)} enabled {'watch' if len(enabled) == 1 else 'watches'}",
                "next_at": utc_timestamp(min((row["next_run"] for row in enabled), default=None)), "href": "#argus-watch"}
    return (Counter(item["status"] for item in activities), activities[:16]), settings


def discovery_schedule(db, now, tables):
    if "thread_discovery_settings" not in tables:
        return None
    row = db.execute("SELECT automatic, next_scan, start_year, end_year FROM thread_discovery_settings WHERE id=1").fetchone()
    if not row:
        return None
    return {"id": "discovery", "label": "THREAD discovery", "automatic": bool(row["automatic"]),
            "detail": f"Daily while the app runs · {row['start_year']}–{row['end_year']}",
            "next_at": utc_timestamp(row["next_scan"] or now), "href": "#activity?tab=automation"}


def overview(path, archive_sha):
    now = time()
    with connect(path) as db:
        db.execute("BEGIN")
        state = worker_state(db)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        histories = runtime_jobs(db, now, archive_sha, tables)
        maintenance, maintenance_schedule = maintenance_jobs(db, now, tables)
        automatic = maintenance_schedule["automatic"] if maintenance_schedule else False
        watches, watch_schedule = watch_jobs(db, now, automatic, tables)
        if maintenance:
            histories["maintenance"] = maintenance
        if watches:
            histories["keyword_watch"] = watches
        schedules = [item for item in (discovery_schedule(db, now, tables), maintenance_schedule, watch_schedule) if item]

    totals = Counter()
    activities = []
    workflows = []
    for kind, (label, href) in WORKFLOWS.items():
        if kind not in histories:
            continue
        counts, rows = histories[kind]
        totals.update(counts)
        activities.extend(rows)
        workflows.append({"kind": kind, "label": label, "href": href, "counts": counts})
    activities.sort(key=lambda item: (item["occurred_at"] or "", item["id"]), reverse=True)
    activities.sort(key=lambda item: STATUSES.index(item["status"]) if item["status"] in STATUSES else len(STATUSES))
    return {**state, "as_of": utc_timestamp(now), "counts": {status: totals[status] for status in STATUSES},
            "jobs": activities[:30], "workflows": workflows, "schedules": schedules}


@router.get("")
def get_overview(request: Request):
    worker = request.app.state.argus_jobs
    return overview(worker.path, worker.archive_sha256)


@router.patch("")
def update_pause(body: WorkerControl, request: Request):
    app = request.app
    worker = app.state.argus_jobs
    result = set_paused(worker.path, body.paused)
    for attribute in ("argus_jobs", "thread_research", "thread_discovery", "lab"):
        if agent := getattr(app.state, attribute, None):
            agent.wake.set()
    return result
