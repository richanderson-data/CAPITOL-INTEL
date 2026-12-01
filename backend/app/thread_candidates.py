"""Rank reviewable THREAD cases from exact links in filed public records."""

from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

from .db import connect, list_transactions
from .influence import influence_snapshot
from .thread_identity import SECURITY_SUFFIX, issuer_name, reconcile_rows, reported_name, reference
from .thread_research import archive_source


MAX_CASES = 12
MAX_EXAMPLES = 12
MAX_CONTEXT_DAYS = 90


def date_key(row):
    return row["trade_date"], row["filing_id"], row["row_number"], row.get("source_sha256") or ""


def counting_rows(rows):
    source_rows = {}
    for row in sorted(rows, key=date_key):
        if row["identity"]["usable_for_count"]:
            source_key = row["filing_id"], row["row_number"], row["source_sha256"]
            source_rows.setdefault(source_key, row)
    return list(source_rows.values())


def needs_review(row):
    return bool(row["identity"]["issues"])


def select_examples(rows):
    ordered = sorted(rows, key=date_key)
    if len(ordered) <= MAX_EXAMPLES:
        return ordered
    first_by_member = {row["identity"]["member_key"]: row for row in reversed(ordered)}
    first_by_filing = {row["filing_id"]: row for row in reversed(ordered)}
    sale = next((row for row in ordered if row["action"] == "Sale"), None)
    review = [row for row in ordered if needs_review(row)][:2]
    distinct = {date_key(row): row for row in (
        ordered[0], ordered[-1], *([sale] if sale else []), *review, *first_by_member.values(), *first_by_filing.values(), *ordered
    )}
    return sorted(list(distinct.values())[:MAX_EXAMPLES], key=date_key)


def attributed_source(row):
    source = archive_source(row)
    identity = row["identity"]
    member = {"id": identity["member_key"], "name": identity["member_name"], "kind": "person"}
    asset = {"id": identity["security_key"], "name": identity["security_label"], "kind": "security"}
    source.update(identity=identity, entities=[], relationships=[])
    if member["id"] and asset["id"] and identity["usable_for_count"]:
        source["entities"] = [member, asset]
        source["relationships"] = [{"from_id": member["id"], "to_id": asset["id"], "type": "reported-transaction",
                                     "note": f"House row reports a {row['action'].lower()} dated {row['trade_date']}."}]
        if identity["security_status"] == "ticker-and-issuer" and row["asset_type_code"] == "ST":
            issuer = {"id": f"issuer:{identity['issuer_key']}", "name": SECURITY_SUFFIX.sub("", identity["security_label"]).strip(),
                      "kind": "organization"}
            source["entities"].append(issuer)
            source["relationships"].append({"from_id": asset["id"], "to_id": issuer["id"], "type": "reported-issuer",
                                            "note": "The asset name on this House filing identifies the issuer."})
    if not identity["usable_for_count"]:
        source["excerpt"] += " This row remains in the source record for review and is excluded from case counts."
    return source


def score_case(counted, review_count, latest, cutoff, context, proximity):
    documents = len({row["filing_id"] for row in counted})
    members = len({row["identity"]["member_key"] for row in counted})
    dates = len({row["trade_date"] for row in counted})
    years = len({row["trade_date"][:4] for row in counted})
    context_agencies = len({source["publisher"] for source in context})
    source_depth = min(documents, 8) * 4
    breadth = min(members, 8) * 3
    chronology = min(dates, 8) * 2 + min(years - 1, 2) * 3
    context_points = min(context_agencies, 1) * 12 + ((MAX_CONTEXT_DAYS - proximity) // 5 if proximity is not None else 0)
    age_days = max(0, (cutoff - date.fromisoformat(latest)).days)
    freshness = max(0, 12 - age_days // 90)
    review_penalty = -min(review_count * 2, 12)
    return [
        {"label": "Filing depth", "points": source_depth, "maximum": 32, "detail": f"{documents} distinct House filings"},
        {"label": "Reporting breadth", "points": breadth, "maximum": 24, "detail": f"{members} supported member identities"},
        {"label": "Dated observations", "points": chronology, "maximum": 22, "detail": f"{dates} trade dates across {years} calendar years"},
        {"label": "Independent record context", "points": context_points, "maximum": 30,
         "detail": f"{context_agencies} additional filing agencies · {proximity} days at closest" if context else "House disclosure evidence"},
        {"label": "Recency within the scan", "points": freshness, "maximum": 12,
         "detail": f"Latest evidence {latest} · measured at {cutoff.isoformat()}"},
        {"label": "Rows flagged for review", "points": review_penalty, "maximum": 0,
         "detail": f"{review_count} source rows carry a duplicate or amendment issue"},
    ]


def case(kind, topic, reason, rows, counted, entities, cutoff, *, group=None, context=(), proximity=None):
    examples = select_examples(rows)
    local_context = [*map(attributed_source, examples), *context]
    representative = max(counted, key=date_key)
    latest = max([row["trade_date"] for row in counted] + [item["published"] for item in context if item["published"]])
    review = [row for row in rows if needs_review(row)]
    score_parts = score_case(counted, len(review), latest, cutoff, context, proximity)
    identity = {
        "kind": kind, "topic": topic, "reason": reason, "entities": entities,
        "rows": sorted((row["filing_id"], row["row_number"], row["source_sha256"]) for row in rows),
        "records": sorted((item["url"], item["published"] or "") for item in context),
    }
    result = {
        "kind": kind, "topic": topic if len(topic) <= 175 else topic[:172].rstrip() + "…",
        "reason": reason, "filing": representative["filing_id"], "row": representative["row_number"],
        "year": int(representative["trade_date"][:4]), "score": sum(part["points"] for part in score_parts), "entities": entities,
        "score_parts": score_parts, "latest_evidence_date": latest, "review_count": len(review),
        "review_sources": [reference(row) for row in review[:MAX_EXAMPLES]],
        "fingerprint": sha256(json.dumps(identity, separators=(",", ":"), sort_keys=True).encode()).hexdigest(),
        "local_context": sorted(local_context, key=lambda entry: entry["published"] or "9999"),
    }
    if group:
        result["group"] = group
    return result


def trade_case_groups(rows, cutoff):
    repeated, shared, longitudinal = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in rows:
        identity = row["identity"]
        key, member = identity["security_key"], identity["member_key"]
        if not key or not member:
            continue
        year, month = int(row["trade_date"][:4]), int(row["trade_date"][5:7])
        repeated[member, key, year].append(row)
        longitudinal[member, key].append(row)
        if identity["security_status"] == "ticker-and-issuer":
            shared[key, year, (month - 1) // 3].append(row)

    options = {}
    for (person, key, year), group in repeated.items():
        counted = counting_rows(group)
        filings = {row["filing_id"] for row in counted}
        dates = {row["trade_date"] for row in counted}
        if len(filings) < 2 or len(dates) < 3:
            continue
        actions = Counter(row["action"] for row in counted)
        sample = max(counted, key=date_key)
        name, asset = reported_name(sample), sample["identity"]["security_label"]
        split = " and both purchases and sales" if {"Purchase", "Sale"} <= actions.keys() else ""
        proposal = case(
            "repeated-trades", f"{name} repeatedly reported {asset} trades in {year}",
            f"{len(counted)} reported transaction rows across {len(filings)} House filings, with {len(dates)} trade dates{split}. "
            f"The dates span {min(dates)} to {max(dates)}.", group, counted, [name, asset], cutoff,
        )
        retain_stronger(options, (person, key), proposal)

    for (key, year, quarter), group in shared.items():
        counted = counting_rows(group)
        members = {row["identity"]["member_key"]: reported_name(row) for row in counted}
        filings = {row["filing_id"] for row in counted}
        if len(members) < 3 or len(filings) < 3:
            continue
        dates = [row["trade_date"] for row in counted]
        asset = max(counted, key=date_key)["identity"]["security_label"]
        proposal = case(
            "shared-asset", f"{len(members)} House members reported {asset} trades in Q{quarter + 1} {year}",
            f"{len(filings)} House filings record {len(counted)} transaction rows for the same reported asset from "
            f"{min(dates)} to {max(dates)}.", group, counted, [asset, *sorted(members.values())], cutoff,
        )
        retain_stronger(options, (key,), proposal)

    for (person, key), group in longitudinal.items():
        counted = counting_rows(group)
        by_year = defaultdict(set)
        for row in counted:
            by_year[row["trade_date"][:4]].add(row["filing_id"])
        years = sorted(year for year, filings in by_year.items() if len(filings) >= 2)
        if len(years) < 2:
            continue
        comparable = [row for row in counted if row["trade_date"][:4] in years]
        visible_rows = [row for row in group if row["trade_date"][:4] in years]
        sample = max(comparable, key=date_key)
        name, asset = reported_name(sample), sample["identity"]["security_label"]
        filed = len({row["filing_id"] for row in comparable})
        proposal = case(
            "continuing-trades", f"{name} reported {asset} trades across {len(years)} years",
            f"{filed} House filings contain {len(comparable)} transaction rows in {', '.join(years)}, with at least two filings in each year. "
            "The named member and security are reconciled across the included records.",
            visible_rows, comparable, [name, asset], cutoff,
        )
        retain_stronger(options, (person, key, "continuing-trades"), proposal)
    return list(options.values())


def retain_stronger(options, identity, proposal):
    current = options.get(identity)
    if current is None or rank(proposal) < rank(current):
        options[identity] = proposal


def rank(item):
    return -item["score"], -item["year"], item["topic"].casefold(), item["fingerprint"]


def issuer_case_groups(rows, snapshot, start, end, cutoff):
    trade_index = defaultdict(list)
    for row in rows:
        identity = row["identity"]
        registry_key = identity.get("member_registry_key")
        if row["asset_type_code"] == "ST" and registry_key and identity["security_key"]:
            trade_index[identity["issuer_key"], registry_key].append(row)

    options = {}
    for group in snapshot["groups"]:
        campaign = group["kind"] == "pac"
        lobbying = group["kind"] == "lda"
        if not (campaign or lobbying):
            continue
        if campaign and not re.fullmatch(r"C\d{8}", group["id"]):
            continue
        company = group.get("organization", "").strip() if campaign else group["name"].strip()
        issuer = issuer_name(company)
        if not issuer:
            continue
        relation = "Direct campaign contribution" if campaign else "Named honoree in LD-203"
        publisher = "Federal Election Commission" if campaign else "Senate Office of Public Records"
        for record in group["records"]:
            possible = trade_index.get((issuer, record["member"]))
            if not possible or record["relation"] != relation:
                continue
            url = urlsplit(record["url"])
            if url.scheme != "https" or url.netloc != ("docquery.fec.gov" if campaign else "lda.gov"):
                continue
            if campaign and (url.path != "/cgi-bin/fecimg/" or not re.fullmatch(r"\d{8,22}", url.query)):
                continue
            if lobbying and not re.fullmatch(r"/filings/public/contribution/[\da-f-]{36}/print/?", url.path):
                continue
            try:
                published = date.fromisoformat(record["date"])
            except ValueError:
                continue
            if not start <= published.year <= end:
                continue
            nearby = [row for row in possible if abs((date.fromisoformat(row["trade_date"]) - published).days) <= MAX_CONTEXT_DAYS]
            counted = counting_rows(nearby)
            if not counted:
                continue
            day_gap = min(abs((date.fromisoformat(row["trade_date"]) - published).days) for row in counted)
            member_key = counted[0]["identity"]["member_key"]
            name = reported_name(counted[0])
            person = snapshot["members"][record["member"]]
            asset = SECURITY_SUFFIX.sub("", counted[0]["identity"]["security_label"]).strip()
            group_id = f"fec-committee:{group['id']}" if campaign else f"issuer:{issuer}"
            recipient = {"id": member_key, "name": name, "kind": "person"}
            organization = {"id": group_id, "name": group["name"], "kind": "organization"}
            context_note = (f"The FEC item shows a ${record['amount']:,.2f} direct campaign contribution dated {record['date']}."
                            if campaign else f"The LD-203 lists this named honoree for the item dated {record['date']}.")
            source = {
                "title": f"{group['name']} · {name}", "publisher": publisher, "url": record["url"],
                "kind": "Filed public record", "published": record["date"],
                "observation_key": f"{group['id']}:{person['candidate_id']}:{record['date']}:{relation}",
                "excerpt": (f"{group['name']} reported a direct contribution of ${record['amount']:,.2f} to {name}’s campaign. "
                            f"The named House candidate’s FEC ID is {person['candidate_id']}." if campaign else
                            f"{group['name']} named {name} as an honoree in an LD-203 contribution report. "
                            f"The example reported amount is ${record['amount']:,.2f}."),
                "entities": [organization, recipient],
                "relationships": [{"from_id": group_id, "to_id": member_key, "type": "contribution" if campaign else "named-honoree",
                                   "note": context_note}],
            }
            context = [source]
            if campaign:
                context.append({
                    "title": f"FEC committee registration for {group['name']}", "publisher": publisher,
                    "url": f"https://www.fec.gov/data/committee/{group['id']}/?cycle=2024",
                    "kind": "Filed public record", "published": None,
                    "excerpt": f"The 2024 FEC committee extract lists {company} as the connected organization for {group['name']}.",
                    "entities": [organization, {"id": f"issuer:{issuer}", "name": asset, "kind": "organization"}],
                    "relationships": [{"from_id": group_id, "to_id": f"issuer:{issuer}", "type": "connected-organization",
                                       "note": "The 2024 FEC committee registration names this connected organization."}],
                })
            type_label = "campaign contribution" if campaign else "LD-203 record"
            organization_role = "The FEC identifies the traded issuer as the PAC’s connected organization." if campaign else (
                "The same organization is named as the traded issuer and the LD-203 reporting organization."
            )
            proposal = case(
                "issuer-records", f"{name} reported {asset} trades near a {type_label}",
                f"The closest documented trade and {type_label} dates are {day_gap} days apart. {organization_role}", nearby, counted,
                list(dict.fromkeys((name, asset, group["name"]))), cutoff, group=group["id"], context=context, proximity=day_gap,
            )
            retain_stronger(options, (person["candidate_id"], issuer, group["id"]), proposal)
    return list(options.values())


def candidates(store, start, end):
    """Return a diverse shortlist ranked by documented coverage and proximity.

    The score prioritizes what can be reviewed. No score estimates motive,
    coordination, conduct, or whether a transaction was unusual.
    """
    with connect(store.archive_db) as db:
        archive = list_transactions(db)
    try:
        snapshot = influence_snapshot()
    except FileNotFoundError:
        snapshot = None
    rows = [row for row in reconcile_rows(archive, snapshot) if f"{start}-01-01" <= row["trade_date"] <= f"{end}-12-31"
            and row["source_sha256"]]
    cutoff = date(end, 12, 31)
    options = trade_case_groups(rows, cutoff)
    if snapshot:
        options.extend(issuer_case_groups(rows, snapshot, start, end, cutoff))
    ranked = sorted(options, key=rank)
    selected, deferred = [], []
    kind_counts, reporter_counts = Counter(), Counter()
    per_kind = MAX_CASES // max(len({item["kind"] for item in ranked}), 1)
    for item in ranked:
        kind = item["kind"]
        reporter = None if kind == "shared-asset" else item["entities"][0].casefold()
        if kind_counts[kind] >= per_kind or (reporter and reporter_counts[reporter] >= 2):
            deferred.append(item)
            continue
        selected.append(item)
        kind_counts[kind] += 1
        if reporter:
            reporter_counts[reporter] += 1
    for item in deferred:
        if len(selected) == MAX_CASES:
            break
        if kind_counts[item["kind"]] < per_kind:
            selected.append(item)
            kind_counts[item["kind"]] += 1
    chosen = {item["fingerprint"] for item in selected}
    remaining = [item for item in deferred if item["fingerprint"] not in chosen]
    return sorted([*selected, *remaining[:MAX_CASES - len(selected)]], key=rank)
