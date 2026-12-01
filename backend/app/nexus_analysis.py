"""Measure co-disclosure in the local House filing archive."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
import re

from fastapi import APIRouter, HTTPException, Query, Request
from numpy import nan_to_num
from scipy.stats import false_discovery_control, hypergeom

from .db import connect, list_transactions
from .thread_identity import name_tokens, reconcile_rows

router = APIRouter(prefix="/api/nexus", tags=["NEXUS"])
MAX_MEMBERS = 300
THRESHOLD = 0.05
METHOD = "One-sided hypergeometric test with Benjamini–Hochberg adjustment across all member pairs."
LIMITS = (
    "The null draws each reporting identity’s observed number of securities uniformly without replacement from the local universe. "
    "Sectors, market conditions, common portfolios and reused securities can make disclosures and pair tests dependent. "
    "Benjamini–Hochberg control has assumptions about that dependence. The archive has incomplete filings and security coverage. "
    "Potentially overlapping name variants without independent identity evidence are excluded. The results describe co-disclosed transactions in one Clerk filing-index year."
)
HOUSE_YEAR = re.compile(r"^https://disclosures-clerk\.house\.gov/public_disc/ptr-pdfs/(\d{4})/\d+\.pdf$")
FRANKLIN_NAMES = {("c", "scott", "franklin"), ("scott", "franklin"), ("scott", "scott", "franklin")}
FRANKLIN_RECORDS = (
    "https://www.congress.gov/118/crec/2023/04/17/169/63/CREC-2023-04-17-pt1-PgE314.pdf",
    "https://www.congress.gov/118/crec/2023/11/29/169/196/CREC-2023-11-29-pt1-PgE1137-6.pdf",
)


@dataclass(frozen=True)
class Overlap:
    left: str
    right: str
    observed: int
    expected: float
    p_value: float
    adjusted_p: float


def compare_pairs(securities):
    universe = len(set().union(*securities.values())) if securities else 0
    if not universe or len(securities) < 2:
        return []
    pairs = list(combinations(sorted(securities), 2))
    left_sizes = [len(securities[left]) for left, _ in pairs]
    right_sizes = [len(securities[right]) for _, right in pairs]
    observed = [len(securities[left] & securities[right]) for left, right in pairs]
    raw = nan_to_num(hypergeom.sf([value - 1 for value in observed], universe, left_sizes, right_sizes), nan=1.0)
    adjusted = false_discovery_control(raw, method="bh")
    results = [Overlap(left, right, both, float(a * b / universe), float(p), float(q))
               for (left, right), a, b, both, p, q in zip(pairs, left_sizes, right_sizes, observed, raw, adjusted)]
    return sorted(results, key=lambda item: (item.adjusted_p, item.p_value, -(item.observed - item.expected), item.left, item.right))


def source_record(row):
    return {"filing_id": row["filing_id"], "row": row["row_number"], "trade_date": row["trade_date"],
            "sha256": row["source_sha256"], "url": row["source_url"]}


def reconciled_alias(row):
    index = HOUSE_YEAR.fullmatch(row["source_url"])
    tokens, suffix = name_tokens(row["member_name"])
    if index and index[1] in {"2023", "2024", "2025"} and row["state_district"] == "FL18" and not suffix and tokens in FRANKLIN_NAMES:
        return {**row, "member_name": "Scott Franklin", "nexus_identity_sources": FRANKLIN_RECORDS}
    return row


def ambiguous_reporters(rows):
    variants = defaultdict(dict)
    across_districts = defaultdict(set)
    for row in rows:
        identity = row["identity"]
        if not identity["member_key"]:
            continue
        tokens, suffix = name_tokens(row["member_name"])
        given = {token for token in tokens[:-1] if len(token) > 1}
        variants[row["state_district"], tokens[-1], suffix][identity["member_key"]] = given
        across_districts[tokens, suffix].add(identity["member_key"])
    excluded = set()
    for keys in across_districts.values():
        if len(keys) > 1:
            excluded.update(keys)
    for family in variants.values():
        for (left, left_names), (right, right_names) in combinations(family.items(), 2):
            if left_names & right_names:
                excluded.update((left, right))
    return excluded


@dataclass
class Analysis:
    securities: dict
    members: dict
    assets: dict
    links: dict
    pairs: list
    total_rows: int
    eligible_rows: int
    ambiguous_rows: int

    def public_pair(self, pair, *, evidence=True):
        common = self.securities[pair.left] & self.securities[pair.right]
        result = {"members": [{**self.members[member], "security_count": len(self.securities[member])} for member in (pair.left, pair.right)],
                  "overlap": pair.observed, "expected": pair.expected, "p_value": pair.p_value, "adjusted_p": pair.adjusted_p}
        if evidence:
            result["shared_assets"] = [
                {**self.assets[asset], "evidence": [self.links[member, asset] for member in (pair.left, pair.right)]}
                for asset in sorted(common, key=lambda key: (self.assets[key]["ticker"], self.assets[key]["name"], key))
            ]
        return result

    def page(self, year, offset, limit):
        strongest = next((pair for pair in self.pairs if pair.observed), None)
        return {
            "index_year": year, "member_count": len(self.members), "security_count": len(self.assets),
            "rows_scanned": self.total_rows, "eligible_rows": self.eligible_rows,
            "ambiguous_identity_rows": self.ambiguous_rows,
            "pair_count": len(self.pairs), "below_threshold": sum(pair.adjusted_p < THRESHOLD for pair in self.pairs),
            "status": "too-many-identities" if len(self.members) > MAX_MEMBERS else "evaluated" if self.pairs else "insufficient-data",
            "threshold": THRESHOLD, "method": METHOD, "limitations": LIMITS,
            "offset": offset, "limit": limit,
            "strongest": self.public_pair(strongest, evidence=False) if strongest else None,
            "pairs": [self.public_pair(pair) for pair in self.pairs[offset:offset + limit]],
        }


def summarize(rows, filing_ids):
    scoped = [row for row in reconcile_rows(map(reconciled_alias, rows)) if row["filing_id"] in filing_ids]
    unresolved = ambiguous_reporters(scoped)
    securities, members, assets, links = defaultdict(set), {}, {}, {}
    eligible = ambiguous = 0
    for row in sorted(scoped, key=lambda row: (row["filing_id"], row["row_number"])):
        identity = row["identity"]
        member, asset = identity["member_key"], identity["security_key"]
        if member in unresolved or identity["member_status"] == "ambiguous":
            ambiguous += 1
            continue
        if not (identity["usable_for_count"] and identity["security_status"] == "ticker-and-issuer" and row["source_sha256"]):
            continue
        if not member or not asset:
            continue
        eligible += 1
        securities[member].add(asset)
        members.setdefault(member, {"id": member, "name": " ".join(re.sub(r"\b(?:Mr|Mrs|Ms|Rep)\.?(?=\s)", "", identity["member_name"], flags=re.I).split()),
                                    "district": row["state_district"], "filing_id": row["filing_id"],
                                    "identity_sources": row.get("nexus_identity_sources", ())})
        assets.setdefault(asset, {"id": asset, "ticker": identity["security_symbol"], "name": identity["security_label"]})
        links.setdefault((member, asset), source_record(row))
    pairs = compare_pairs(securities) if len(members) <= MAX_MEMBERS else []
    return Analysis(securities, members, assets, links, pairs, len(scoped), eligible, ambiguous)


@lru_cache(maxsize=10)
def cached_analysis(archive_sha256, archive_path, year, filing_ids):
    # The startup snapshot is immutable and has an archive-specific fingerprint.
    # Collect the archive before filtering so amendment conflicts stay visible.
    with connect(archive_path) as db:
        rows = list_transactions(db)
    return summarize(rows, filing_ids)


@router.get("/analysis")
def network_analysis(request: Request, year: int = Query(ge=1900, le=2100), offset: int = Query(0, ge=0), limit: int = Query(5, ge=1, le=20)):
    state = request.app.state
    release = state.release
    if year not in {index["year"] for index in release["indices"]}:
        raise HTTPException(404, "The selected filing index year is unavailable in this archive.")
    identifiers = frozenset(entry["filing_id"] for entry in release["entries"] if entry["index_year"] == year and entry["status"] == "Imported")
    result = cached_analysis(state.argus_jobs.archive_sha256, state.db_path, year, identifiers)
    return result.page(year, offset, limit)
