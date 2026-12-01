"""Build source-backed NEXUS profiles from locally cached public records."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile

from .db import RAW_DIR, ROOT

# Bioguide and FEC IDs are joined explicitly so later district occupants cannot inherit a profile.
IDS = {
    "FL18": ("F000472", "H0FL15104", "Scott Franklin"),
    "OH05": ("L000566", "H8OH05036", "Robert E. Latta"),
    "FL25": ("W000797", "H4FL20023", "Debbie Wasserman Schultz"),
    "TX11": ("P000048", "H0TX11230", "August Pfluger"),
    "GA14": ("G000596", "H0GA06192", "Marjorie Taylor Greene"),
    "GA10": ("C001129", "H4GA10071", "Mike Collins"),
    "WA01": ("D000617", "H0WA08046", "Suzan DelBene"),
    "TN07": ("G000590", "H8TN07076", "Mark E. Green"),
    "GA12": ("A000372", "H2GA12121", "Rick W. Allen"),
    "TX32": ("J000310", "H4TX32089", "Julie Johnson"),
    "IL01": ("J000309", "H2IL01349", "Jonathan Jackson"),
    "OR02": ("B000668", "H0OR02127", "Cliff Bentz"),
    "CA11": ("P000197", "H8CA05035", "Nancy Pelosi"),
    "GA01": ("C001103", "H4GA01039", "Buddy Carter"),
    "TX37": ("D000399", "H4TX10028", "Lloyd Doggett"),
    "TN06": ("R000612", "H8TN06094", "John W. Rose"),
    "IL10": ("S001190", "H2IL10068", "Brad Schneider"),
    "OH07": ("M001222", "H2OH16051", "Max Miller"),
}

CLERK = "https://clerk.house.gov"
MEMBER_DATA = CLERK + "/xml/lists/MemberData.xml"
FEC = "https://www.fec.gov"
LDA = "https://lda.gov"
HOMELAND = "https://homeland.house.gov/2025/01/16/chairman-green-announces-homeland-security-committee-majority-membership-subcommittee-leaders-for-119th-congress/"
OVERSIGHT = "https://oversight.house.gov/release/chairman-comer-announces-subcommittee-chairs-for-the-119th-congress/"
NEW_DEM = "https://newdemocratcoalition.house.gov/members"
RSC = "https://rsc-pfluger.house.gov/about/chair"
PELOSI = "https://pelosi.house.gov/biography"

# These references supplement the current Clerk roster with directly documented roles or events.
HISTORICAL = {
    "GA14": [
        ("House Committee on Homeland Security", "Named to the 119th Congress majority roster in January 2025", HOMELAND),
        ("James Comer", "Announced Greene as chair of the Delivering on Government Efficiency subcommittee in January 2025", OVERSIGHT),
    ],
    "TN07": [
        ("House Committee on Homeland Security", "Chair at the start of the 119th Congress", HOMELAND),
        ("Bennie Thompson", "Ranking member while Green chaired House Homeland Security in early 2025", HOMELAND),
    ],
    "CA11": [
        ("Speaker Emerita", "Served as Speaker of the House and formerly led House Democrats", PELOSI),
        ("Joe Biden", "Awarded Pelosi the Presidential Medal of Freedom in 2024", PELOSI),
    ],
    "TX11": [
        ("Republican Study Committee", "Chair in the 119th Congress", RSC),
        ("MACH 1 Caucus", "Co-founder, according to Pfluger's official biography", RSC),
    ],
    "IL10": [("New Democrat Coalition", "Chair on the coalition roster", NEW_DEM)],
    "WA01": [("New Democrat Coalition", "Listed member", NEW_DEM)],
    "TX32": [("New Democrat Coalition", "Listed member", NEW_DEM)],
}

# Require the first name (including attested alternatives) and exact surname in reported honorees.
FIRST_NAMES = {
    "WA01": {"suzan", "suzanne"}, "GA12": {"rick", "richard"}, "OH05": {"robert", "bob"},
    "GA01": {"buddy", "earl"}, "IL10": {"brad", "bradley"}, "GA10": {"mike", "michael"},
}


def fec_rows(archive: str, file: str):
    with ZipFile(RAW_DIR / archive) as source, source.open(file) as payload:
        yield from csv.reader(io.TextIOWrapper(payload, encoding="latin1"), delimiter="|")


def describe(label, detail, source):
    return dict(label=label, detail=detail, source=source)


def committee_details():
    root = ET.parse(RAW_DIR / "house-members.xml").getroot()
    roster = {m.findtext("member-info/bioguideID"): m for m in root.findall("./members/member")}
    definitions = {c.get("comcode"): c.findtext("committee-fullname") for c in root.findall("./committees/committee")}
    leads = defaultdict(list)
    for member in roster.values():
        for assignment in member.findall("committee-assignments/committee"):
            code, role = assignment.get("comcode"), assignment.get("leadership", "")
            if role.casefold() in {"chair", "chairman", "chairwoman", "ranking member", "ranking minority member"}:
                leads[code].append((member.findtext("member-info/bioguideID"), member.findtext("member-info/official-name"), role))
    return root.get("publish-date"), roster, definitions, leads


def campaign_groups():
    candidates = {r[0]: r for r in fec_rows("fec-cn24.zip", "cn.txt") if r[0] in {v[1] for v in IDS.values()}}
    organizations = {r[0]: r for r in fec_rows("fec-cm24.zip", "cm.txt") if r[9] in {"N", "Q"} and r[13].strip()}
    payments = defaultdict(dict)
    for row in fec_rows("fec-pas224.zip", "itpas2.txt"):
        candidate = candidates.get(row[16])
        if not candidate or row[0] not in organizations or row[5] != "24K" or row[19] == "X":
            continue
        if row[15] != candidate[9] or row[13][-4:] not in {"2023", "2024"} or not row[4].isdigit():
            continue
        # Rank individual reported payments. This is a sample, not a calculated net total.
        if int(row[14]) > 0:
            key = row[0], row[13], row[14], row[16]
            previous = payments[row[16]].get(key)
            if previous is None or int(row[18] or "0") > int(previous[18] or "0"):
                payments[row[16]][key] = row

    def top_groups(candidate_id):
        result = {}
        for row in sorted(payments[candidate_id].values(), key=lambda r: (-int(r[14]), r[0], r[13])):
            org = organizations[row[0]]
            result.setdefault(org[0], {
                **describe(org[13], org[1], f"https://docquery.fec.gov/cgi-bin/fecimg/?{row[4]}"),
                "amount": int(row[14]), "date": f"{row[13][4:]}-{row[13][:2]}-{row[13][2:4]}",
                "committee": FEC + f"/data/committee/{org[0]}/?cycle=2024",
            })
        return list(result.values())[:4]

    return candidates, top_groups


def fetch_lobby_reports(district: str, name: str):
    path = RAW_DIR / f"lda-2025-{district}.json"
    if path.exists():
        return json.loads(path.read_text())
    surname = "Wasserman Schultz" if district == "FL25" else name.split()[-1]
    filters = dict(filing_year=2025, contribution_honoree=surname, lobbyist_exclude="true", page_size=50)
    url = LDA + "/api/v1/contributions/?" + urllib.parse.urlencode(filters)
    reports = []
    # Bound the search to the first two pages and label it as a sample.
    for _ in range(2):
        if not url:
            break
        request = urllib.request.Request(url, headers={"User-Agent": "CapitolIntel local public-records research"})
        with urllib.request.urlopen(request, timeout=15) as response:
            batch = json.load(response)
        reports.extend(batch["results"])
        url = batch["next"]
        if url and urllib.parse.urlparse(url).hostname != "lda.gov":
            raise ValueError("Unexpected LDA pagination host")
    path.write_text(json.dumps(reports))
    return reports


def lobby_links(district, name, reports):
    first_names = FIRST_NAMES.get(district, {name.split()[0].casefold()})
    surnames = {"wasserman", "schultz"} if district == "FL25" else {name.split()[-1].casefold()}
    result = []
    for report in reports:
        if report["filer_type"] != "organization" or not report["registrant"]:
            continue
        source = report["filing_document_url"]
        if urllib.parse.urlparse(source).hostname != "lda.gov":
            continue
        org = report["registrant"]["name"]
        for item in report["contribution_items"]:
            honoree = set(re.findall(r"[a-z]+", item["honoree_name"].casefold()))
            if (item["contribution_type"] != "feca" or not item["date"] or not item["date"].startswith("2025")
                    or not surnames <= honoree or not first_names & honoree):
                continue
            result.append({
                **describe(org, item["payee_name"], source), "amount": float(item["amount"]), "date": item["date"],
                "contributor": org if item["contributor_name"].strip().upper() == "SELF" else item["contributor_name"],
            })
    by_org = {}
    for payment in sorted(result, key=lambda p: (p["amount"], p["date"], p["source"]), reverse=True):
        by_org.setdefault(payment["label"].casefold(), payment)
    return list(by_org.values())[:4]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cached-only", action="store_true", help="Skip remote LDA requests")
    parser.add_argument("--extend-roster", action="store_true", help="Build additional profiles from the cached official House roster")
    args = parser.parse_args()
    roster_date, roster, definitions, leads = committee_details()
    if args.extend_roster:
        profiles = {}
        for bioguide, member in roster.items():
            if not bioguide:
                continue
            district = member.findtext("statedistrict")
            name = member.findtext("member-info/official-name")
            party = {"D": "Democrat", "R": "Republican", "I": "Independent"}.get(member.findtext("member-info/party"), "Other")
            committees = [describe(definitions[a.get("comcode")], a.get("leadership", "Member") + " · " + roster_date, MEMBER_DATA)
                          for a in member.findall("committee-assignments/committee") if a.get("comcode") in definitions]
            portrait = f"https://www.congress.gov/img/member/{bioguide.lower()}_200.jpg"
            profiles[district] = dict(name=name, bioguide=bioguide, party=party, district=district,
                roster_date=roster_date, portrait=portrait, portrait_source=portrait,
                profile_source=f"https://bioguide.congress.gov/search/bio/{bioguide}",
                fec_source=FEC + "/data/candidates/house/?cycle=2024&search=" + urllib.parse.quote(name),
                committees=committees, groups=[], officials=[], campaign_groups=[], lobby_reports=[], lobby_checked=False)
        path = ROOT / "frontend/src/memberRoster.json"
        path.write_text(json.dumps(profiles, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(f"{len(profiles)} official roster profiles · {roster_date}")
        return
    candidates, top_groups = campaign_groups()
    profiles = {}
    for district, (bioguide, candidate_id, name) in IDS.items():
        person = roster.get(bioguide)
        committees, officials = [], []
        if person is not None:
            if person.findtext("statedistrict") != district:
                raise ValueError(f"Clerk district mismatch for {bioguide}")
            for assignment in person.findall("committee-assignments/committee"):
                code = assignment.get("comcode")
                if code not in definitions:
                    continue
                label = definitions[code]
                committees.append(describe(label, assignment.get("leadership", "Member") + " · " + roster_date, MEMBER_DATA))
                for leader_id, leader, role in leads[code]:
                    if leader_id != bioguide:
                        officials.append(describe(leader, f"{role}, {label} · {roster_date} roster", MEMBER_DATA))
        if district in {"GA14", "TN07"}:
            label, detail, source = HISTORICAL[district][0]
            committees.append(describe(label, detail, source))
        groups = [describe(*item) for item in HISTORICAL.get(district, []) if item[0] not in {
            "Joe Biden", "James Comer", "Bennie Thompson", "House Committee on Homeland Security",
        }]
        officials = [describe(*item) for item in HISTORICAL.get(district, []) if item[0] in {
            "Joe Biden", "James Comer", "Bennie Thompson",
        }] + officials
        try:
            if args.cached_only and not (RAW_DIR / f"lda-2025-{district}.json").is_file():
                lobby, lobby_checked = [], False
            else:
                lobby = lobby_links(district, name, fetch_lobby_reports(district, name))
                lobby_checked = True
        except (OSError, ValueError) as exc:
            print(f"LDA unavailable for {district}: {exc}")
            lobby, lobby_checked = [], False
        candidate = candidates[candidate_id]
        if candidate[4] + candidate[6] != district:
            raise ValueError(f"FEC district mismatch for {candidate_id}")
        profiles[district] = {
            "name": person.findtext("member-info/official-name") if person is not None else name,
            "bioguide": bioguide,
            "party": {"DEM": "Democrat", "REP": "Republican"}[candidate[2]],
            "district": district,
            "portrait": f"/members/{bioguide.lower()}.jpg",
            "portrait_source": ("https://member.house.gov/sites/evo-subsites/member.house.gov/files/tx32_johnson.png"
                                if district == "TX32" else f"https://www.congress.gov/img/member/{bioguide.lower()}_200.jpg"),
            "profile_source": f"https://bioguide.congress.gov/search/bio/{bioguide}",
            "fec_source": FEC + f"/data/candidate/{candidate_id}/?cycle=2024",
            "committees": committees,
            "groups": groups,
            "officials": officials[:7],
            "campaign_groups": top_groups(candidate_id),
            "lobby_reports": lobby,
            "lobby_checked": lobby_checked,
        }
        print(f"{district}: {len(lobby)} lobbying records")
    path = ROOT / "frontend" / "src" / "memberProfiles.json"
    path.write_text(json.dumps(profiles, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
