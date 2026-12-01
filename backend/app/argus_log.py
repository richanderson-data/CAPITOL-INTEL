"""Saved evidence packets that can be opened after a restart or read by THREAD."""

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request

from .argus_storage import decode_packet, encode_packet, has_room
from .db import connect

router = APIRouter(prefix="/api/argus/log", tags=["ARGUS"])


class ResearchLogFull(Exception):
    pass


def init_log(path: Path):
    with connect(path) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS argus_research_log (
                id TEXT PRIMARY KEY, question TEXT NOT NULL, summary TEXT NOT NULL,
                saved_at TEXT NOT NULL, archive_sha256 TEXT NOT NULL, evidence_count INTEGER NOT NULL,
                answer TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS argus_research_log_date ON argus_research_log (saved_at DESC)")


def save_answer(request: Request, question: str, answer: dict) -> str | None:
    sources = len(answer.get("records", [])) + len(answer.get("web", {}).get("sources", []))
    if answer.get("campaign"):
        sources += answer["campaign"]["stock_row_count"] + len(answer["campaign"]["sources"])
    if not sources:
        return None
    job_store = request.app.state.argus_jobs
    note_id = str(uuid4())
    packet = encode_packet(answer)
    with connect(job_store.path) as db:
        db.execute("BEGIN IMMEDIATE")
        if not has_room(job_store.path, len(packet)):
            raise ResearchLogFull
        db.execute("INSERT INTO argus_research_log VALUES (?, ?, ?, ?, ?, ?, ?)", (
            note_id, question, answer["summary"], datetime.now(timezone.utc).isoformat(timespec="seconds"),
            job_store.archive_sha256, sources, packet,
        ))
    return note_id


@router.get("")
def saved_notes(request: Request, offset: int = Query(0, ge=0, le=1_000_000),
                q: str = Query('', max_length=200), group_questions: bool = False):
    terms = q.strip().split()
    escaped = [term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_') for term in terms]
    match = ' AND '.join("(h.question || ' ' || h.summary) LIKE ? ESCAPE '\\'" for _ in terms) or '1=1'
    parameters = ['%' + term + '%' for term in escaped]
    if group_questions:
        query = f"""WITH ranked AS (
            SELECT *, rowid AS saved_order, row_number() OVER (PARTITION BY lower(trim(question)) ORDER BY saved_at DESC,rowid DESC) AS latest,
                      count(*) OVER (PARTITION BY lower(trim(question))) AS version_count
            FROM argus_research_log
        ) SELECT id,question,summary,saved_at,evidence_count,version_count,archive_sha256,saved_order FROM ranked r
          WHERE latest=1 AND EXISTS (SELECT 1 FROM argus_research_log h WHERE lower(trim(h.question))=lower(trim(r.question)) AND {match})"""
    else:
        query = f"SELECT id,question,summary,saved_at,evidence_count,1 AS version_count,archive_sha256,rowid AS saved_order FROM argus_research_log h WHERE {match}"
    with connect(request.app.state.argus_jobs.path) as db:
        total = db.execute(f'SELECT count(*) FROM ({query})', parameters).fetchone()[0]
        rows = db.execute(query + ' ORDER BY saved_at DESC,saved_order DESC LIMIT 21 OFFSET ?', [*parameters,offset]).fetchall()
    entries = []
    for row in rows[:20]:
        entry = dict(row)
        entry.pop('saved_order',None)
        entry['current_archive'] = entry.pop('archive_sha256') == request.app.state.argus_jobs.archive_sha256
        entries.append(entry)
    return {'entries':entries,'has_more':len(rows)>20,'total':total}


@router.get("/{note_id}")
def saved_note(note_id: UUID, request: Request):
    job_store = request.app.state.argus_jobs
    with connect(job_store.path) as db:
        result = db.execute("SELECT * FROM argus_research_log WHERE id = ?", (str(note_id),)).fetchone()
        versions = db.execute("SELECT id,saved_at,evidence_count,archive_sha256 FROM argus_research_log WHERE lower(trim(question))=lower(trim(?)) ORDER BY saved_at DESC,rowid DESC", (result['question'],)).fetchall() if result else []
        from .saved_research import cases_for_answer
        related_cases = cases_for_answer(db,str(note_id)) if result else []
    if result is None:
        raise HTTPException(404, "Research note unavailable")
    note = dict(result)
    note["answer"] = decode_packet(note["answer"])
    note["current_archive"] = note.pop("archive_sha256") == job_store.archive_sha256
    note['versions'] = [{**{key:row[key] for key in ('id','saved_at','evidence_count')}, 'current_archive':row['archive_sha256']==job_store.archive_sha256} for row in versions]
    note['latest_id'] = versions[0]['id'] if versions else note['id']
    note['related_cases'] = related_cases
    return note
