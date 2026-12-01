"""Automatically propose investigations and replay one historical window at a time."""

from datetime import date
from datetime import datetime, timezone
import hashlib
import logging
from threading import Event, Thread
from time import time
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from .argus_storage import decode_packet, encode_packet, has_room
from .db import connect
from .thread import now
from .thread_backtest import collect, evidence_for, fold_result, proposals
from .thread_research import Hypothesis, ResearchRequest, build_graph, executive_brief

router = APIRouter(prefix="/api/thread/discovery", tags=["THREAD"])
logger = logging.getLogger(__name__)
DAY = 86_400
PACE = 3
METHODS = {
    "persistence": "Select prior-year filers at or above the prior year's 75th-percentile filing count (minimum two). "
                   "Test whether that fixed threshold is reached again the next year.",
    "surge": "Select prior-year filers with at least three reports and at least twice their count a year earlier. "
             "Test whether they reach the 75th-percentile threshold fixed from the prior year.",
    "topics": "Select title terms appearing in at least two unique dated documents in the earlier year. "
              "Test whether those terms appear in the following year's collected documents.",
    "shared-pacs": "Find PAC pairs that each contributed to at least four covered campaigns and share at least three. "
                   "Flag those with at least half of their combined reach in common. Check if at least three of the same campaigns recur for both PACs the next year.",
}


class DiscoverySettings(BaseModel):
    start: int = Field(ge=2000)
    end: int
    automatic: bool

    @model_validator(mode="after")
    def completed_years(self):
        if not self.start < self.end < date.today().year or self.end - self.start >= 10:
            raise ValueError("Choose between two and ten completed calendar years.")
        return self


def init_discovery(path):
    with connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS thread_discovery_settings (
                id INTEGER PRIMARY KEY CHECK (id=1), start_year INTEGER NOT NULL,
                end_year INTEGER NOT NULL, automatic INTEGER NOT NULL DEFAULT 0, next_scan REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS thread_discovery_scans (
                id TEXT PRIMARY KEY, start_year INTEGER NOT NULL, end_year INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued', created_at REAL NOT NULL, lease REAL,
                stage TEXT NOT NULL DEFAULT 'Waiting to scan', processed INTEGER NOT NULL DEFAULT 0,
                fingerprint TEXT, corpus BLOB, coverage TEXT, error TEXT
            );
            CREATE INDEX IF NOT EXISTS thread_discovery_fingerprint ON thread_discovery_scans(fingerprint);
            CREATE TABLE IF NOT EXISTS thread_discovery_cases (
                id TEXT PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES thread_discovery_scans(id),
                title TEXT NOT NULL, signal TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL,
                targets BLOB NOT NULL, results BLOB NOT NULL, done INTEGER NOT NULL, total INTEGER NOT NULL,
                due REAL NOT NULL, board_id TEXT, error TEXT
            );
        """)
        db.execute("""CREATE TABLE IF NOT EXISTS thread_candidate_fingerprints (
            fingerprint TEXT PRIMARY KEY, job_id TEXT NOT NULL
        )""")
        end = date.today().year - 1
        db.execute("INSERT OR IGNORE INTO thread_discovery_settings (id,start_year,end_year) VALUES (1,?,?)", (end - 4, end))


def enqueue_scan(db, start, end):
    active = db.execute("SELECT id FROM thread_discovery_scans WHERE status IN ('queued','running') LIMIT 1").fetchone()
    if active:
        return active["id"]
    scan_id = str(uuid4())
    db.execute("INSERT INTO thread_discovery_scans (id,start_year,end_year,created_at) VALUES (?,?,?,?)",
               (scan_id, start, end, time()))
    return scan_id


def coverage_of(corpus):
    return {"years": {year: entry["filings"] for year, entry in corpus["archive"].items()},
            "unavailable_years": corpus["missing"], "dated_documents": len(corpus["documents"])}


def make_board(case, corpus, folds, store):
    source_list = evidence_for(case["signal"], corpus, folds)
    study = ResearchRequest(id=case["id"], topic=case["title"], framework="chronology")
    hypotheses = [
        Hypothesis(question="Could changes in coverage explain the apparent pattern?",
                   test="Compare the underlying years and check for participant turnover, district changes and missing collections."),
        Hypothesis(question="Could the result differ in another historical period?",
                   test="Repeat the fixed rule on the next independently collected annual index or evidence window."),
    ]
    if case["signal"] == "shared-pacs":
        hypotheses = [
            Hypothesis(question="Could shared recipients reflect a preference for incumbents?",
                       test="Compare repeated overlap among incumbents and challengers in the same election cycle."),
            Hypothesis(question="Could committee assignments explain some of the overlap?",
                       test="Compare dated assignments for shared recipients with recipients who only appear in one PAC’s records."),
        ]
    coverage = coverage_of(corpus)
    board, report = build_graph(study, source_list, [], hypotheses, store.month, store.indexed_filings, 0)
    totals = {key: sum(fold[key] for fold in folds) for key in ("signal_n", "signal_hits", "comparison_n", "comparison_hits")}
    topics = case["signal"] == "topics"
    pacs = case["signal"] == "shared-pacs"
    report.update(
        coverage=f"Scanned {sum(coverage['years'].values()):,} annual filing-index entries and "
                 f"{coverage['dated_documents']} dated saved documents in {corpus['start']}–{corpus['end']}.",
        summary="THREAD proposed this case from the collected record and tested a fixed rule on later periods.",
        method="Walk-forward backtest", completed_at=now(), passes=[], unavailable=[],
        backtest={
            "rule": METHODS[case["signal"]], "folds": folds, "totals": totals,
            "comparison": "Other eligible PAC pairs below half shared reach" if pacs else
                          "Other terms present earlier" if topics else "Other observed name–district pairs",
            "outcome": "Both PACs contributed to at least three of the same campaigns again" if pacs else
                       "Appears in the collected later-year titles" if topics else "Meets the fixed later-year filing count threshold",
            "caveat": ("Collected titles have uneven coverage. A term missing here may appear elsewhere."
                       if topics else "Shared campaign recipients are an observed overlap in FEC records for the covered members. "
                       "The test measures repeat overlap in this sample." if pacs else
                       "Counts are unique indexed reports. A name–district pair absent from a later index counts as zero "
                                      "appearances for that pair. Turnover and district changes can affect that result."),
        },
    )
    if pacs:
        covered = {row["member"] for groups in corpus.get("political", {}).values()
                   for group in groups.values() for row in group["records"]}
        report["coverage"] = f"The FEC extract has matching direct-contribution records for {len(covered):,} covered House candidates in 2023–2024."
    return board, report


class DiscoveryWorker:
    def __init__(self, store):
        self.store = store
        self.wake = Event()
        self.stop = Event()
        self.thread = Thread(target=self.run, daemon=True, name="thread-discovery")

    def start(self):
        init_discovery(self.store.path)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join()

    def run(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                if not self.scan():
                    self.advance_case()
            except Exception:
                logger.exception("THREAD background discovery error")
            self.wake.wait(1)

    def scan(self):
        path, timestamp = self.store.path, time()
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            from .agent_control import is_paused
            if is_paused(db):
                return False
            settings = db.execute("SELECT * FROM thread_discovery_settings WHERE id=1").fetchone()
            if settings["automatic"] and settings["next_scan"] <= timestamp:
                enqueue_scan(db, settings["start_year"], settings["end_year"])
                db.execute("UPDATE thread_discovery_settings SET next_scan=? WHERE id=1", (timestamp + DAY,))
            scan = db.execute("""
                SELECT * FROM thread_discovery_scans
                WHERE status='queued' OR (status='running' AND lease <= ?) ORDER BY created_at LIMIT 1
            """, (timestamp,)).fetchone()
            if scan is None:
                return False
            lease = timestamp + 90
            scan_id = scan["id"]
            db.execute("UPDATE thread_discovery_scans SET status='running',lease=? WHERE id=?", (lease, scan_id))

        def progress(year, processed):
            with connect(path) as db:
                db.execute("UPDATE thread_discovery_scans SET stage=?,processed=? WHERE id=? AND lease=?",
                           (f"Reading {year} records", processed, scan_id, lease))

        try:
            corpus = collect(path, scan["start_year"], scan["end_year"], progress)
            from .thread_candidates import candidates as narrative_candidates
            narratives = narrative_candidates(self.store, scan["start_year"], scan["end_year"])
            first_of_kind = {}
            for candidate in narratives:
                first_of_kind.setdefault(candidate["kind"], candidate)
            narratives = [*first_of_kind.values(), *[item for item in narratives if item not in first_of_kind.values()]]
            corpus["narrative_candidates"] = narratives
            corpus["discovery_version"] = 2
            packet = encode_packet(corpus)
            fingerprint = hashlib.sha256(packet).hexdigest()
            details = encode_packet(coverage_of(corpus))
            candidates = [] if narratives else proposals(corpus)
            refreshes = []
            with connect(path) as db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM thread_discovery_scans WHERE id=? AND lease=?", (scan_id, lease)).fetchone():
                    return True
                duplicate = db.execute("SELECT 1 FROM thread_discovery_scans WHERE fingerprint=?", (fingerprint,)).fetchone()
                if not has_room(path, len(details) + (0 if duplicate else len(packet))):
                    raise ValueError("The local data budget is full.")
                message = ("No new evidence in this window" if duplicate else "Proposals queued" if candidates or narratives
                           else "Needs evidence across comparable years")
                db.execute("""
                    UPDATE thread_discovery_scans SET status='completed',stage=?,processed=end_year-start_year+1,
                    fingerprint=?,coverage=?,corpus=?,lease=NULL WHERE id=? AND lease=?
                """, (message, None if duplicate else fingerprint, details, None if duplicate else packet, scan_id, lease))
                queued_count = 0
                for candidate in narratives:
                    if queued_count == 3:
                        break
                    fingerprint = candidate["fingerprint"]
                    prior = db.execute("SELECT job_id FROM thread_candidate_fingerprints WHERE fingerprint=?", (fingerprint,)).fetchone()
                    if prior:
                        if settings["automatic"] and len(refreshes) < 3:
                            latest = db.execute("""SELECT r.id,r.status,r.created_at FROM thread_research r
                                LEFT JOIN thread_versions v ON v.case_id=r.id
                                WHERE r.id=? OR v.root_id=? ORDER BY r.created_at DESC,r.rowid DESC LIMIT 1""",
                                (prior["job_id"], prior["job_id"])).fetchone()
                            if latest and latest["status"] == "completed" and (
                                    datetime.now(timezone.utc) - datetime.fromisoformat(latest["created_at"])).total_seconds() >= DAY:
                                refreshes.append(latest["id"])
                        continue
                    queued_count += 1
                    case_id = str(uuid5(NAMESPACE_URL, "thread-case:" + fingerprint))
                    study = ResearchRequest(id=case_id, topic=candidate["topic"], framework="chronology", online=True,
                                            filing=candidate["filing"], row=candidate["row"], year=candidate["year"])
                    db.execute("""INSERT OR IGNORE INTO thread_research
                        (id,topic,framework,status,stage,request,created_at,archive_sha256)
                        VALUES (?,?,'chronology','queued','Gathering context for the case',?,?,?)""",
                        (case_id, study.topic, encode_packet(study.model_dump(mode="json")), now(), self.store.archive_sha256))
                    db.execute("INSERT OR IGNORE INTO thread_candidate_context VALUES (?,?)", (case_id, encode_packet(candidate)))
                    db.execute("INSERT INTO thread_candidate_fingerprints VALUES (?,?)", (fingerprint, case_id))
                if queued_count:
                    db.execute("UPDATE thread_discovery_scans SET stage=? WHERE id=?",
                               (f"{queued_count} evidence-backed cases queued for contextual research", scan_id))
                if not duplicate:
                    for signal, title, targets, warning in candidates:
                        trigger = {"persistence": "Found comparable annual filing counts", "surge": "Found sharp changes in prior-year filing counts",
                                   "topics": "Found repeated topics in dated sources", "shared-pacs": "Found PACs sharing campaign recipients"}[signal]
                        case = (str(uuid4()), scan_id, title, signal, "blocked" if warning else "queued",
                                "Waiting for dated evidence" if warning else trigger, encode_packet(targets), encode_packet([]),
                                0, len(targets), time() + PACE, None, warning)
                        db.execute("INSERT INTO thread_discovery_cases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", case)
            if refreshes:
                from .thread_research import queue_refresh
                for case_id in refreshes:
                    queue_refresh(case_id, self.store)
        except Exception as error:
            logger.exception("Could not scan THREAD evidence")
            message = str(error) if type(error) is ValueError else "The evidence scan could not finish."
            with connect(path) as db:
                db.execute("UPDATE thread_discovery_scans SET status='failed',stage='Scan stopped',error=?,lease=NULL WHERE id=? AND lease=?",
                           (message, scan_id, lease))
        return True

    def advance_case(self):
        path, timestamp = self.store.path, time()
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            case = db.execute("""
                SELECT c.*,s.corpus,s.created_at FROM thread_discovery_cases c
                JOIN thread_discovery_scans s ON s.id=c.scan_id
                WHERE c.status IN ('queued','running')
                ORDER BY c.status='running' DESC, s.created_at, c.rowid LIMIT 1
            """).fetchone()
            if case is None or case["due"] > timestamp:
                return
            from .agent_control import is_paused
            if case["status"] == "queued" and is_paused(db):
                return
            try:
                corpus = decode_packet(case["corpus"])
                targets = decode_packet(case["targets"])
                folds = decode_packet(case["results"])
                if case["status"] == "queued":
                    db.execute("UPDATE thread_discovery_cases SET status='running',stage=?,due=? WHERE id=?",
                               (f"Cooking · preparing {targets[0]} holdout", timestamp + PACE, case["id"]))
                elif len(folds) < len(targets):
                    folds.append(fold_result(case["signal"], targets[len(folds)], corpus))
                    done = len(folds)
                    stage = f"Cooking · preparing {targets[done]} holdout" if done < len(targets) else "Checking results and source links"
                    db.execute("UPDATE thread_discovery_cases SET stage=?,results=?,done=?,due=? WHERE id=?",
                               (stage, encode_packet(folds), done, timestamp + PACE, case["id"]))
                else:
                    board, report = make_board(case, corpus, folds, self.store)
                    packet = encode_packet(board.model_dump(mode="json", exclude={"title"}))
                    evidence = encode_packet(report)
                    if not has_room(path, len(packet) + len(evidence)):
                        raise ValueError("The local data budget is full.")
                    case_id = case["id"]
                    completed = now()
                    db.execute("INSERT INTO thread_boards VALUES (?,?,1,?,?)", (case_id, board.title, completed, packet))
                    db.execute("""
                        INSERT INTO thread_research (id,topic,framework,status,stage,request,created_at,archive_sha256,board_id,report)
                        VALUES (?,?,'chronology','completed','Board ready',?,?,?, ?,?)
                    """, (case_id, board.title, encode_packet({}), completed, self.store.archive_sha256, case_id, evidence))
                    db.execute("UPDATE thread_discovery_cases SET status='completed',stage='Case ready',board_id=? WHERE id=?",
                               (case_id, case_id))
            except Exception as error:
                # Roll back any partial publish before recording the terminal state.
                db.rollback()
                logger.exception("Could not finish THREAD backtest")
                message = str(error) if type(error) is ValueError else "The backtest could not finish."
                db.execute("UPDATE thread_discovery_cases SET status='failed',stage='Backtest stopped',error=? WHERE id=?",
                           (message, case["id"]))


@router.get("")
def state(request: Request):
    path = request.app.state.argus_jobs.path
    with connect(path) as db:
        settings = dict(db.execute("SELECT * FROM thread_discovery_settings WHERE id=1").fetchone())
        scan = db.execute("""
            SELECT id,start_year,end_year,status,stage,processed,coverage,error FROM thread_discovery_scans
            ORDER BY created_at DESC LIMIT 1
        """).fetchone()
        cases = [dict(item) for item in db.execute("""
            SELECT id,scan_id,title,status,stage,done,total,due,board_id,error FROM thread_discovery_cases
            ORDER BY status='running' DESC, status='queued' DESC,
                     CASE WHEN status='queued' THEN rowid ELSE -rowid END LIMIT 30
        """)]
        boards = [dict(item) for item in db.execute("SELECT id,title,updated_at FROM thread_boards ORDER BY updated_at DESC, id")]
        reports = db.execute("""
            SELECT b.id, r.report FROM thread_boards b JOIN thread_research r ON r.id=b.id
            WHERE r.status='completed' AND r.report IS NOT NULL
            ORDER BY b.updated_at DESC, b.id LIMIT 100
        """).fetchall()
        research = db.execute("""
            SELECT topic,stage FROM thread_research WHERE status IN ('queued','running')
            ORDER BY status='running' DESC, created_at LIMIT 1
        """).fetchone()
        narrative_jobs = [dict(row) for row in db.execute("""
            SELECT r.id,r.topic AS title,r.status,r.stage,r.board_id,r.error
            FROM thread_research r JOIN thread_candidate_context c ON c.job_id=r.id
            ORDER BY r.created_at DESC,r.rowid DESC LIMIT 30
        """)]
        version_rows = db.execute("""SELECT v.root_id,r.id FROM thread_versions v
            JOIN thread_research r ON r.id=v.case_id WHERE r.status='completed'
            ORDER BY r.created_at DESC,r.rowid DESC""").fetchall()
    briefs = {}
    metadata = {}
    for item in reports:
        try:
            report = decode_packet(item["report"])
            briefs[item["id"]] = executive_brief(report)
            candidate = report.get("candidate") or {}
            event_dates = [claim.get("date") for claim in (report.get("narrative") or {}).get("claims", [])]
            event_dates.extend(source.get("event_date") or (source.get("published") if source.get("filing") else None)
                               for source in report.get("sources", []))
            years = [int(value[:4]) for value in event_dates if isinstance(value, str)
                     and len(value) >= 4 and value[:4].isdigit() and 1900 <= int(value[:4]) <= date.today().year]
            metadata[item["id"]] = {
                "entities": candidate.get("entities") or sorted({source["reporting_member"] for source in report.get("sources", [])
                                                               if source.get("reporting_member")}),
                "period": [min(years), max(years)] if years else None,
                "score": candidate.get("score"), "reason": candidate.get("reason"),
                "score_parts": candidate.get("score_parts", []),
                "organizations": sorted({entity["name"] for source in report.get("sources", [])
                    for entity in source.get("entities", []) if entity.get("kind") == "organization"}
                    | {source["company_hint"] for source in report.get("sources", []) if source.get("company_hint")})}
        except (ValueError, KeyError, TypeError):
            logger.warning("Could not read saved THREAD brief %s", item["id"])
    for board in boards:
        if board["id"] in briefs:
            board["brief"] = briefs[board["id"]]
            board.update(metadata[board["id"]])
    latest_versions, hidden_versions = {}, set()
    for version in version_rows:
        if version["root_id"] in latest_versions:
            hidden_versions.add(version["id"])
        else:
            latest_versions[version["root_id"]] = version["id"]
    boards = [board for board in boards if board["id"] not in hidden_versions]
    clock = time()
    ahead = 0
    for case in cases:
        if case["status"] in {"running", "queued"}:
            delay = max(ahead, case["due"] - clock, 0)
            ahead = delay + (case["total"] - case["done"] + int(case["status"] == "queued")) * PACE
            case["estimate_seconds"] = max(1, round(ahead))
        else:
            case["estimate_seconds"] = None
        del case["due"]
    for job in narrative_jobs:
        job.update(done=int(job["status"] == "completed"), total=1, estimate_seconds=None)
    scan_info = dict(scan) if scan else None
    if scan_info and scan_info["coverage"]:
        scan_info["coverage"] = decode_packet(scan_info["coverage"])
    return {"settings": settings, "scan": scan_info, "cases": cases, "boards": boards, "narrative_jobs": narrative_jobs,
            "active_research": dict(research) if research else None}


@router.patch("")
def configure(body: DiscoverySettings, request: Request):
    worker = request.app.state.thread_discovery
    with connect(worker.store.path) as db:
        previous = db.execute("SELECT * FROM thread_discovery_settings WHERE id=1").fetchone()
        changed = (body.start, body.end, body.automatic) != (previous["start_year"], previous["end_year"], bool(previous["automatic"]))
        db.execute("UPDATE thread_discovery_settings SET start_year=?,end_year=?,automatic=?,next_scan=? WHERE id=1",
                   (body.start, body.end, body.automatic, time() if changed and body.automatic else previous["next_scan"]))
    worker.wake.set()
    return {"automatic": body.automatic}


@router.post("/narrative", status_code=201)
def narrative(request: Request):
    from .thread_narrative import save_narrative
    return save_narrative(request.app.state.argus_jobs)


@router.post("/scan", status_code=202)
def scan_now(body: DiscoverySettings, request: Request):
    worker = request.app.state.thread_discovery
    with connect(worker.store.path) as db:
        db.execute("BEGIN IMMEDIATE")
        if not has_room(worker.store.path, 0):
            raise HTTPException(507, "The local data budget is full.")
        scan_id = enqueue_scan(db, body.start, body.end)
    worker.wake.set()
    return {"id": scan_id}
