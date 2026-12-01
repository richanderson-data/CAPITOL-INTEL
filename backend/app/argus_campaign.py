"""Rank archived stocks for a cohort backed by FEC contribution filings."""

from collections import defaultdict
import re

from .db import pack_row
from .fec_archive import campaign_snapshot

SPONSOR = re.compile(r"\b(?:aipac|a[ .]i[ .]p[ .]a[ .]c|american israel public affairs committee|c00797670)\b", re.I)
TRADE = re.compile(r"\b(?:stock|stocks|share|shares|equity|equities|buy|bought|purchase|purchases|sell|sold|trade|traded|trades|trading)\b", re.I)
COHORT = re.compile(r"\b(?:politicians|lawmakers|members|congress(?:people|members|men|women)?|representatives|candidates|recipients|campaigns)\b", re.I)
FUNDING = re.compile(r"\b(?:funded|bankrolled|(?:campaign|pac) (?:contributions?|funding|donations?)|donated to|funding from)\b", re.I)
OTHER_SCOPE = re.compile(
    r"\b(?:super[ -]pac|independent expenditure|united democracy project|earmarked|bundled|conduit|endorsed|"
    r"why|caus\w*|influenc\w*|insider|profit|returns|worth|price|compared|versus|vs\.?|without|excluding|"
    r"unfunded|not funded|net contributions?|ranking by (?:amount|dollars))\b", re.I,
)
BUY = re.compile(r"\b(?:buy|buying|bought|purchase|purchased|purchases)\b", re.I)
SELL = re.compile(r"\b(?:sell|selling|sold|sale|sales)\b", re.I)


def campaign_question(text: str) -> str | None:
    if SPONSOR.search(text):
        return "aipac"
    if TRADE.search(text) and FUNDING.search(text):
        return "unknown"
    return None


def campaign_answer(text: str, campaign: str, rows: list[dict], month: str) -> dict:
    base = {"records": [], "matched_count": 0, "filters": [], "model": None}
    if campaign == "unknown":
        return {**base, "status": "outside_scope", "summary": (
            "ARGUS has a verified campaign contribution dataset for AIPAC PAC. A comparison for another donor needs its FEC records."
        )}
    requested_period = re.sub(r"\b(?:july 2025|2023\s*[–—-]\s*(?:20)?24|2024 (?:fec )?cycle)\b", "", text, flags=re.I)
    if (OTHER_SCOPE.search(text) or not TRADE.search(text) or not COHORT.search(text)
            or re.search(r"\b20\d\d\b", requested_period)):
        return {**base, "status": "outside_scope", "summary": (
            "ARGUS can rank stock trades in the July 2025 House filing archive for members with a direct AIPAC PAC "
            "contribution to their campaign committee in the 2023–24 FEC data. Try asking which stocks those members reported trading."
        )}

    buy, sell = bool(BUY.search(text)), bool(SELL.search(text))
    action = "Purchase" if buy and not sell else "Sale" if sell and not buy else ""
    snapshot = campaign_snapshot()
    members = {(member["district"], member["archive_name"]): member for member in snapshot["members"]}
    archive_members = {(row["state_district"], row["member_name"]) for row in rows}
    covered = members.keys() & archive_members
    recipients = {key: members[key] for key in covered if members[key]["contributions"]}
    groups = defaultdict(list)
    for row in rows:
        member_key = (row["state_district"], row["member_name"])
        if member_key in recipients and row["asset_type_code"] == "ST" and (not action or row["action"] == action):
            ticker = (row["ticker"] or "").strip().upper()
            symbol = ("ticker", ticker) if ticker else ("name", row["asset_name"].strip().casefold())
            groups[symbol].append(row)

    stocks = []
    reporters = set()
    for records in groups.values():
        identities = {(row["state_district"], row["member_name"]) for row in records}
        reporters.update(identities)
        purchases = sum(row["action"] == "Purchase" for row in records)
        stocks.append({
            "asset": records[0]["asset_name"], "ticker": records[0]["ticker"], "member_count": len(identities),
            "purchases": purchases, "sales": sum(row["action"] == "Sale" for row in records),
            "records": [pack_row(row) for row in records],
        })
    stocks.sort(key=lambda stock: (-stock["member_count"], (stock["ticker"] or stock["asset"]).casefold()))
    sources = []
    for key, recipient in sorted(recipients.items(), key=lambda entry: entry[1]["name"]):
        sources.append({
            "member": recipient["name"], "district": recipient["district"], "reported_stock_activity": key in reporters,
            "recipient_url": f"https://www.fec.gov/data/committee/{recipient['committee_id']}/?cycle={snapshot['cycle']}",
            "contributions": [
                {"date": item["date"], "amount_cents": item["amount_cents"], "id": item["transaction_id"],
                 "url": f"https://docquery.fec.gov/cgi-bin/fecimg/?{item['image_id']}"}
                for item in recipient["contributions"]
            ],
        })
    if not stocks:
        summary = "The imported House archive has no matching stock rows for the campaigns in this FEC cohort."
    elif stocks[0]["member_count"] == 1:
        summary = f"No stock was reported by more than one member in this cohort. The archive shows {len(stocks)} distinct stocks."
    else:
        highest = stocks[0]["member_count"]
        leaders = [item["ticker"] or item["asset"] for item in stocks if item["member_count"] == highest]
        summary = f"{', '.join(leaders)} {'leads' if len(leaders) == 1 else 'tie for the lead'} with {highest} distinct reporting members."
    return {
        **base, "status": "answered" if stocks else "no_match", "summary": summary,
        "filters": ["Publicly traded stock", *([action] if action else [])],
        "campaign": {
            "committee_url": f"https://www.fec.gov/data/committee/{snapshot['committee_id']}/?cycle={snapshot['cycle']}",
            "bulk_source": snapshot["bulk_source"], "archive_month": month, "cycle": snapshot["cycle"],
            "archive_member_count": len(archive_members), "covered_member_count": len(covered),
            "matching_member_count": len(recipients), "stock_member_count": len(reporters),
            "stock_row_count": sum(len(stock["records"]) for stock in stocks), "stocks": stocks, "sources": sources,
        },
    }
