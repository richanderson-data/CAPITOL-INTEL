"""Opt-in ARGUS maintenance while the local service is running."""

import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time

from fastapi import APIRouter, Body, Request
from pydantic import BaseModel, ConfigDict

from .argus import supported_claim
from .argus_storage import DATA_LIMIT, compress_older_packets, data_bytes, decode_packet
from .db import RAW_DIR, ROOT, connect, list_transactions, pack_row

router = APIRouter(prefix="/api/argus/maintenance", tags=["ARGUS"])
WEEK = 7 * 86400
logger = logging.getLogger(__name__)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    automatic: bool


def init_maintenance(path: Path) -> None:
    with connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS argus_maintenance (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                automatic INTEGER NOT NULL DEFAULT 0,
                next_check REAL NOT NULL DEFAULT 0,
                requested INTEGER NOT NULL DEFAULT 0,
                claimed_until REAL
            );
            INSERT OR IGNORE INTO argus_maintenance (id) VALUES (1);
            CREATE TABLE IF NOT EXISTS argus_check_runs (
                id INTEGER PRIMARY KEY, completed_at REAL NOT NULL, checks TEXT NOT NULL
            );
        """)


def result(name, status, detail):
    return {"name": name, "status": status, "detail": detail}


def command_check(name, command, directory=ROOT, *, limit=60, env=None):
    try:
        done = subprocess.run(command, cwd=directory, env=env, text=True, errors="replace", timeout=limit,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    except FileNotFoundError:
        return result(name, "unavailable", "Required development tool is unavailable.")
    except subprocess.TimeoutExpired:
        return result(name, "failed", f"Check exceeded {limit} seconds.")
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    detail_lines = lines[-1:] if done.returncode == 0 else lines[-4:]
    return result(name, "passed" if done.returncode == 0 else "failed",
                  "\n".join(detail_lines)[-900:] if detail_lines else "No problems reported.")


def check_archive(path, release):
    with connect(path) as db:
        rows = list_transactions(db)
    actual = {(row["filing_id"], row["row_number"]): pack_row(row) for row in rows}
    expected, cached, bad_files = {}, 0, []
    for entry in release["entries"]:
        if entry["status"] == "Imported":
            filing = entry["filing"]
            for row in filing["transactions"]:
                expected[(entry["filing_id"], row["row_number"])] = pack_row({**filing, **row})
        if entry.get("sha256"):
            index_year = entry.get("index_year") or entry["filed"][:4]
            document = RAW_DIR / f"house-{index_year}-{entry['filing_id']}.pdf"
            if document.is_file():
                cached += 1
                if hashlib.sha256(document.read_bytes()).hexdigest() != entry["sha256"]:
                    bad_files.append(entry["filing_id"])
    matches = actual == expected
    detail = f"{len(rows)} transaction rows compared with the archived release. {cached} cached PDFs checked."
    if not matches:
        detail += " Some transaction rows differ from the saved release."
    if bad_files:
        detail += " PDF fingerprints differ for " + ", ".join(bad_files[:6]) + "."
    return result("Archive and filing evidence", "passed" if matches and not bad_files else "failed", detail), actual


def check_notes(path, archive_sha, actual):
    issues, examined = [], 0
    with connect(path) as db:
        notes = db.execute("SELECT id, answer, archive_sha256 FROM argus_research_log ORDER BY rowid DESC LIMIT 250")
        for note in notes:
            examined += 1
            try:
                answer = decode_packet(note["answer"])
                records = answer.get("records", []) + [
                    row for stock in answer.get("campaign", {}).get("stocks", []) for row in stock["records"]
                ]
                web = answer.get("web", {})
                sources = {source["id"]: source for source in web.get("sources", [])}
                claims = web.get("claims", [])
                if note["archive_sha256"] == archive_sha and any(
                        actual.get((row["filing_id"], row["row_number"])) != row for row in records):
                    issues.append(note["id"][:8])
                elif any(not claim["sources"] or any(number not in sources for number in claim["sources"])
                         or not supported_claim(claim["text"], [sources[number] for number in claim["sources"]])
                         for claim in claims):
                    issues.append(note["id"][:8])
            except (KeyError, ValueError, TypeError):
                issues.append(note["id"][:8])
    detail = f"Checked {examined} recent saved notes for matching rows, citation IDs, and claim checks."
    if issues:
        detail += " Review note IDs " + ", ".join(issues[:6]) + "."
    return result("Saved research evidence", "failed" if issues else "passed", detail)


def run_checks(path, archive_path, release, archive_sha):
    archive, actual = check_archive(archive_path, release)
    checks = [archive, check_notes(path, archive_sha, actual)]
    checks.append(result("Evidence compression", "passed", f"Compressed {compress_older_packets(path)} older evidence packets. New packets are compressed as they are saved."))
    tests = ROOT / "backend" / "tests"
    if tests.is_dir():
        checks.append(command_check("Backend tests", [sys.executable, "-m", "pytest", str(tests), "-q"],
                                    env={**os.environ, "PYTHONPATH": str(ROOT / "backend")}))
    else:
        checks.append(result("Backend tests", "unavailable", "This installation does not include the source test suite."))
    frontend = ROOT / "frontend"
    node = shutil.which("node")
    tsc = frontend / "node_modules" / "typescript" / "bin" / "tsc"
    vite = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    if node and tsc.is_file() and vite.is_file():
        types = command_check("Frontend type check", [node, str(tsc), "--noEmit"], frontend)
        checks.append(types)
        if types["status"] == "passed":
            with TemporaryDirectory(prefix="argus-build-") as directory:
                checks.append(command_check("Frontend build", [node, str(vite), "build", "--outDir", directory], frontend))
    else:
        checks.append(result("Frontend checks", "unavailable", "Node.js and the project's frontend dependencies are required."))
    if (ROOT / ".git").exists():
        checks.append(command_check("Git diff check", ["git", "diff", "--check"], limit=10,
                                    env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}))
    return checks


def check_maintenance_due(path, archive_path, release, archive_sha):
    now = time()
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        from .agent_control import is_paused
        if is_paused(db):
            return False
        pending = db.execute("""
            SELECT 1 FROM argus_maintenance WHERE id=1 AND (requested=1 OR (automatic=1 AND next_check<=?))
            AND (claimed_until IS NULL OR claimed_until<=?)
        """, (now, now)).fetchone()
        if not pending:
            return False
        claim = db.execute("""
            UPDATE argus_maintenance SET claimed_until=? WHERE id=1
            AND (requested=1 OR (automatic=1 AND next_check<=?)) AND (claimed_until IS NULL OR claimed_until<=?)
            RETURNING claimed_until
        """, (now + 300, now, now)).fetchone()
    if not claim:
        return False

    try:
        checks = run_checks(path, archive_path, release, archive_sha)
    except Exception:
        logger.exception("ARGUS maintenance failed")
        checks = [result("Local audit", "failed", "ARGUS could not finish checking the local evidence store.")]

    completed = time()
    with connect(path) as db:
        updated = db.execute("""
            UPDATE argus_maintenance SET next_check=?, requested=0, claimed_until=NULL
            WHERE id=1 AND claimed_until=?
        """, (completed + WEEK, claim["claimed_until"]))
        if updated.rowcount:
            db.execute("INSERT INTO argus_check_runs(completed_at, checks) VALUES (?, ?)", (completed, json.dumps(checks)))
    return True


@router.get("")
def get_maintenance(request: Request):
    path = request.app.state.argus_jobs.path
    with connect(path) as db:
        settings = dict(db.execute("SELECT * FROM argus_maintenance WHERE id=1").fetchone())
        reports = [dict(row) for row in db.execute("SELECT * FROM argus_check_runs ORDER BY id DESC LIMIT 12")]
    for report in reports:
        report["checks"] = json.loads(report["checks"])
    return {**settings, "reports": reports, "used_bytes": data_bytes(path.parent), "limit_bytes": DATA_LIMIT}


@router.patch("")
def update_maintenance(body: Settings, request: Request):
    worker = request.app.state.argus_jobs
    with connect(worker.path) as db:
        db.execute("UPDATE argus_maintenance SET automatic=? WHERE id=1", (body.automatic,))
    worker.wake.set()
    return {"automatic": body.automatic}


@router.post("/check", status_code=202)
def queue_check(request: Request, _: dict = Body(...)):
    worker = request.app.state.argus_jobs
    with connect(worker.path) as db:
        db.execute("UPDATE argus_maintenance SET requested=1 WHERE id=1")
    worker.wake.set()
    return {"queued": True}
