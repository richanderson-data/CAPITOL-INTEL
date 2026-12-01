"""Prepare dated evidence and replay disclosure signals at historical cutoffs."""

from collections import Counter
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from itertools import combinations
from math import ceil
import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from .argus_storage import decode_packet
from .argus_web import keywords
from .db import RAW_DIR, connect
from .influence import influence_snapshot
from .thread_research import evidence_list, valid_date

INDEX_URL = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}FD.zip"
TOPIC_STOP = set(("according said says report reports reported reporting new percent billion million news official record records "
                  "public filing filings shows show year years congress congressional house senate committee representatives").split())


def load_index(year):
    data = (RAW_DIR / f"{year}FD.zip").read_bytes()
    with ZipFile(BytesIO(data)) as archive:
        index = ElementTree.fromstring(archive.read(f"{year}FD.xml"))
    counts, seen = Counter(), set()
    excluded = 0
    for row in index:
        if row.findtext("FilingType") != "P":
            continue
        doc = row.findtext("DocID", "").strip()
        district = row.findtext("StateDst", "").strip().upper()
        name = " ".join(" ".join(row.findtext(key, "").split()).casefold() for key in ("First", "Last", "Suffix")).strip()
        if not doc.isdecimal() or doc in seen or not re.fullmatch(r"[A-Z]{2}\d{2}", district) or not name:
            excluded += 1
            continue
        try:
            filed_year = datetime.strptime(row.findtext("FilingDate", ""), "%m/%d/%Y").year
        except ValueError:
            excluded += 1
            continue
        if filed_year == year:
            counts[f"{name} · {district}"] += 1
            seen.add(doc)
        else:
            excluded += 1
    if not counts:
        raise ValueError("No valid entries for this year.")
    return {"counts": dict(counts), "sha256": sha256(data).hexdigest(), "filings": len(seen), "excluded": excluded}


def collected_sources(path, start, end):
    dated = {}

    def retain(source):
        published = valid_date(source.get("published"))
        if published and start <= published.year <= end:
            key = (source.get("publisher"), source.get("title")) if source.get("kind") == "News headline" else source.get("url")
            if key not in dated or len(source.get("excerpt", "")) > len(dated[key].get("excerpt", "")):
                dated[key] = {key: source[key] for key in ("title", "url", "kind", "excerpt", "publisher", "published") if key in source}

    with connect(path) as db:
        for row in db.execute("SELECT source FROM argus_watch_leads"):
            retain(decode_packet(row["source"]))
        for row in db.execute("SELECT sources FROM argus_watch_history WHERE sources IS NOT NULL"):
            for source in decode_packet(row["sources"]):
                retain(source)
        for row in db.execute("SELECT answer FROM argus_research_log"):
            for source in decode_packet(row["answer"]).get("web", {}).get("sources", []):
                retain(source)
        for row in db.execute("SELECT report FROM thread_research WHERE report IS NOT NULL"):
            sources = decode_packet(row["report"]).get("sources", [])
            for source in sources:
                if source["kind"] not in {"Official filing index", "House transaction"}:
                    retain(source)
    return evidence_list(sorted(dated.values(), key=lambda source: (source["published"], source["url"])))


def collect(path, start, end, progress):
    archive, missing = {}, []
    for number, year in enumerate(range(start, end + 1), 1):
        progress(year, number - 1)
        try:
            archive[str(year)] = load_index(year)
        except (OSError, ValueError, KeyError, BadZipFile, ElementTree.ParseError):
            missing.append(year)
    political = {}
    if start <= 2024 and end >= 2023:
        try:
            groups = influence_snapshot()["groups"]
        except FileNotFoundError:
            groups = []
        for group in groups:
            if group["kind"] != "pac":
                continue
            for row in group["records"]:
                year = int(row["date"][:4])
                if start <= year <= end:
                    entry = political.setdefault(str(year), {}).setdefault(group["id"], {"name": group["name"], "records": []})
                    entry["records"].append(row)
    return {"start": start, "end": end, "archive": archive, "missing": missing,
            "documents": collected_sources(path, start, end), "political": political}


def next_years(available, lookback=1):
    return [year for year in sorted(available) if all(year - i in available for i in range(1, lookback + 1))]


def tag_documents(documents):
    tagged = {}
    for source in documents:
        words = keywords(source["title"]) - TOPIC_STOP
        tagged.setdefault(int(source["published"][:4]), []).append((source, words))
    return tagged


def proposals(corpus):
    archive = {int(year): entry for year, entry in corpus["archive"].items()}
    tagged = tag_documents(corpus["documents"])
    yearly = Counter(int(s["published"][:4]) for s in corpus["documents"])
    annual_folds = next_years(archive)
    surge_folds = [year for year in next_years(archive, 2) if any(
        value >= 3 and value >= 2 * archive[year - 2]["counts"][key]
        for key, value in archive[year - 1]["counts"].items() if key in archive[year - 2]["counts"]
    )]
    cases = []
    if annual_folds:
        cases.append(("persistence", "Does high filing activity persist into the next year?", annual_folds, None))
    if surge_folds:
        cases.append(("surge", "Do sharp jumps in filing activity persist?", surge_folds, None))
    if yearly:
        repeats = [year for year in next_years(yearly) if min(yearly[year - 1], yearly[year]) >= 5
                   and any(count >= 2 for count in Counter(
                       term for _, words in tagged[year - 1] for term in words).values())]
        cases.append(("topics", "Which recurring topics reappear in the next year of collected reporting?", repeats,
                      None if repeats else "Needs two consecutive years with at least five dated documents in each and a repeated topic in the earlier year."))
    political = {int(year): groups for year, groups in corpus.get("political", {}).items()}
    matched = [year for year in next_years(political) if shared_campaign_pairs(political[year - 1])]
    if matched:
        cases.append(("shared-pacs", "Which PACs repeatedly appear across the same House campaigns?", matched, None))
    return cases


def member_sets(groups):
    return {group_id: {row["member"] for row in group["records"]} for group_id, group in groups.items()}


def shared_campaign_pairs(groups):
    established = {key: people for key, people in member_sets(groups).items() if len(people) >= 4}
    return {pair: (established[pair[0]] & established[pair[1]], len(established[pair[0]] | established[pair[1]]))
            for pair in combinations(established, 2) if len(established[pair[0]] & established[pair[1]]) >= 3}


def fold_result(signal, target_year, corpus):
    if signal == "shared-pacs":
        political = corpus["political"]
        earlier = political[str(target_year - 1)]
        pairs = shared_campaign_pairs(earlier)
        following = member_sets(political[str(target_year)])
        threshold = 3
        prior = set(pairs)
        selected = {pair for pair, (shared, union) in pairs.items() if len(shared) * 2 >= union}
        repeat = {pair: shared & following.get(pair[0], set()) & following.get(pair[1], set())
                  for pair, (shared, _) in pairs.items()}
        hits = {pair for pair, matched in repeat.items() if len(matched) >= threshold}
        strongest = sorted(selected & hits, key=lambda pair: (-len(repeat[pair]), pair))[:4]
        examples = [{"group_ids": pair, "members": sorted(repeat[pair]),
                     "label": " ↔ ".join(earlier[item]["name"] for item in pair)} for pair in strongest]
    elif signal == "topics":
        tagged = tag_documents(corpus["documents"])
        earlier = Counter(word for _, words in tagged[target_year - 1] for word in words)
        observed = set().union(*(words for _, words in tagged[target_year]))
        threshold = 2
        prior = set(earlier)
        selected = {word for word, count in earlier.items() if count >= threshold}
        hits = observed
        examples = sorted(selected & observed, key=lambda term: (-earlier[term], term))[:8]
    else:
        archive = corpus["archive"]
        prior_counts = archive[str(target_year - 1)]["counts"]
        follow_counts = archive[str(target_year)]["counts"]
        cutoff_counts = sorted(prior_counts.values())
        threshold = max(2, cutoff_counts[ceil(len(cutoff_counts) * .75) - 1])
        prior = set(prior_counts)
        if signal == "surge":
            preceding = archive[str(target_year - 2)]["counts"]
            prior &= set(preceding)
            selected = {key for key in prior if prior_counts[key] >= max(3, 2 * preceding[key])}
        else:
            selected = {key for key in prior if prior_counts[key] >= threshold}
        hits = {key for key in prior if follow_counts.get(key, 0) >= threshold}
        examples = sorted(selected & hits, key=lambda key: (-prior_counts[key], key))[:4]
    comparison = prior - selected
    return {"prior_year": target_year - 1, "test_year": target_year, "threshold": threshold,
            "signal_n": len(selected), "signal_hits": len(selected & hits),
            "comparison_n": len(comparison), "comparison_hits": len(comparison & hits), "examples": examples}


def evidence_for(signal, corpus, folds):
    if signal == "shared-pacs":
        sources = []
        for fold in folds:
            for example in fold["examples"][:1]:
                for year in (fold["prior_year"], fold["test_year"]):
                    for group_id in example["group_ids"]:
                        group = corpus["political"][str(year)][group_id]
                        for row in (row for row in group["records"] if row["member"] in example["members"][:2]):
                            sources.append({
                                "title": f"{group['name']} · {row['member']}", "url": row["url"],
                                "kind": "Filed public record", "published": row["date"], "publisher": "Federal Election Commission",
                                "excerpt": f"{row['relation']} for the covered campaign in {row['member']}. "
                                           f"Example reported amount ${row['amount']:,.2f}.",
                                "observation_key": f"{group_id}:{row['member']}:{year}",
                            })
        return evidence_list(sources)[:14]
    if signal == "topics":
        examples = {word for fold in folds for word in fold["examples"]}
        potential = [s for s in corpus["documents"] if (keywords(s["title"]) & examples)]
        priority = []
        for fold in sorted(folds, key=lambda item: item["test_year"], reverse=True):
            for word in fold["examples"][:2]:
                for year in (fold["prior_year"], fold["test_year"]):
                    match = next((source for source in potential if source["published"][:4] == str(year)
                                  and word in keywords(source["title"])), None)
                    if match:
                        priority.append(match)
        return evidence_list([*priority, *(potential or corpus["documents"])])[:14]
    records = [{
        "title": f"{year} House periodic transaction report index", "url": INDEX_URL.format(year=year),
        "kind": "Official filing index", "publisher": "Clerk of the U.S. House",
        "excerpt": f"{entry['filings']:,} unique periodic transaction reports filed that calendar year. "
                   f"{len(entry['counts']):,} observed name–district pairs. "
                   f"{entry.get('excluded', 0)} entries excluded for year, date, identity or duplicate checks. "
                   f"Index SHA-256: {entry['sha256']}.",
        "published": None, "index_year": int(year),
    } for year, entry in corpus["archive"].items()]
    return evidence_list(records)
