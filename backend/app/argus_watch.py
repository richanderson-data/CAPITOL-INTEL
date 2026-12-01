"""Persistent keyword watches for public reports and headlines."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import date, timedelta
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
from time import time
from uuid import UUID, uuid4
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import httpx
from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .argus_web import Source, federal_register, get_public, news_headlines, public_query
from .argus_storage import decode_packet, encode_packet, has_room
from .db import RAW_DIR, connect

router = APIRouter(prefix="/api/argus/watches", tags=["ARGUS"])
DAY = 86400


class WatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: list[str] = Field(min_length=1, max_length=4)

    @field_validator("terms")
    @classmethod
    def validate_terms(cls, terms: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(public_query(term).casefold() for term in terms))
        if any(len(term) < 3 or len(term) > 50 for term in cleaned):
            raise ValueError("Enter one to four public keywords or phrases, up to 50 characters each")
        return cleaned


class WatchControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def init_watches(path: Path):
    with connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS argus_watches (
                id TEXT PRIMARY KEY, terms TEXT NOT NULL UNIQUE, enabled INTEGER NOT NULL DEFAULT 1,
                next_run REAL NOT NULL, checked_at REAL, claimed_until REAL, warning TEXT
            );
            CREATE TABLE IF NOT EXISTS argus_watch_leads (
                watch_id TEXT NOT NULL REFERENCES argus_watches(id), key TEXT NOT NULL,
                discovered_at REAL NOT NULL, source TEXT NOT NULL, PRIMARY KEY(watch_id, key)
            );
            CREATE TABLE IF NOT EXISTS argus_watch_refresh (
                watch_id TEXT PRIMARY KEY REFERENCES argus_watches(id)
            );
            CREATE TABLE IF NOT EXISTS argus_watch_history (
                watch_id TEXT NOT NULL REFERENCES argus_watches(id), year INTEGER NOT NULL,
                pending INTEGER NOT NULL DEFAULT 1, claimed_until REAL, finished_at REAL, warning TEXT,
                sources BLOB, source_count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(watch_id, year)
            );
        """)


def watch_sources(terms: list[str], year: int | None = None) -> tuple[list[dict], list[str]]:
    quoted = " ".join(f'"{term}"' for term in terms)
    if year:
        since, before = f"{year}-01-01", f"{year + 1}-01-01"
        news_query = f"{quoted} after:{since} before:{before}"
        official_options = {"after": since, "before": before}
    else:
        since, before = (date.today() - timedelta(days=14)).isoformat(), None
        news_query, official_options = quoted + " when:14d", {}
    def publisher_records():
        from .public_news import search_news
        last = (date.fromisoformat(before) - timedelta(days=1)).isoformat() if before else date.today().isoformat()
        result = search_news(" ".join(terms), since, last, limit=12)
        return [Source(**{key: item.get(key) for key in ("title", "publisher", "url", "excerpt", "kind", "published")})
                for item in result["sources"]]
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {
            "Federal Register": pool.submit(federal_register, " ".join(terms), **official_options),
            "Google News": pool.submit(news_headlines, news_query, 30 if year else 12),
            "Public news service": pool.submit(publisher_records),
        }
        records, unavailable = [], []
        for provider, task in tasks.items():
            try:
                for item in task.result():
                    combined = item.title + " " + item.excerpt
                    if item.published and item.published >= since and (before is None or item.published < before) and all(
                            re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", combined, re.I) for term in terms):
                        records.append(asdict(item))
            except (httpx.HTTPError, ValueError, TypeError, KeyError, ElementTree.ParseError):
                unavailable.append(provider)
        return records, unavailable


def source_identity(item: dict) -> str:
    if item["kind"] != "News headline":
        return item["url"]
    return (item["publisher"] + ":" + item["title"]).casefold()


def house_reference(year: int, terms: list[str]) -> list[dict]:
    topic = " ".join(terms)
    if not re.search(r"\b(?:congress\w*|house|lawmakers?)\b", topic) or not re.search(r"\b(?:stocks?|filings?|disclos\w*)\b", topic):
        return []
    filename = f"{year}FD.zip"
    url = f"https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{filename}"
    cached = RAW_DIR / filename
    data = cached.read_bytes() if cached.is_file() else get_public(url)
    with ZipFile(BytesIO(data)) as archive:
        records = ElementTree.fromstring(archive.read(f"{year}FD.xml"))
    count = sum(record.findtext("FilingType") == "P" for record in records)
    if not count:
        raise ValueError("No periodic transaction reports in the House annual index")
    return [asdict(Source(f"{year} House periodic transaction report index", "U.S. House Clerk", url,
                          f"The annual index contains {count:,} entries tagged as periodic transaction reports. "
                          "Use the index to look up original disclosures for the year.", "Official filing index"))]


def check_due(path: Path) -> bool:
    now = time()
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        from .agent_control import is_paused
        if is_paused(db):
            return False
        candidate = db.execute("""
            SELECT id FROM argus_watches WHERE enabled = 1
            AND (id IN (SELECT watch_id FROM argus_watch_refresh) OR
                 ((SELECT automatic FROM argus_maintenance WHERE id=1)=1 AND next_run<=?))
            AND (claimed_until IS NULL OR claimed_until <= ?) ORDER BY next_run LIMIT 1
        """, (now, now)).fetchone()
        if not candidate:
            return False
        watch = db.execute("""
            UPDATE argus_watches SET claimed_until = ? WHERE id = ? AND enabled = 1
            AND (id IN (SELECT watch_id FROM argus_watch_refresh) OR
                 ((SELECT automatic FROM argus_maintenance WHERE id=1)=1 AND next_run<=?))
            AND (claimed_until IS NULL OR claimed_until <= ?) RETURNING id, terms, claimed_until
        """, (now + 60, candidate["id"], now, now)).fetchone()
    if watch is None:
        return False
    storage_open = has_room(path, 0)
    records, unavailable = watch_sources(json.loads(watch["terms"])) if storage_open else ([], [])
    packed = [(item, encode_packet(item)) for item in records]
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        room = storage_open and has_room(path, sum(len(packet) for _, packet in packed))
        warning = "Source unavailable: " + ", ".join(unavailable) if unavailable else None
        if not room:
            warning = "Local data budget reached. New leads were not saved."
        finished = db.execute("""
            UPDATE argus_watches SET claimed_until = NULL, next_run = ?, checked_at = ?, warning = ?
            WHERE id = ? AND claimed_until = ? AND enabled = 1
        """, (now + (3600 if unavailable else DAY), now, warning, watch["id"], watch["claimed_until"]))
        if finished.rowcount:
            db.execute("DELETE FROM argus_watch_refresh WHERE watch_id=?", (watch["id"],))
            for item, packet in packed if room else []:
                db.execute("INSERT OR IGNORE INTO argus_watch_leads VALUES (?, ?, ?, ?)", (
                    watch["id"], hashlib.sha256(source_identity(item).encode()).hexdigest(), now, packet,
                ))
    return True


@router.get("")
def watches(request: Request):
    with connect(request.app.state.argus_jobs.path) as db:
        automatic = bool(db.execute("SELECT automatic FROM argus_maintenance WHERE id=1").fetchone()[0])
        monitors = [dict(row) for row in db.execute("""
            SELECT *, id IN (SELECT watch_id FROM argus_watch_refresh) AS requested FROM argus_watches ORDER BY rowid DESC
        """)]
        historical = [dict(row) for row in db.execute("""
            SELECT watch_id, year, pending, finished_at, warning, source_count
            FROM argus_watch_history ORDER BY year DESC, watch_id
        """)]
        leads = [dict(row) for row in db.execute("""
            SELECT argus_watch_leads.*, argus_watches.terms FROM argus_watch_leads
            JOIN argus_watches ON argus_watches.id = argus_watch_leads.watch_id
            ORDER BY discovered_at DESC, argus_watch_leads.rowid DESC LIMIT 80
        """)]
    activity = Counter()
    for lead in leads:
        lead["source"] = decode_packet(lead["source"])
        lead["terms"] = json.loads(lead["terms"])
        activity.update(lead["terms"])
    for watch in monitors:
        watch["terms"] = json.loads(watch["terms"])
    return {"watches": monitors, "leads": leads, "activity": activity.most_common(12), "automatic": automatic, "history": historical}


@router.get("/{watch_id}/history/{year}")
def watch_history(watch_id: UUID, year: int, request: Request):
    with connect(request.app.state.argus_jobs.path) as db:
        row = db.execute("SELECT sources FROM argus_watch_history WHERE watch_id=? AND year=?", (str(watch_id), year)).fetchone()
    if row is None:
        raise HTTPException(404, "No historical collection for this watch and year.")
    return decode_packet(row["sources"]) if row["sources"] else []


@router.post("/refresh", status_code=202)
def request_refresh(request: Request, _: dict = Body(...)):
    worker = request.app.state.argus_jobs
    with connect(worker.path) as db:
        db.execute("INSERT OR IGNORE INTO argus_watch_refresh SELECT id FROM argus_watches WHERE enabled=1")
        pending = db.execute("SELECT count(*) FROM argus_watch_refresh").fetchone()[0]
    worker.wake.set()
    return {"queued": pending}


@router.post("/{watch_id}/backfill", status_code=202)
def request_history(watch_id: UUID, request: Request, _: dict = Body(...)):
    worker = request.app.state.argus_jobs
    current_year = date.today().year
    with connect(worker.path) as db:
        watch = db.execute("SELECT enabled FROM argus_watches WHERE id=?", (str(watch_id),)).fetchone()
        if watch is None:
            raise HTTPException(404, "Keyword watch unavailable")
        if not watch["enabled"]:
            raise HTTPException(409, "Resume this watch before looking up past sources.")
        db.executemany("""
            INSERT INTO argus_watch_history (watch_id, year) VALUES (?, ?)
            ON CONFLICT(watch_id, year) DO UPDATE SET pending=1
        """, [(str(watch_id), year) for year in range(current_year - 5, current_year)])
    worker.wake.set()
    return {"years": list(range(current_year - 5, current_year))}


def check_history_due(path: Path) -> bool:
    now = time()
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        from .agent_control import is_paused
        if is_paused(db):
            return False
        candidate = db.execute("""
            SELECT h.watch_id, h.year, w.terms FROM argus_watch_history h JOIN argus_watches w ON w.id=h.watch_id
            WHERE h.pending=1 AND w.enabled=1 AND (h.claimed_until IS NULL OR h.claimed_until<=?) ORDER BY h.year LIMIT 1
        """, (now,)).fetchone()
        if candidate is None:
            return False
        claim = db.execute("""
            UPDATE argus_watch_history SET claimed_until=? WHERE watch_id=? AND year=? AND pending=1
            AND (claimed_until IS NULL OR claimed_until<=?) RETURNING claimed_until
        """, (now + 60, candidate["watch_id"], candidate["year"], now)).fetchone()
    if claim is None:
        return False
    terms = json.loads(candidate["terms"])
    storage_open = has_room(path, 0)
    records, unavailable = watch_sources(terms, candidate["year"]) if storage_open else ([], [])
    if storage_open:
        try:
            records.extend(house_reference(candidate["year"], terms))
        except (httpx.HTTPError, OSError, ValueError, KeyError, BadZipFile, ElementTree.ParseError):
            unavailable.append("House Clerk index")
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT sources FROM argus_watch_history WHERE watch_id=? AND year=?",
                         (candidate["watch_id"], candidate["year"])).fetchone()
        prior = decode_packet(row["sources"]) if row["sources"] else []
        merged = {source_identity(item): item for item in prior + records}
        packet = encode_packet(sorted(merged.values(), key=lambda item: (
            item["kind"] == "Official filing index", item["published"] or ""), reverse=True))
        room = storage_open and has_room(path, len(packet))
        warning = "Source unavailable: " + ", ".join(unavailable) if unavailable else None
        if not room:
            warning = "Local data budget reached. New sources were not saved."
        db.execute("""
            UPDATE argus_watch_history SET pending=0, claimed_until=NULL, finished_at=?, warning=?, sources=?, source_count=?
            WHERE watch_id=? AND year=? AND claimed_until=?
        """, (time(), warning, packet if room else row["sources"], len(merged) if room else len(prior),
              candidate["watch_id"], candidate["year"], claim[0]))
    return True


@router.post("", status_code=201)
def create_watch(body: WatchRequest, request: Request):
    worker = request.app.state.argus_jobs
    terms = json.dumps(sorted(body.terms))
    with connect(worker.path) as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM argus_watches WHERE terms = ?", (terms,)).fetchone()
        if existing:
            raise HTTPException(409, "That keyword combination already has a watch.")
        watch_id = str(uuid4())
        db.execute("INSERT INTO argus_watches (id, terms, next_run) VALUES (?, ?, ?)", (watch_id, terms, time()))
    worker.wake.set()
    return {"id": watch_id}


@router.patch("/{watch_id}")
def control_watch(watch_id: UUID, body: WatchControl, request: Request):
    worker = request.app.state.argus_jobs
    with connect(worker.path) as db:
        updated = db.execute("UPDATE argus_watches SET enabled = ?, claimed_until = NULL, next_run = ? WHERE id = ? AND enabled != ?",
                             (body.enabled, time(), str(watch_id), body.enabled))
        if not updated.rowcount and db.execute("SELECT 1 FROM argus_watches WHERE id = ?", (str(watch_id),)).fetchone() is None:
            raise HTTPException(404, "Keyword watch unavailable")
        if not body.enabled:
            db.execute("DELETE FROM argus_watch_refresh WHERE watch_id=?", (str(watch_id),))
            db.execute("UPDATE argus_watch_history SET claimed_until=NULL WHERE watch_id=?", (str(watch_id),))
    worker.wake.set()
    return {"enabled": body.enabled}
