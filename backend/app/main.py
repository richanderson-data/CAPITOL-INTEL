"""Local API and static frontend for the House filing archive."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
import gzip
import hashlib
import json
from tempfile import TemporaryDirectory

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from .hf_disclosures import SNAPSHOT as HF_SNAPSHOT, load_catalog
from .event_research import router as events_router
from .review_priority import build_index as build_review_index, router as review_router
from .argus import router as argus_router
from .argus_jobs import ReviewWorker, router as jobs_router
from .argus_log import init_log, router as log_router
from .argus_maintenance import init_maintenance, router as maintenance_router
from .argus_watch import init_watches, router as watch_router
from .backfill import ARCHIVE as HISTORICAL_ARCHIVE
from .db import RAW_DIR, ROOT, init_schema, replace_filing, connect, list_filings, list_transactions, overview
from .thread import init_thread, router as thread_router
from .thread_discovery import DiscoveryWorker, router as thread_discovery_router
from .influence import router as influence_router
from .thread_research import ResearchWorker, router as thread_research_router
from .vault import ARCHIVE
from .laboratory import LabWorker, router as lab_router
from .agent_control import init_agent_control, router as control_router
from .command_center import router as command_router
from .public_news import router as news_router
from .nexus_analysis import router as nexus_analysis_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    snapshot = gzip.decompress(HISTORICAL_ARCHIVE.read_bytes()) if HISTORICAL_ARCHIVE.is_file() else ARCHIVE.read_bytes()
    release = json.loads(snapshot)
    release.setdefault("label", datetime.strptime(release["month"], "%Y-%m").strftime("%B %Y") if "month" in release else "House archive")
    release.setdefault("indices", [{"year": int(release["month"][:4]), "url": release["index_url"]}] if "month" in release else [])
    for entry in release["entries"]:
        entry.setdefault("index_year", int(entry["filed"][:4]))
    with TemporaryDirectory(prefix="capitol-vault-") as directory:
        _app.state.db_path = Path(directory) / "vault.sqlite3"
        with connect(_app.state.db_path) as db:
            init_schema(db)
            for entry in release["entries"]:
                if entry["status"] == "Imported":
                    replace_filing(db, entry["filing"])
        with connect(_app.state.db_path) as db:
            _app.state.review_priorities = build_review_index(list_transactions(db), release["entries"])
        _app.state.event_catalog = load_catalog(HF_SNAPSHOT)
        _app.state.event_score_cache = {}
        _app.state.release = release
        _app.state.entries_by_id = {entry["filing_id"]: entry for entry in release["entries"]}
        jobs = ReviewWorker(_app.state.db_path, release, hashlib.sha256(snapshot).hexdigest())
        jobs.event_catalog = _app.state.event_catalog
        init_log(jobs.path)
        init_watches(jobs.path)
        init_maintenance(jobs.path)
        init_thread(jobs.path, release)
        init_agent_control(jobs.path)
        research = ResearchWorker(jobs)
        discovery = DiscoveryWorker(jobs)
        lab = LabWorker(jobs)
        research.start()
        discovery.start()
        jobs.start()
        lab.start()
        _app.state.argus_jobs = jobs
        _app.state.thread_research = research
        _app.state.thread_discovery = discovery
        _app.state.lab = lab
        try:
            yield
        finally:
            await asyncio.gather(asyncio.to_thread(jobs.close), asyncio.to_thread(research.close), asyncio.to_thread(discovery.close), asyncio.to_thread(lab.close))


app = FastAPI(title="CAPITOL INTEL", version="1.0.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=4096, compresslevel=1)


def purchase_brief(db, year):
    """Find the stock ticker appearing in the most distinct purchase filings."""
    params = (f"{year}-01-01", f"{int(year) + 1}-01-01")
    rows = db.execute("""
        WITH purchases AS (
            SELECT upper(ticker) AS symbol, filing_id, row_number, trade_date, asset_name
            FROM transactions
            WHERE asset_type_code = 'ST' AND action = 'Purchase'
              AND ticker IS NOT NULL AND ticker != '' AND trade_date >= ? AND trade_date < ?
        ), leader AS (
            SELECT symbol FROM purchases GROUP BY symbol
            ORDER BY count(DISTINCT filing_id) DESC, symbol LIMIT 1
        )
        SELECT p.*, f.member_name FROM purchases p
        JOIN leader USING (symbol) JOIN filings f USING (filing_id)
        ORDER BY trade_date DESC, filing_id, row_number
    """, params).fetchall()
    if not rows:
        return None
    filings = {}
    for row in rows:
        filings.setdefault(row["filing_id"], dict(filing_id=row["filing_id"], row=row["row_number"],
                           member=row["member_name"], date=row["trade_date"]))
    return dict(year=year, ticker=rows[0]["symbol"], asset=rows[0]["asset_name"],
                purchases=len(rows), filings=list(filings.values()))


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "1.0.0", "stage": "research", "application": "CAPITOL INTEL"}


@app.get("/api/overview")
def get_overview():
    with connect(app.state.db_path) as db:
        summary = overview(db)
        trade_years = [row[0] for row in db.execute("SELECT DISTINCT substr(trade_date,1,4) FROM transactions ORDER BY 1 DESC")]
        summary["purchase_brief"] = purchase_brief(db, trade_years[0]) if trade_years else None
    indexed = len(app.state.release["entries"])
    imported = summary["filing_count"]
    unavailable = sum(entry["status"] == "Source unavailable" for entry in app.state.release["entries"])
    label = app.state.release["label"]
    summary.update(sample_label=f"{label} House filings", archive_label=label, trade_years=trade_years, indexed_filings=indexed, coverage_note=(
        f"{label} · {imported:,} of {indexed:,} indexed filings have searchable transactions. "
        f"{indexed - imported - unavailable:,} filings need review."
        + (f" {unavailable:,} source PDFs are unavailable locally." if unavailable else "")
    ))
    return summary


def cached_pdf_path(entry: dict) -> Path | None:
    filename = f"house-{entry['index_year']}-{entry['filing_id']}.pdf"
    path = RAW_DIR / filename
    if entry.get("sha256") and path.is_file():
        return path
    return None


@app.get("/api/vault")
def vault_index():
    release = app.state.release
    records = []
    for entry in release["entries"]:
        record = {k: v for k, v in entry.items() if k != "filing"}
        filing = entry.get("filing", {})
        record["name"] = filing.get("member_name", record["name"]).removeprefix("Hon. ")
        record["transactions"] = [
            {k: tx[k] for k in ("row_number", "asset_name", "ticker")}
            for tx in filing.get("transactions", [])
        ]
        record["cached_pdf_url"] = f"/api/filings/{entry['filing_id']}/pdf" if cached_pdf_path(entry) else None
        records.append(record)
    return {"month": release.get("month", release["label"]), "label": release["label"],
            "index_url": release["indices"][-1]["url"], "indices": release["indices"], "records": records}


@app.get("/api/filings")
def get_filings():
    with connect(app.state.db_path) as db:
        filings = list_filings(db)
    for filing in filings:
        filename = filing["raw_filename"]
        filing["cached_pdf_url"] = (
            f"/api/filings/{filing['filing_id']}/pdf"
            if Path(filename).name == filename and (RAW_DIR / filename).exists()
            else None
        )
    return filings


@app.get("/api/transactions")
def get_transactions(
    search: str = Query(default="", max_length=120),
    member: str = Query(default="", max_length=120),
    action: str = Query(default="", pattern="^(|Purchase|Sale|Exchange)$"),
    trade_year: int | None = Query(default=None, ge=1900, le=2100),
):
    with connect(app.state.db_path) as db:
        return list_transactions(db, search=search, member=member, action=action, trade_year=trade_year)


@app.get("/api/filings/{filing_id}/pdf")
def get_cached_pdf(filing_id: str):
    entry = app.state.entries_by_id.get(filing_id)
    path = cached_pdf_path(entry) if entry else None
    if not path:
        raise HTTPException(404, "Cached PDF unavailable")
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise HTTPException(409, "Cached PDF differs from archived fingerprint")
    return FileResponse(path, media_type="application/pdf", filename=path.name, content_disposition_type="inline")


app.include_router(events_router)
app.include_router(review_router)
app.include_router(argus_router)
app.include_router(jobs_router)
app.include_router(log_router)
app.include_router(watch_router)
app.include_router(maintenance_router)
app.include_router(thread_research_router)
app.include_router(thread_discovery_router)
app.include_router(thread_router)
app.include_router(influence_router)
app.include_router(lab_router)
app.include_router(control_router)
app.include_router(command_router)
app.include_router(news_router)
app.include_router(nexus_analysis_router)

DIST_DIR = ROOT / "frontend" / "dist"
if DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=DIST_DIR, html=True), name="frontend")
