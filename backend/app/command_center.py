"""Read-only executive snapshot of the local archive and research workspaces."""

from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import urlsplit

from fastapi import APIRouter, Request

from .agent_control import overview as control_overview
from .argus_storage import decode_packet
from .db import connect
from .influence import influence_snapshot
from .thread_research import LEADS, executive_brief, valid_date

router = APIRouter(prefix="/api/command", tags=["Command Center"])


def compact(text, limit=540):
    value = " ".join(str(text or "").split())
    if len(value) <= limit:
        return value
    return value[:limit].rsplit(" ", 1)[0] + "…"


def public_url(value):
    if isinstance(value, str):
        url = urlsplit(value)
        if url.scheme in {"https", "http"} and url.netloc and not (url.username or url.password):
            return value
    return None


def archive_coverage(db, release):
    stats = db.execute("SELECT count(*) AS rows, min(trade_date) AS first_trade, max(trade_date) AS last_trade FROM transactions").fetchone()
    statuses = Counter(entry["status"] for entry in release["entries"])
    years = sorted({index["year"] for index in release.get("indices", [])})
    years = years or sorted({entry["index_year"] for entry in release["entries"] if entry.get("index_year")})
    return {
        "label": release["label"], "start_year": release.get("start_year", years[0] if years else None),
        "end_year": release.get("end_year", years[-1] if years else None),
        "indexed_filings": len(release["entries"]), "imported_filings": statuses["Imported"],
        "review_filings": statuses["Needs review"], "unavailable_filings": statuses["Source unavailable"],
        "transaction_rows": stats["rows"], "first_trade": stats["first_trade"], "last_trade": stats["last_trade"],
    }


def case_snapshot(item):
    report = decode_packet(item["report"])
    narrative = report.get("narrative") or {}
    readable = {source["id"]: source for source in report.get("sources", [])
                if source.get("excerpt") and source.get("kind") not in LEADS and public_url(source.get("url"))}
    if not readable:
        return None
    claims = narrative.get("claims", [])
    cited = (claim for claim in claims if claim.get("text") and claim.get("sources")
             and all(key in readable for key in claim["sources"]))
    finding_claim = next(cited, None)
    if finding_claim:
        citations = [readable[key] for key in dict.fromkeys(finding_claim["sources"])]
        finding = compact(finding_claim["text"])
    else:
        first = next(iter(readable.values()))
        if report.get("backtest"):
            brief = executive_brief(report)
            first = next((readable[source_id] for source_id in brief["evidence_ids"] if source_id in readable), first)
        citations, finding = [first], compact(first["excerpt"])
    dates = [source.get("event_date") or source.get("published") for source in citations]
    if finding_claim:
        dates = [finding_claim.get("event_date") or finding_claim.get("date"), *dates]
    dates = sorted(str(day) for value in dates if (day := valid_date(value)))
    return {
        "id": item["board_id"], "title": compact(narrative.get("title") or item["title"], 154),
        "finding": finding, "completed_at": report.get("completed_at") or item["updated_at"], "cited_finding": bool(finding_claim),
        "evidence_from": dates[0] if dates else None, "evidence_through": dates[-1] if dates else None,
        "citations": [{"id": source["id"], "title": compact(source.get("title"), 120),
                       "publisher": compact(source.get("publisher"), 80), "url": source["url"]} for source in citations[:3]],
    }


def recent_cases(db, tables):
    if not {"thread_research", "thread_boards"} <= tables:
        return []
    root = "coalesce(v.root_id, r.id)" if "thread_versions" in tables else "r.id"
    versions = "LEFT JOIN thread_versions v ON v.case_id = r.id" if "thread_versions" in tables else ""
    items = db.execute(f"""
        WITH versioned AS (
            SELECT r.board_id, r.report, b.title, b.updated_at,
                   row_number() OVER (PARTITION BY {root} ORDER BY r.created_at DESC, r.rowid DESC) AS version
            FROM thread_research r JOIN thread_boards b ON b.id = r.board_id
            {versions}
            WHERE r.status = 'completed' AND r.report IS NOT NULL
        )
        SELECT board_id, report, title, updated_at FROM versioned
        WHERE version = 1 ORDER BY updated_at DESC, board_id LIMIT 12
    """).fetchall()
    cases = []
    for item in items:
        try:
            case = case_snapshot(item)
        except (ValueError, KeyError, TypeError):
            continue
        if case:
            cases.append(case)
    return sorted(cases, key=lambda item: item["completed_at"], reverse=True)[:3]


INFLUENCE_KINDS = {
    "pac": "Direct PAC contributions",
    "super-pac": "Independent Super PAC spending",
    "lda": "Named LD-203 honorees",
}


@lru_cache(maxsize=1)
def influence_reach():
    snapshot = influence_snapshot()
    people = snapshot["members"]
    ranked = {kind: [] for kind in INFLUENCE_KINDS}
    periods = {kind: set() for kind in INFLUENCE_KINDS}
    for group in snapshot["groups"]:
        kind = group["kind"]
        if kind not in ranked:
            continue
        members = set()
        for record in group["records"]:
            person = people.get(record["member"])
            if person and person.get("candidate_id"):
                members.add(person["candidate_id"])
                periods[kind].add(record["date"][:4])
        if members:
            ranked[kind].append((group["name"], group["id"], len(members)))
    leaders = []
    for kind, groups in ranked.items():
        if not groups:
            continue
        groups.sort(key=lambda item: (-item[2], item[0].casefold(), item[1]))
        name, group_id, reach = groups[0]
        years = sorted(periods[kind])
        leaders.append({"group_id": group_id, "name": name, "kind": kind, "label": INFLUENCE_KINDS[kind],
                        "reach": reach, "ties": sum(item[2] == reach for item in groups), "period": years})
    return {"covered_candidates": len({person["candidate_id"] for person in people.values() if person.get("candidate_id")}),
            "coverage": snapshot.get("coverage", ""), "leaders": leaders}


def worker_snapshot(path, archive_sha256):
    status = control_overview(path, archive_sha256)
    counters = ("queued", "running", "failed")
    services = [{"label": service["label"], "href": service["href"],
                 **{key: service["counts"].get(key, 0) for key in counters}} for service in status["workflows"]]
    labels = {service["kind"]: service["label"] for service in status["workflows"]}
    failures = [{"label": labels.get(job["kind"], "Background work"), "title": compact(job["title"], 110),
                 "message": compact(job["error"], 150), "href": job["href"], "at": job["occurred_at"]}
                for job in status["jobs"] if job["status"] == "failed"]
    return {**{key: status["counts"][key] for key in counters}, "paused": status["paused"],
            "services": services, "failures": failures}


def latest_lab(db, tables, archive_sha256):
    if "lab_runs" not in tables:
        return None
    row = db.execute("""
        SELECT id, created_at, archive_sha256, report FROM lab_runs
        WHERE status = 'completed' AND report IS NOT NULL ORDER BY created_at DESC, rowid DESC LIMIT 1
    """).fetchone()
    if not row:
        return None
    try:
        report = decode_packet(row["report"])
        summary, settings = report["summary"], report["settings"]
        return {"id": row["id"], "completed_at": report.get("completed_at") or row["created_at"],
                "previous_release": row["archive_sha256"] != archive_sha256,
                "events": summary["events"], "mean_excess": summary["mean_excess"], "horizon": settings["horizon"],
                "start_year": settings["start"], "end_year": settings["end"]}
    except (ValueError, TypeError, KeyError):
        return None


@router.get("")
def command_snapshot(request: Request):
    state = request.app.state
    store = state.argus_jobs
    with connect(state.db_path) as archive_db:
        archive = archive_coverage(archive_db, state.release)
    with connect(store.path) as jobs_db:
        tables = {row[0] for row in jobs_db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        cases = recent_cases(jobs_db, tables)
        lab = latest_lab(jobs_db, tables, store.archive_sha256)
    workers = worker_snapshot(store.path, store.archive_sha256)
    try:
        influence = influence_reach()
    except FileNotFoundError:
        influence = None
    return {"archive": archive, "cases": cases, "influence": influence, "workers": workers, "lab": lab,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
