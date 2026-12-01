"""Build a filing-backed account of a reported repeat crypto trading sequence."""
from collections import defaultdict
from uuid import NAMESPACE_URL, uuid4, uuid5
import json

from fastapi import HTTPException

from .argus_storage import encode_packet, has_room
from .db import connect, list_transactions
from .thread import BoardContent, Connection, FilingReference, Pin, now
from .thread_research import archive_source


def build_narrative(store):
    with connect(store.archive_db) as db:
        rows = list_transactions(db)
    groups = defaultdict(list)
    for row in rows:
        if row["asset_type_code"] == "CT" and row["action"] in {"Purchase", "Sale"}:
            key = (row["member_name"], row["state_district"], " ".join(row["asset_name"].casefold().split()), row["trade_date"][:4])
            groups[key].append(row)
    eligible = [(key, sorted(items, key=lambda r: (r["trade_date"], r["filing_id"], r["row_number"])))
                for key, items in groups.items()
                if len({r["trade_date"] for r in items if r["action"] == "Purchase"}) >= 3
                and any(r["action"] == "Sale" for r in items) and len(items) <= 30]
    if not eligible:
        raise ValueError("The searchable archive has no repeat crypto purchase-and-sale sequence meeting this case rule.")
    key, items = sorted(eligible, key=lambda pair: (-len({r["trade_date"] for r in pair[1]}), pair[0]))[0]
    name, district, asset, year = key
    name = name.removeprefix("Hon. ")
    asset = items[0]["asset_name"]
    entries = {entry["filing_id"]: entry for entry in store.release["entries"]}
    purchases = [r for r in items if r["action"] == "Purchase"]
    sales = [r for r in items if r["action"] == "Sale"]
    title = f"{name} repeatedly bought {asset} in {year}, with a sale in the same sequence"
    summary = (f"{name} ({district}) disclosed {len(purchases)} purchase rows and {len(sales)} sale "
               f"{'row' if len(sales) == 1 else 'rows'} for {asset} between {items[0]['trade_date']} and {items[-1]['trade_date']}. "
               f"The activity appears in {len({r['filing_id'] for r in items})} original House reports.")
    identity = json.dumps([(r["filing_id"], r["row_number"], r["source_sha256"]) for r in items])
    case_id = str(uuid5(NAMESPACE_URL, "capitol-narrative-v2:" + identity))
    actor = Pin(id=uuid4(), kind="note", title=name, body=f"Reporting member · {district}", x=30, y=30)
    pins, links, sources, claims = [actor], [], [], []
    previous = None
    for i, row in enumerate(items, 1):
        entry = entries[row["filing_id"]]
        text = (f"On {row['trade_date']}, {name} reported a {row['action'].lower()} of {row['asset_name']} "
                f"in the range ${row['amount_min_usd']:,}–${row['amount_max_usd']:,}. "
                f"The House index lists this report as filed on {entry['filed']}.")
        source = {**archive_source(row), "id": i}
        pin = Pin(id=uuid4(), kind="filing", title=f"{row['trade_date']} · {row['action']}",
                  body=text, date=row["trade_date"], source=f"House filing #{row['filing_id']} · row {row['row_number']}",
                  url=row["source_url"], filing=FilingReference(filing_id=row["filing_id"], row=row["row_number"],
                  sha256=row["source_sha256"]), x=300 + (i % 2) * 250, y=30 + (i - 1) * 210)
        pins.append(pin)
        links.append(Connection(id=uuid4(), source=actor.id, target=pin.id, relationship="supports",
                                note="The filing identifies this reporting member and transaction."))
        if previous:
            links.append(Connection(id=uuid4(), source=previous.id, target=pin.id, relationship="relates",
                                    note="Chronological sequence of reported trades in the same named asset."))
        previous = pin
        sources.append({**source, "pin_id": str(pin.id), "excerpt": text})
        claims.append({"text": text, "sources": [i], "date": row["trade_date"]})
    sale = sales[0]
    before = [r for r in purchases if r["trade_date"] < sale["trade_date"]]
    after = [r for r in purchases if r["trade_date"] > sale["trade_date"]]
    sequence = (f"{name} disclosed a purchase on {before[-1]['trade_date']}, a sale on {sale['trade_date']}, "
                f"and another purchase on {after[0]['trade_date']}."
                if before and after else f"The sequence includes a sale dated {sale['trade_date']}.")
    amounts = {(r["amount_min_usd"], r["amount_max_usd"]) for r in items}
    if len(amounts) == 1:
        lower, upper = next(iter(amounts))
        summary += f" Each row reports a ${lower:,}–${upper:,} range."
    gap = (f"The reports give transaction ranges. Establishing the economic result would require quantities, "
           f"execution prices, and a complete position history for {asset}.")
    report = dict(summary=summary, coverage=f"{store.month} searchable House archive. Case uses every matching row for this member, asset label and trade year.",
                  method="Computed from original filing rows, sorted by trade date; repeated rows and amendments retain their source identity.",
                  completed_at=now(), passes=[], unavailable=[], companies=[], hypotheses=[], sources=sources,
                  narrative=dict(title=title, why=sequence + f" The disclosures trace repeated trading in {asset} over several months.",
                                 gap=gap, claims=claims))
    return case_id, BoardContent(title=title, pins=pins, connections=links), report


def save_narrative(store):
    try:
        case_id, board, report = build_narrative(store)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    packet = encode_packet(board.model_dump(mode="json", exclude={"title"}))
    evidence = encode_packet(report)
    with connect(store.path) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM thread_boards WHERE id=?", (case_id,)).fetchone():
            return {"board_id": case_id}
        if not has_room(store.path, len(packet) + len(evidence)):
            raise HTTPException(507, "The local data budget is full.")
        db.execute("INSERT INTO thread_boards VALUES (?, ?, 1, ?, ?)", (case_id, board.title, now(), packet))
        db.execute("""INSERT INTO thread_research
            (id,topic,framework,status,stage,request,created_at,archive_sha256,board_id,report)
            VALUES (?,?,?,'completed','Case ready',?,?,?,?,?)""",
            (case_id, board.title, "chronology", encode_packet({}), now(), store.archive_sha256, case_id, evidence))
    return {"board_id": case_id}
