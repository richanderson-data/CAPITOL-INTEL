"""Publication-aware event studies and purged walk-forward model evaluation."""
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import logging
import math
from threading import Event, Thread
from time import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import market
from .argus_storage import decode_packet, encode_packet, has_room
from .db import connect, list_transactions
from .thread_identity import reconcile_rows

router = APIRouter(prefix="/api/lab", tags=["Research laboratory"])
logger = logging.getLogger(__name__)
FEATURES = ["Lower disclosed range (log)", "Upper disclosed range (log)", "Disclosure delay in days",
            "Earlier known member purchases (90 days)", "Earlier known ticker purchases (90 days)", "Prior 20-session stock return"]


class StudyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID = Field(default_factory=uuid4)
    start: int = Field(default=2021, ge=2000, le=date.today().year)
    end: int = Field(default=2025, ge=2000, le=date.today().year)
    horizon: Literal[20, 60] = 20
    max_events: int = Field(default=200, ge=20, le=500)
    max_symbols: int = Field(default=20, ge=3, le=30)
    online: bool = True
    data_source: Literal["legacy", "events"] = "legacy"
    dataset_revision: str | None = Field(default=None,pattern=r"^[0-9a-f]{40}$")
    round_trip_bps: float = Field(default=20,ge=0,le=500)

    @model_validator(mode="after")
    def window(self):
        if self.start > self.end or self.end - self.start > 9:
            raise ValueError("Choose a research window of one to ten years")
        return self


def init_lab(path):
    with connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS lab_runs (
            id TEXT PRIMARY KEY,status TEXT NOT NULL,stage TEXT NOT NULL,created_at TEXT NOT NULL,
            archive_sha256 TEXT NOT NULL,request BLOB NOT NULL,report BLOB,error TEXT,lease_until REAL)""")


def select_events(rows, release, settings):
    filed = {entry["filing_id"]: entry["filed"] for entry in release["entries"]}
    grouped = {}
    eligible = 0
    for row in reconcile_rows(rows):
        day = filed.get(row["filing_id"], "")
        symbol = (row.get("ticker") or "").upper()
        if (row["action"] != "Purchase" or row["asset_type_code"] != "ST" or not market.SYMBOL.fullmatch(symbol)
                or not row["identity"]["usable_for_count"] or not f"{settings.start}-01-01" <= day <= f"{settings.end}-12-31"
                or row["trade_date"] > day):
            continue
        eligible += 1
        key = row["filing_id"], symbol
        event = grouped.setdefault(key, {**row, "filed": day, "ticker": symbol, "rows": []})
        event["rows"].append(row["row_number"])
    first_year = min((int(event["filed"][:4]) for event in grouped.values()), default=settings.start)
    counts = Counter(event["ticker"] for event in grouped.values() if int(event["filed"][:4]) == first_year)
    symbols = {symbol for symbol, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:settings.max_symbols]}
    buckets = defaultdict(list)
    for event in sorted(grouped.values(), key=lambda e: (e["filed"], e["filing_id"], e["ticker"])):
        if event["ticker"] in symbols:
            buckets[int(event["filed"][:4])].append(event)
    selected = []
    years = sorted(buckets)
    for position, year in enumerate(years):
        available = buckets[year]
        count = min(len(available), settings.max_events // len(years) + int(position < settings.max_events % len(years)))
        indexes = {round(i * (len(available) - 1) / (count - 1)) for i in range(count)} if count > 1 else ({0} if count else set())
        selected.extend(available[i] for i in sorted(indexes))
    return selected, {"eligible_rows": eligible, "distinct_filing_ticker_events": len(grouped), "sampled_events": len(selected),
                      "selected_symbols": sorted(symbols), "universe_cutoff": f"{first_year}-12-31",
                      "selection": "Fixed symbol cohort from the first filing year; evenly spaced retrospective events within each year"}


def observations(events, history, benchmark, horizon):
    output, omitted = [], Counter()
    benchmark = {row["date"]: row["close"] for row in benchmark["rows"]}
    member_days, ticker_days = defaultdict(list), defaultdict(list)
    for event in events:
        member_days[event["member_name"], event["state_district"]].append(event["filed"])
        ticker_days[event["ticker"]].append(event["filed"])
    # Availability of a later market outcome must never decide whether an earlier filing is counted.
    for event in sorted(events, key=lambda e: (e["filed"], e["filing_id"], e["ticker"])):
        symbol, filed = event["ticker"], event["filed"]
        member = event["member_name"], event["state_district"]
        packet = history.get(symbol)
        if not packet:
            omitted["Unavailable market history"] += 1
            continue
        rows = packet["rows"]
        days = [row["date"] for row in rows]
        entry = bisect_right(days, filed)
        exit_index = entry + horizon
        if entry == 0 or exit_index >= len(rows) or (date.fromisoformat(days[entry]) - date.fromisoformat(filed)).days > 7:
            omitted["Incomplete entry or holding window"] += 1
            continue
        first, last = rows[entry], rows[exit_index]
        if first["date"] not in benchmark or last["date"] not in benchmark or entry < 21:
            omitted["Missing matched benchmark or lagged window"] += 1
            continue
        earlier = (date.fromisoformat(filed) - timedelta(days=90)).isoformat()
        prior = lambda values: sum(earlier <= day < filed for day in values)
        stock_return = last["close"] / first["close"] - 1
        benchmark_return = benchmark[last["date"]] / benchmark[first["date"]] - 1
        features = [math.log1p(event["amount_min_usd"]), math.log1p(event["amount_max_usd"]),
                    (date.fromisoformat(filed) - date.fromisoformat(event["trade_date"])).days,
                    prior(member_days[member]), prior(ticker_days[symbol]),
                    rows[entry - 1]["close"] / rows[entry - 21]["close"] - 1]
        output.append(dict(member=event["member_name"].removeprefix("Hon. "), district=event["state_district"],
            ticker=symbol, filed=filed, trade_date=event["trade_date"], entry=first["date"], exit=last["date"],
            return_pct=100 * stock_return, benchmark_pct=100 * benchmark_return, excess_pct=100 * (stock_return - benchmark_return),
            features=features, target=int(stock_return > benchmark_return), filing_id=event["filing_id"],
            rows=event["rows"], source_url=event["source_url"], sha256=event["source_sha256"]))
    return output, dict(omitted)


def evaluate(observed):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import brier_score_loss, roc_auc_score, accuracy_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from threadpoolctl import threadpool_limits

    folds, predictions, last_coefficients = [], [], []
    for year in sorted({int(row["entry"][:4]) for row in observed}):
        boundary = f"{year}-01-01"
        train = [row for row in observed if row["exit"] < boundary]
        test = [row for row in observed if boundary <= row["entry"] <= f"{year}-12-31"]
        if len(train) < 20 or len(test) < 5 or len({row["target"] for row in train}) < 2:
            continue
        model = make_pipeline(StandardScaler(), LogisticRegression(C=1, max_iter=500, random_state=42))
        x_train, y_train = [row["features"] for row in train], [row["target"] for row in train]
        x_test, y_test = [row["features"] for row in test], [row["target"] for row in test]
        with threadpool_limits(limits=1):
            model.fit(x_train, y_train)
            probability = model.predict_proba(x_test)[:, 1]
        baseline = np.full(len(test), sum(y_train) / len(y_train))
        folds.append(dict(year=year, train=len(train), test=len(test), last_training_exit=max(row["exit"] for row in train),
            first_test_entry=min(row["entry"] for row in test), model_brier=float(brier_score_loss(y_test, probability)),
            baseline_brier=float(brier_score_loss(y_test, baseline)), accuracy=float(accuracy_score(y_test, probability >= .5)),
            auc=float(roc_auc_score(y_test, probability)) if len(set(y_test)) > 1 else None))
        predictions.extend(dict(filing_id=row["filing_id"], ticker=row["ticker"], entry=row["entry"],
                                target=row["target"], probability=float(p), baseline_probability=float(baseline[i]))
                           for i, (row, p) in enumerate(zip(test, probability)))
        last_coefficients = [dict(feature=name, weight=float(value)) for name, value in zip(FEATURES, model[-1].coef_[0])]
    groups = defaultdict(list)
    for row in observed:
        groups[row.get("member_id") or row["member"], "" if row.get("member_id") else row["district"]].append(row["excess_pct"])
    interval = None
    if len(groups) >= 5:
        generator = np.random.default_rng(42)
        clusters = list(groups.values())
        draws = [np.mean([value for i in generator.integers(0, len(clusters), len(clusters)) for value in clusters[i]]) for _ in range(500)]
        interval = [float(np.quantile(draws, .025)), float(np.quantile(draws, .975))]
    return dict(status="evaluated" if folds else "insufficient_data", folds=folds, predictions=predictions,
                coefficients=last_coefficients, confidence_interval=interval, member_clusters=len(groups),
                method="Fixed logistic regression, standardized on training data only; annual walk-forward evaluation, purged by outcome exit date",
                target="Stock adjusted-close return exceeds matched SPY return over the fixed holding window",
                baseline="Constant positive-class rate fitted on each training fold", features=FEATURES)


def run_study(settings, store, progress):
    progress("Selecting dated disclosures")
    from . import event_laboratory
    if settings.data_source=="events":
        catalog=getattr(store,"event_catalog",None)
        if catalog is None or settings.dataset_revision!=catalog['provenance']['revision']:
            raise ValueError("The pinned event snapshot is unavailable or changed. Start a new study.")
        events,coverage=event_laboratory.select_events(catalog,settings)
    else:
        with connect(store.archive_db) as db:rows=list_transactions(db)
        events,coverage=select_events(rows,store.release,settings)
    if not events:
        raise ValueError("No eligible listed-stock purchase disclosures were available in this filing window.")
    start = f"{settings.start - 1}-11-01"
    end = min(date.today(), date(settings.end + 1, 6, 1)).isoformat()
    symbols = sorted({event["ticker"] for event in events} | {"SPY"})
    progress(f"Loading market histories for {len(symbols)} securities")
    def load(symbol):
        try:
            return symbol, market.prices(symbol, start, end, settings.online), None
        except Exception as error:
            return symbol, None, type(error).__name__
    history, missing = {}, []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for symbol, packet, error in pool.map(load, symbols):
            if packet:
                history[symbol] = packet
            else:
                missing.append(dict(symbol=symbol, reason=error))
    if "SPY" not in history:
        raise ValueError("The SPY comparison history is unavailable. Enable price downloads or retry when the provider is reachable.")
    progress("Comparing matched holding windows")
    observed,omitted=(event_laboratory.observations(events,catalog,history,history["SPY"],settings.horizon)
                      if settings.data_source=="events" else observations(events,history,history["SPY"],settings.horizon))
    if not observed:
        raise ValueError("No complete stock and benchmark windows were available for these settings.")
    progress("Evaluating the model on later years")
    risk=event_laboratory.cost_and_risk(observed,settings.round_trip_bps)
    model = evaluate(observed)
    mean = lambda field: sum(row[field] for row in observed) / len(observed)
    summary = dict(events=len(observed), member_clusters=model["member_clusters"], mean_return=mean("return_pct"),
                   mean_benchmark=mean("benchmark_pct"), mean_excess=mean("excess_pct"), win_rate=sum(row["target"] for row in observed) / len(observed))
    return dict(summary=summary, risk=risk, settings=settings.model_dump(mode="json"), archive_sha256=store.archive_sha256,
        coverage={**coverage, "omitted": omitted, "unavailable_symbols": missing}, model=model, events=observed,
        market_sources=[{key: packet[key] for key in ("symbol", "source_url", "sha256", "retrieved_at", "adjustment")}
                        for packet in history.values()], completed_at=datetime.now(timezone.utc).isoformat(),
        event_provenance=store.event_catalog['provenance'] if settings.data_source=="events" else None,
        method=("Reconciled purchase events from the pinned dataset; first year only forms the universe, followed by evaluation years. Entry at the first full session close after filing-derived availability; use only the version active at entry. Preserve source-row index separately from printed PDF row IDs. Matched SPY closes and fixed stock-session holding horizon. " + risk['meaning']) if settings.data_source=="events" else "One purchase event per filing and stock; range and delay features use the first preserved purchase row. Entry at the first available session close strictly after the Clerk filing date; exit after the chosen stock-session horizon; matched SPY closes",
        limits=["Observed filing date is a proxy for public availability; exact posting times are unavailable.",
                "Equal-weight event averages are not portfolio returns. Reported dollar ranges do not determine position weights.",
                "The universe is a deterministic sample of imported disclosures. Missing and delisted symbols can cause selection bias.",
                ("Legacy archive: includes later amendments and retrospectively spaced samples; use the reconciled-event study for historical version selection." if settings.data_source=="legacy" else "Event availability is publisher-derived from filing dates; full-year cohort formation is excluded from evaluation. Later corrections cannot alter earlier entry features. Early-year quotas and formation-year stock selection create sampling bias."),
                "Adjusted prices reflect the provider's current corporate-action revisions. Events may overlap.",
                "The interval is a member-cluster bootstrap. Cross-member market and ticker dependence remains.",
                "These results describe sampled historical events and do not establish intent or misconduct."])


class LabWorker:
    def __init__(self, store):
        self.store, self.stop, self.wake = store, Event(), Event()
        self.worker = Thread(target=self.run, name="research-lab", daemon=True)

    def start(self):
        init_lab(self.store.path)
        self.worker.start()

    def close(self):
        self.stop.set(); self.wake.set(); self.worker.join()

    def run(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                if self.process():
                    continue
            except Exception:
                logger.exception("Research laboratory queue error")
            self.wake.wait(2)

    def process(self):
        with connect(self.store.path) as db:
            db.execute("BEGIN IMMEDIATE")
            from .agent_control import is_paused
            if is_paused(db):
                return False
            row = db.execute("SELECT * FROM lab_runs WHERE status='queued' OR (status='running' AND lease_until<=?) ORDER BY created_at LIMIT 1", (time(),)).fetchone()
            if not row:
                return False
            db.execute("UPDATE lab_runs SET status='running',lease_until=? WHERE id=?", (time() + 600, row["id"]))
        def progress(stage):
            with connect(self.store.path) as db:
                db.execute("UPDATE lab_runs SET stage=?,lease_until=? WHERE id=?", (stage, time() + 600, row["id"]))
        try:
            if row["archive_sha256"] != self.store.archive_sha256:
                raise ValueError("The archive changed; start a new study against the current release.")
            report = run_study(StudyRequest.model_validate(decode_packet(row["request"])), self.store, progress)
            packet = encode_packet(report)
            if not has_room(self.store.path, len(packet)):
                raise ValueError("The shared data budget has been reached.")
            with connect(self.store.path) as db:
                db.execute("UPDATE lab_runs SET status='completed',stage='Study complete',report=?,lease_until=NULL WHERE id=?", (packet, row["id"]))
        except Exception as error:
            detail = str(error)[:350] if isinstance(error, ValueError) else f"The study could not finish ({type(error).__name__})."
            with connect(self.store.path) as db:
                db.execute("UPDATE lab_runs SET status='failed',stage='Needs attention',error=?,lease_until=NULL WHERE id=?", (detail, row["id"]))
        return True


@router.post("/runs", status_code=202)
def create_study(body: StudyRequest, request: Request):
    store = request.app.state.argus_jobs
    if body.data_source=="events":
        from .event_laboratory import select_events as select_point_in_time
        catalog=getattr(store,"event_catalog",None)
        if catalog is None:raise HTTPException(503,"Install the pinned event snapshot before running this study.")
        revision=catalog['provenance']['revision']
        if body.dataset_revision and body.dataset_revision!=revision:raise HTTPException(409,"The event snapshot changed. Reload the study settings.")
        body=body.model_copy(update={'dataset_revision':revision})
        try:select_point_in_time(catalog,body)
        except ValueError as error:raise HTTPException(422,str(error)) from error
    with connect(store.path) as db:
        packet = encode_packet(body.model_dump(mode="json"))
        prior = db.execute("SELECT request FROM lab_runs WHERE id=?", (str(body.id),)).fetchone()
        if prior and decode_packet(prior["request"]) != body.model_dump(mode="json"):
            raise HTTPException(409, "This study ID already has different settings.")
        if not has_room(store.path, len(packet)):
            raise HTTPException(507, "The shared data budget has been reached.")
        db.execute("INSERT OR IGNORE INTO lab_runs(id,status,stage,created_at,archive_sha256,request) VALUES(?,'queued','Waiting to run',?,?,?)",
                   (str(body.id), datetime.now(timezone.utc).isoformat(), store.archive_sha256, packet))
    request.app.state.lab.wake.set()
    return {"id": str(body.id)}


@router.get("/runs")
def studies(request: Request):
    with connect(request.app.state.argus_jobs.path) as db:
        return [dict(row) for row in db.execute("SELECT id,status,stage,created_at,error FROM lab_runs ORDER BY created_at DESC LIMIT 30")]


@router.get("/runs/{study_id}")
def detail(study_id: UUID, request: Request):
    with connect(request.app.state.argus_jobs.path) as db:
        row = db.execute("SELECT * FROM lab_runs WHERE id=?", (str(study_id),)).fetchone()
    if not row:
        raise HTTPException(404, "Study unavailable")
    return {key: value for key, value in dict(row).items() if key not in {"request", "report", "lease_until"}} | {
        "settings": decode_packet(row["request"]), "report": decode_packet(row["report"]) if row["report"] else None}


@router.get("/runs/{study_id}/export")
def export(study_id: UUID, request: Request):
    return JSONResponse(detail(study_id, request), headers={"Content-Disposition": f'attachment; filename="capitol-study-{study_id}.json"'})
