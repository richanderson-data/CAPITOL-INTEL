"""Build a source-linked view of organization records for the covered House members."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .db import ROOT
from .member_profiles import IDS, fec_rows

SNAPSHOT = ROOT / "data" / "snapshots" / "influence-2023-25.json"
PROFILES = ROOT / "frontend" / "src" / "memberProfiles.json"
FEC = "https://www.fec.gov"
router = APIRouter(prefix="/api/influence", tags=["Influence"])


def build_influence():
    profiles = json.loads(PROFILES.read_text())
    members = {candidate: district for district, (_, candidate, _) in IDS.items() if district in profiles}
    candidate_rows = [r for r in fec_rows("fec-cn24.zip", "cn.txt")
                      if len(r) > 9 and r[5] == "H" and ((r[7] == "I" and r[3] == "2024") or r[0] in members)]
    people = {}
    for row in candidate_rows:
        key = members.setdefault(row[0], row[0])
        people[key] = {"name": profiles[key]["name"] if key in profiles else row[1].strip(),
                       "district": row[4] + row[6], "candidate_id": row[0],
                       "source": f"{FEC}/data/candidate/{row[0]}/?cycle=2024"}
    candidates = {r[0]: r[9] for r in candidate_rows}
    committees = {r[0]: r for r in fec_rows("fec-cm24.zip", "cm.txt") if len(r) > 13 and r[9] in {"N", "Q", "O", "V", "W"}}
    groups, records = {}, {}

    def add(identifier, name, kind, district, posted, relation, url, amount, organization=""):
        date = str(posted)
        groups[identifier] = {"id": identifier, "name": name.strip(), "kind": kind, "organization": organization.strip()}
        key = identifier, district, date[:4], relation
        record = {"member": district, "date": date, "relation": relation, "url": url, "amount": float(amount)}
        previous = records.get(key)
        if previous is None or (record["amount"], date, url) > (previous["amount"], previous["date"], previous["url"]):
            records[key] = record

    for row in fec_rows("fec-pas224.zip", "itpas2.txt"):
        if len(row) <= 19 or row[16] not in members or row[0] not in committees or row[19].strip() or not row[4].isdigit():
            continue
        committee = committees[row[0]]
        super_pac = committee[9] == "O"
        if super_pac:
            relation = {"24E": "Independent spending · supports", "24A": "Independent spending · opposes"}.get(row[5])
        else:
            relation = "Direct campaign contribution" if (row[5] == "24K" and candidates.get(row[16]) == row[15]) else None
        if not relation:
            continue
        try:
            date = datetime.strptime(row[13], "%m%d%Y").date()
            amount = Decimal(row[14])
            if date.year not in {2023, 2024} or not amount.is_finite() or amount <= 0:
                continue
        except (ValueError, InvalidOperation):
            continue
        add(row[0], committee[1], "super-pac" if super_pac else "pac", members[row[16]], date, relation,
            f"https://docquery.fec.gov/cgi-bin/fecimg/?{row[4]}", amount,
            "" if committee[13] in {"NONE", "N/A"} else committee[13])

    for district, profile in profiles.items():
        for record in profile["lobby_reports"]:
            name = record["label"].strip()
            identifier = "lda-" + hashlib.sha256(" ".join(name.casefold().split()).encode()).hexdigest()[:16]
            add(identifier, name, "lda", district, record["date"], "Named honoree in LD-203",
                record["source"], record["amount"])

    by_group = {identifier: [] for identifier in groups}
    for key, record in sorted(records.items()):
        by_group[key[0]].append(record)
    return {"covered_members": len(people), "members": people,
            "coverage": "2024 FEC House incumbent candidates and the original archive cohort. FEC entries cover 2023–2024. LD-203 coverage is sampled for 18 members in 2025.",
            "groups": [
        {**group, "records": by_group[identifier]} for identifier, group in sorted(groups.items())
    ]}


@lru_cache(maxsize=1)
def influence_snapshot():
    return json.loads(SNAPSHOT.read_text())


@router.get("")
def influence():
    try:
        return influence_snapshot()
    except FileNotFoundError as error:
        raise HTTPException(503, "The Influence source snapshot is unavailable.") from error


def group_sources(group_id: str, year: int | None):
    try:
        group = next((item for item in influence_snapshot()["groups"] if item["id"] == group_id), None)
    except FileNotFoundError:
        return []
    if not group:
        return []
    profiles = json.loads(PROFILES.read_text())
    records = [row for row in group["records"] if year is None or row["date"].startswith(str(year))]
    # A document can name multiple candidates. Keep the original URL and identify the
    # particular example in the title so THREAD does not mistake it for another relation.
    return [{
        "title": f"{group['name']} · {influence_member_name(row['member'], profiles)}",
        "publisher": "Senate Office of Public Records" if group["kind"] == "lda" else "Federal Election Commission",
        "url": row["url"], "kind": "Filed public record", "published": row["date"],
        "observation_key": f"{group_id}:{row['member']}:{row['date'][:4]}:{row['relation']}",
        "excerpt": f"{row['relation']} · {influence_member_name(row['member'], profiles)} ({row['member']}) · "
                   f"{group['name']} · example reported amount ${row['amount']:,.2f}.",
    } for row in sorted(records, key=lambda item: (-item["amount"], item["member"]))[:14]]


def influence_member_name(member, profiles):
    return influence_snapshot().get("members", {}).get(member, {}).get("name") or profiles.get(member, {}).get("name", member)


if __name__ == "__main__":
    SNAPSHOT.write_text(json.dumps(build_influence(), ensure_ascii=False, separators=(",", ":")) + "\n")
