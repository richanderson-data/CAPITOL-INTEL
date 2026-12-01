"""Build the local campaign contribution slice used by ARGUS."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
import hashlib
import json

from .db import DATA_DIR, RAW_DIR
from .member_profiles import FEC, IDS, fec_rows
from .vault import ARCHIVE

CYCLE = 2024
AIPAC = "C00797670"
SNAPSHOT = DATA_DIR / "snapshots" / "fec-2024-aipac.json"
INPUTS = ("fec-cn24.zip", "fec-cm24.zip", "fec-pas224.zip")


@lru_cache(maxsize=1)
def campaign_snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text())


def build_snapshot() -> dict:
    release = json.loads(ARCHIVE.read_text())
    identities = {
        (filing["state_district"], filing["member_name"])
        for entry in release["entries"] if (filing := entry.get("filing")) and entry["status"] == "Imported"
    }
    districts = {district for district, _ in identities}
    if len(identities) != len(districts):
        raise ValueError("An archive district has more than one reporting identity")

    candidate_ids = {IDS[district][1] for district in districts}
    candidates = {row[0]: row for row in fec_rows(INPUTS[0], "cn.txt") if row[0] in candidate_ids}
    committee = next(row for row in fec_rows(INPUTS[1], "cm.txt") if row[0] == AIPAC)
    if committee[9] not in ("N", "Q"):
        raise ValueError("The contributor must be an FEC PAC")

    payments = defaultdict(dict)
    for row in fec_rows(INPUTS[2], "itpas2.txt"):
        if row[0] != AIPAC or row[16] not in candidates or not row[17].strip():
            continue
        # Deduplicate transaction IDs before evaluating the latest filing instance.
        prior = payments[row[16]].get(row[17])
        if prior is None or (int(row[18] or "0"), row[21]) > (int(prior[18] or "0"), prior[21]):
            payments[row[16]][row[17]] = row

    members = []
    for district, member_name in sorted(identities):
        _, candidate_id, public_name = IDS[district]
        candidate = candidates[candidate_id]
        if candidate[4] + candidate[6] != district or not candidate[9]:
            raise ValueError(f"FEC recipient or district mismatch for {candidate_id}")
        records = []
        for row in payments[candidate_id].values():
            if (row[5] != "24K" or row[15] != candidate[9] or row[19].strip() or row[20].strip()
                    or row[13][-4:] not in ("2023", "2024") or not row[4].isdigit()):
                continue
            amount_cents = int(Decimal(row[14]) * 100)
            if amount_cents > 0:
                records.append({"date": datetime.strptime(row[13], "%m%d%Y").date().isoformat(),
                                "amount_cents": amount_cents, "image_id": row[4], "transaction_id": row[17]})
        members.append({
            "district": district, "archive_name": member_name, "name": public_name,
            "candidate_id": candidate_id, "committee_id": candidate[9],
            "contributions": sorted(records, key=lambda item: (item["date"], item["transaction_id"]), reverse=True),
        })

    return {
        "cycle": CYCLE, "committee_id": AIPAC, "committee_name": committee[1],
        "bulk_source": FEC + "/campaign-finance-data/contributions-committees-candidates-file-description/",
        "input_sha256": {name: hashlib.sha256((RAW_DIR / name).read_bytes()).hexdigest() for name in INPUTS},
        "members": members,
    }


if __name__ == "__main__":
    SNAPSHOT.write_text(json.dumps(build_snapshot(), indent=2) + "\n")
