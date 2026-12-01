"""Conservative member, security and filing reconciliation for THREAD."""

from collections import defaultdict
from functools import lru_cache
import re
from unicodedata import normalize
from urllib.parse import parse_qs, urlsplit

from .member_profiles import FIRST_NAMES, IDS

FEC_PATH = re.compile(r"^/data/candidate/(H\d[A-Z]{2}\d{5})/?$")
FILING_STATUS = re.compile(r"(?:^|\n)Filing status: Amended(?:\n|$)", re.I)
AMENDMENT_ID = re.compile(r"^(\d{10})\s+(?:(SP|JT|DC)\s+)?(.+)$")
SOURCE_ARTIFACT = re.compile(r"^(?:\d{1,2}/\d{1,2}/\d{2,4}\b|financial disclosure\b|\d{10}\b)", re.I)
SHARE_CLASS = re.compile(r"\b(?:class|series)\s+([a-z0-9]{1,4})(?=\b)", re.I)
SECURITY_SUFFIX = re.compile(
    r"(?:[\s,.-]+(?:(?:class|series) [a-z0-9]+(?: (?:common|ordinary|capital|voting) (?:stock|shares))?"
    r"|(?:common|ordinary|capital|voting) (?:stock|shares)))+$", re.I,
)
SYMBOL = re.compile(r"^[A-Z][A-Z0-9]{0,11}(?:[.\-/][A-Z0-9]{1,4})?$")
LEGAL_NAMES = {"incorporated": "inc", "corporation": "corp", "company": "co", "limited": "ltd"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
TITLES = {"hon", "honorable", "mr", "mrs", "ms", "dr", "rep"}
SHARES = {"ST", "ET", "MF", "CS", "PS", "RS"}


def words(value):
    return re.findall(r"[^\W\d_]+", normalize("NFKC", value).casefold())


@lru_cache(maxsize=4096)
def name_tokens(name, fec_name=False):
    parts = [part.strip() for part in name.split(",")]
    tail = [word for part in parts[1:] for word in words(part)]
    suffix = next((word for word in reversed(tail) if word in SUFFIXES), None) if fec_name else None
    if fec_name and len(parts) > 1 and any(word not in SUFFIXES | TITLES for word in tail):
        given = [word for word in tail if word not in SUFFIXES | TITLES]
        if given[-1:] == ["the"]:
            given.pop()
        tokens = [*given, *words(parts[0])]
    else:
        tokens = [word for word in words(" ".join(parts)) if word not in TITLES]
        if tokens[-1:] == ["the"]:
            tokens.pop()
    if tokens and tokens[-1] in SUFFIXES:
        suffix = tokens.pop()
    return tuple(tokens), suffix


def same_candidate(archive_name, candidate_name, district, candidate_id):
    reported, archive_suffix = name_tokens(archive_name)
    registered, fec_suffix = name_tokens(candidate_name, fec_name=True)
    if min(len(reported), len(registered)) < 2 or (archive_suffix and fec_suffix and archive_suffix != fec_suffix):
        return False
    known = IDS.get(district)
    known_id = bool(known and known[1] == candidate_id)
    if archive_suffix != fec_suffix and not known_id:
        return False
    if reported == registered:
        return True
    if known_id:
        aliases = FIRST_NAMES.get(district, set())
        if reported[0] in aliases and registered[0] in aliases and reported[-1] == registered[-1] and (
            len(reported) == 2 or len(registered) == 2
        ):
            return True
    if len(reported) != len(registered) or reported[0] != registered[0] or reported[-1] != registered[-1]:
        return False
    return all(a == b or (min(len(a), len(b)) == 1 and a[0] == b[0]) for a, b in zip(reported[1:-1], registered[1:-1]))


@lru_cache(maxsize=16384)
def issuer_name(name):
    label = SECURITY_SUFFIX.sub("", name.strip().casefold())
    parts = re.findall(r"[^\W_]+", normalize("NFKC", label))
    return " ".join(LEGAL_NAMES.get(word, word) for word in parts)


def reported_name(row):
    name = re.sub(r"\b(?:Hon|Dr)\.?(?=\s)", "", row.get("member_name", ""), flags=re.I)
    return " ".join(name.split())


def validated_registry(snapshot):
    people = defaultdict(list)
    for key, person in (snapshot or {}).get("members", {}).items():
        district, candidate_id = person["district"], person["candidate_id"]
        url = urlsplit(person["source"])
        source_id = FEC_PATH.fullmatch(url.path)
        cycles = parse_qs(url.query).get("cycle", [])
        if url.scheme != "https" or url.netloc != "www.fec.gov" or not source_id or source_id[1] != candidate_id:
            continue
        if len(cycles) != 1 or not re.fullmatch(r"20\d{2}", cycles[0]):
            continue
        if key != candidate_id and (key != district or IDS.get(district, (None, None))[1] != candidate_id):
            continue
        people[district].append((key, person, int(cycles[0])))
    return people


def reference(row):
    return {
        "filing_id": row.get("filing_id"), "row": row.get("row_number"), "sha256": row.get("source_sha256"),
    }


def add_issue(row, code, detail, related=()):
    row["identity"]["issues"].append({"code": code, "detail": detail, "source_refs": list(related[:12]),
                                        "related_count": len(related)})


def security_fields(row):
    original = " ".join((row.get("asset_name") or "").split())
    marker = bool(FILING_STATUS.search(row.get("comments") or ""))
    amendment = AMENDMENT_ID.fullmatch(original) if marker else None
    label = amendment[3] if amendment else original
    symbol = (row.get("ticker") or "").strip().upper()
    if re.fullmatch(r"[A-Z][A-Z0-9]{0,10}-[A-Z]", symbol):
        symbol = symbol.replace("-", ".")
    share = SHARE_CLASS.search(label)
    share_class = share[0].casefold() if share else ""
    return label, symbol, issuer_name(label), share_class, marker, amendment


def reconcile_rows(rows, snapshot=None):
    """Return source rows with identity and review metadata in their original order."""
    people = validated_registry(snapshot)
    matched = {}
    result, security_parts = [], []
    family_names, symbol_classes = defaultdict(set), defaultdict(set)

    for original in rows:
        row = {**original, "identity": {"issues": [], "usable_for_count": True}}
        district, name = row.get("state_district", ""), row.get("member_name", "")
        year, tokens = (row.get("trade_date") or "")[:4], name_tokens(name)[0]
        person_key = (district, name, year)
        if person_key not in matched:
            matched[person_key] = [
                (key, person) for key, person, cycle in people[district]
                if year in {str(cycle - 1), str(cycle)} and same_candidate(name, person["name"], district, person["candidate_id"])
            ]
        family_names[district, tokens].add(name_tokens(name)[1])
        label, symbol, issuer, share_class, marker, amendment = security_fields(row)
        code = row.get("asset_type_code", "")
        symbol_group = (code, symbol, issuer)
        if share_class:
            symbol_classes[symbol_group].add(share_class)
        security_parts.append((label, symbol, issuer, share_class, marker, amendment))
        result.append(row)

    sources, observations, amendment_groups, amendment_ids = (defaultdict(list) for _ in range(4))
    for row, (label, symbol, issuer, share_class, marker, amendment) in zip(result, security_parts):
        identity = row["identity"]
        district, name = row.get("state_district", ""), row.get("member_name", "")
        year = (row.get("trade_date") or "")[:4]
        tokens, suffix = name_tokens(name)
        matches = matched[district, name, year]
        ambiguous_suffix = not suffix and len(family_names[district, tokens]) > 1
        if len(matches) > 1 or ambiguous_suffix:
            member_key, status = None, "ambiguous"
            add_issue(row, "member-ambiguous", "The name could match more than one member or generational suffix.")
        elif len(matches) == 1:
            registry_key, person = matches[0]
            member_key, status = f"fec:{person['candidate_id']}", "dated-fec-match"
            identity.update(member_registry_key=registry_key, member_source=person["source"])
        elif len(tokens) >= 2 and any(len(token) >= 2 for token in tokens[:-1]) and re.fullmatch(r"[A-Z]{2}\d{2}", district):
            member_key, status = "house:" + ":".join((district, " ".join(tokens), suffix or "")), "filed-name"
        else:
            member_key, status = None, "unresolved"
            add_issue(row, "member-unresolved", "The filing does not identify a full member name and House district.")
        identity.update(member_key=member_key, member_name=reported_name(row), member_status=status, member_as_of=row.get("trade_date"))

        code = row.get("asset_type_code", "")
        classes = symbol_classes.get((code, symbol, issuer), set())
        if SOURCE_ARTIFACT.match(label):
            security_key, security_status = None, "unresolved"
            add_issue(row, "security-unresolved", "The asset text starts with an unassigned source identifier or note.")
        elif len(classes) > 1 and not share_class:
            security_key, security_status = None, "ambiguous"
            add_issue(row, "security-class-ambiguous", "This symbol has incompatible share classes in the filed records.")
        elif symbol and SYMBOL.fullmatch(symbol) and issuer and code in SHARES:
            share_class = share_class or next(iter(classes), "")
            security_key, security_status = f"listed:{code}:{symbol}:{issuer}:{share_class}", "ticker-and-issuer"
        elif code == "CT" and label:
            security_key, security_status = f"crypto:{symbol}:{label.casefold()}", "filed-crypto-label"
        elif code == "OP":
            security_key, security_status = None, "unresolved-contract"
            add_issue(row, "contract-terms-unverified", "The symbol identifies an underlying asset and does not uniquely identify the option contract.")
        else:
            security_key, security_status = None, "filed-label-only"
        identity.update(security_key=security_key, security_status=security_status, issuer_key=issuer or None,
                        security_label=label, security_symbol=symbol or None,
                        amendment_reference=amendment[1] if amendment else None, amended=marker)

        if marker:
            add_issue(row, "amendment-as-filed", "The House filing marks this row as amended. The original transaction row has not been established.")
        document = row.get("filing_id"), row.get("row_number")
        if None not in document:
            sources[document].append(row)
        if member_key and security_key and row.get("trade_date"):
            owner = row.get("owner_code") or (amendment[2] if amendment else None)
            amendment_key = (member_key, security_key, row["trade_date"], owner)
            observation_key = (*amendment_key, row.get("action"), row.get("amount_min_usd"), row.get("amount_max_usd"))
            observations[observation_key].append(row)
            amendment_groups[amendment_key].append(row)
            identity["observation_key"] = observation_key
            if amendment:
                amendment_ids[member_key, amendment[1]].append(row)
        else:
            identity.update(observation_key=None, usable_for_count=False)

    for items in sources.values():
        if len(items) <= 1:
            continue
        forks = {item.get("source_sha256") for item in items}
        versions_differ = len(forks) > 1 or len({item["identity"]["observation_key"] for item in items}) > 1
        code = "source-version-conflict" if versions_differ else "repeated-source-row"
        detail = "Multiple versions of the same filing row disagree." if versions_differ else "The same source row appears more than once."
        refs = [reference(item) for item in items]
        for item in items:
            add_issue(item, code, detail, refs)
            if versions_differ:
                item["identity"]["usable_for_count"] = False

    for items in observations.values():
        if len({(item.get("filing_id"), item.get("row_number")) for item in items}) <= 1:
            continue
        refs = [reference(item) for item in items]
        for item in items:
            add_issue(item, "possible-duplicate", "These rows share the same reported member, asset, date, action, owner and range.", refs)

    for groups in (amendment_groups, amendment_ids):
        for items in groups.values():
            if not any(item["identity"]["amended"] for item in items):
                continue
            if len({item["identity"]["observation_key"] for item in items}) <= 1:
                continue
            refs = [reference(item) for item in items]
            for item in items:
                if not any(issue["code"] == "amendment-overlap" for issue in item["identity"]["issues"]):
                    add_issue(item, "amendment-overlap", "An amended row overlaps another disclosure, with different reported terms.", refs)
                item["identity"]["usable_for_count"] = False
    return result
