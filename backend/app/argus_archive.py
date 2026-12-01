"""Calculate archive rankings without using a language model as a calculator."""

from collections import defaultdict
import re

from .db import pack_row

ASSET_CATEGORY = {
    "stock": "ST", "stocks": "ST", "crypto": "CT", "cryptocurrencies": "CT",
    "government securities": "GS", "asset": "", "assets": "",
}
TRADE_ACTION = {"buy": "Purchase", "bought": "Purchase", "sell": "Sale", "sold": "Sale", "exchange": "Exchange"}
RANK_QUESTIONS = (
    re.compile(r"(?:what|which) (?P<asset>stocks|assets|crypto|cryptocurrencies|government securities) (?:were |are )?(?:the )?(?:most (?:commonly |frequently )?traded|most popular)(?: (?:by|with) (?:house members|congress(?:ional)? (?:members|lawmakers)|lawmakers))?", re.I),
    re.compile(r"(?:what|which) (?:are|were) the most (?:commonly |frequently )?traded (?P<asset>stocks|assets|cryptocurrencies)(?: by (?:house members|congress|lawmakers))?", re.I),
    re.compile(r"(?:what|which) (?P<asset>stocks|assets|crypto|cryptocurrencies|government securities) did the most (?:house members|members|congress(?:ional)? (?:members|lawmakers)|lawmakers) (?P<action>buy|sell|trade|exchange)", re.I),
    re.compile(r"(?:what|which) (?P<asset>stocks|assets|crypto|cryptocurrencies) did (?:house members|members of congress|congress|lawmakers) (?P<action>buy|sell|trade|exchange) (?:the )?most", re.I),
    re.compile(r"(?:(?:rank|show|list|what are|what were|which are) )?(?:the )?top (?:(?P<limit>\d{1,2}) )?(?P<asset>stocks|assets|crypto|cryptocurrencies|government securities)(?: by (?:reported )?(?P<metric>trades|trade count|rows|members|reporting members))?", re.I),
)
BUSIEST_MEMBERS = re.compile(
    r"(?:which|what) (?:house members|members of congress|congressional members|lawmakers) (?:reported|made|had) the most(?: (?P<asset>stock|crypto))? (?:trades|transactions)|(rank|show|list) (?:the )?(?:busiest|most active) (?:house members|members of congress|lawmakers)", re.I,
)
YEAR_BREAKDOWN = re.compile(r"(?:(?:break down|show|summarize|compare) )?(?:congressional |house |reported )?(?P<activity>trades|trade activity|stock trades|crypto trades|transactions) by (?:trade )?year", re.I)
YEAR_COMPARISON = re.compile(r"compare (?:congressional |house |reported )?(?P<activity>trades|trade activity|stock trades|crypto trades|transactions) (?:in |for )?(?P<first>20\d\d) (?:and|vs\.?|versus|with) (?P<second>20\d\d)", re.I)
TICKER_COMPARISON = re.compile(r"compare (?P<left>[A-Z][A-Z.\-]{0,8}) (?:and|vs\.?|versus|with) (?P<right>[A-Z][A-Z.\-]{0,8}) (?:trades|trade activity|transactions)", re.I)
TICKER_MEMBER_RANK = re.compile(r"(?:which|what) (?:house members|members of congress|lawmakers|members) (?:reported )?(?P<action>traded|bought|sold) (?P<ticker>(?-i:[A-Z][A-Z.\-]{0,8})) the most", re.I)
YEAR_RANGE = re.compile(r"\s+(?:from (20\d\d) (?:to|through|until) (20\d\d)|between (20\d\d) and (20\d\d))$", re.I)
YEAR_SUFFIX = re.compile(r"\s+(?:in|during|for) (20\d\d)$", re.I)
ARCHIVE_SUFFIX = re.compile(r"\s+in (?:this|the|our|your) (?:archive|database|vault)$", re.I)
ACTIVITY_CATEGORY = {"stock trades": "ST", "crypto trades": "CT"}


def quick_grouping(question: str) -> dict | None:
    """Recognize entire, unambiguous archive questions for the offline path."""
    text = ARCHIVE_SUFFIX.sub("", " ".join(question.strip().rstrip("?.!").split()))
    periods = []
    if match := YEAR_RANGE.search(text):
        start, end = map(int, match.group(1, 2) if match[1] else match.group(3, 4))
        if start > end or end - start > 20:
            return None
        periods = list(range(start, end + 1))
        text = text[:match.start()]
    elif match := YEAR_SUFFIX.search(text):
        periods = [int(match[1])]
        text = text[:match.start()]
    text = ARCHIVE_SUFFIX.sub("", text)
    plan = {"intent": "grouped", "members": [], "assets": [], "filing_id": None,
            "action": "", "trade_period": None, "house_code": "", "trade_years": periods}

    for pattern in RANK_QUESTIONS:
        match = pattern.fullmatch(text)
        if match:
            terms = match.groupdict()
            by_member = "did the most" in text.lower() or (terms.get("metric") or "").lower() in {"members", "reporting members"}
            return {**plan, "group_by": "asset", "rank_by": "reporters" if by_member else "rows",
                    "house_code": ASSET_CATEGORY[terms["asset"].lower()],
                    "action": TRADE_ACTION.get((terms.get("action") or "").lower(), ""),
                    "group_limit": min(20, max(1, int(terms.get("limit") or 5)))}
    if match := BUSIEST_MEMBERS.fullmatch(text):
        return {**plan, "group_by": "member", "house_code": ASSET_CATEGORY.get((match["asset"] or "").lower(), "")}
    if match := YEAR_BREAKDOWN.fullmatch(text):
        return {**plan, "group_by": "year", "house_code": ACTIVITY_CATEGORY.get(match["activity"].lower(), "")}
    if match := YEAR_COMPARISON.fullmatch(text):
        return {**plan, "group_by": "year", "trade_years": sorted({int(match["first"]), int(match["second"])}),
                "house_code": ACTIVITY_CATEGORY.get(match["activity"].lower(), "")}
    if match := TICKER_COMPARISON.fullmatch(text):
        return {**plan, "group_by": "asset", "assets": [match["left"].upper(), match["right"].upper()]}
    if match := TICKER_MEMBER_RANK.fullmatch(text):
        return {**plan, "group_by": "member", "assets": [match["ticker"]],
                "action": TRADE_ACTION.get(match["action"].lower(), "")}
    return None


def group_rows(rows: list[dict], group_by: str, rank_by: str, limit: int, years: list[int], archive: str) -> dict:
    groups = defaultdict(list)
    if group_by == "year":
        for year in years:
            groups[(str(year), "")]
    for row in rows:
        if group_by == "asset":
            asset_name = " ".join(row["asset_name"].casefold().split())
            key = (row["ticker"].upper() if row["ticker"] else asset_name, row["asset_type_code"])
        elif group_by == "member":
            key = (reporter_key(row), "")
        else:
            key = (row["trade_date"][:4], "")
        groups[key].append(row)

    summaries = []
    for key, items in groups.items():
        first = items[0] if items else None
        if group_by == "asset":
            label, tag = first["asset_name"], first["ticker"]
        elif group_by == "member":
            label, tag = first["member_name"].removeprefix("Hon. "), None
        else:
            label, tag = key[0], None
        summaries.append({
            "id": "|".join(key), "label": label, "ticker": tag, "asset_type_code": key[1] or None,
            "rows": len(items), "reporters": len({reporter_key(row) for row in items}),
            "purchases": sum(row["action"] == "Purchase" for row in items),
            "sales": sum(row["action"] == "Sale" for row in items),
            "exchanges": sum(row["action"] == "Exchange" for row in items),
            "source": first,
        })

    if group_by == "year":
        summaries.sort(key=lambda group: group["label"])
    else:
        summaries.sort(key=lambda group: (-group[rank_by], (group["ticker"] or group["label"]).casefold(), group["id"]))
    shown = summaries if group_by == "year" else summaries[:limit]
    citations = []
    for group in shown:
        source = group.pop("source")
        group["source"] = {"filing_id": source["filing_id"], "row_number": source["row_number"]} if source else None
        if source:
            citations.append(pack_row(source))
    if group_by == "year" and len(shown) <= 2:
        summary = " · ".join(f"{group['label']} — {group['rows']:,} rows" for group in shown)
    elif group_by == "year":
        leader = max(shown, key=lambda group: group["rows"])
        summary = f"{leader['label']} had the highest count across {len(shown)} trade years, with {leader['rows']:,} reported rows."
    else:
        leader = shown[0]
        ties = sum(group[rank_by] == leader[rank_by] for group in summaries)
        label = leader["ticker"] or leader["label"]
        if ties > 1:
            label += f" and {ties - 1} {'other' if ties == 2 else 'others'}"
        count = leader[rank_by]
        unit = ("reporting member" if rank_by == "reporters" else "reported row") + ("" if count == 1 else "s")
        summary = f"{label} {'share the lead' if ties > 1 else 'leads'} with {count:,} {unit}."
    return {"summary": summary, "records": citations, "analysis": {
        "group_by": group_by, "rank_by": rank_by, "archive": archive, "group_count": len(summaries), "groups": shown,
    }}


def reporter_key(row: dict) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", row["member_name"].casefold().removeprefix("hon. ")))
