"""Compare collected records without guessing which observations belong together."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
import re
from urllib.parse import urlsplit

LEADS = {"news headline", "search result", "background"}
RECORD_ID = re.compile(
    r"\b(?P<kind>contract|award|grant|solicitation|case|docket|filing|report)\s+(?:number\s+|ID\s+|No\.?\s*|#\s*)"
    r"(?P<value>[A-Z0-9][A-Z0-9./-]{3,})\b", re.I,
)
REVISION_HEADER = re.compile(r"^\s*(?:correction|corrigendum|amendment|erratum|revised notice)(?:\b|\s*[:—–-])", re.I)
REVISION_TEXT = re.compile(r"\b(?:this (?:notice|document|report|filing) (?:corrects|amends|supersedes|replaces)|"
                           r"earlier version (?:mistakenly|incorrectly|erroneously|misstated)|"
                           r"correction to|replaces the earlier|should (?:have )?read)\b", re.I)
AMOUNTS = re.compile(
    r"(?:\b(?P<field>award amount|grant amount|contract value|contract amount|total award|"
    r"reported award amount)\b(?:\s+(?:is|was|of|to|from|now|currently|now is|to be|has been corrected to))?\s*[:=]?\s*"
    r"|\b(?:award(?:ed)?|grant(?:ed)?)\b(?:(?![.;!?]).){0,100}?\b(?:for|of)\s+)"
    r"(?P<value>\$\s*[\d,]+(?:\.\d+)?(?:\s+(?:thousand|million|billion))?)", re.I,
)
METRIC_DATE = re.compile(
    r"\b(?P<field>performance start date|award date|effective date|signature date|filing date|signed on|took effect on|awarded on)"
    r"(?:\s+(?:is|was|of))?\s*[:=]?\s*"
    r"(?P<value>\d{4}-\d{2}-\d{2}|[A-Z][a-z]+\.?\s+\d{1,2},?\s+\d{4})", re.I,
)
TRADE_ROW = re.compile(
    r"(?P<member>.+?) reported a (?P<action>purchase|sale|exchange) of (?P<asset>.+?) on "
    r"(?P<date>\d{4}-\d{2}-\d{2}), in the disclosed range "
    r"(?P<range>\$[\d,]+(?:\.\d+)?\s*[–—-]\s*\$[\d,]+(?:\.\d+)?)\b", re.I,
)
FILED_ON = re.compile(r"\b(?:the report was filed|filed on)\s+(\d{4}-\d{2}-\d{2})\b", re.I)
CURRENT_VALUE = re.compile(r"\b(?:correct amount|correct value|corrected amount|corrected value)\s+(?:is|was)\s+"
                           r"(\$\s*[\d,]+(?:\.\d+)?(?:\s+(?:thousand|million|billion))?)", re.I)
PREVIOUS_VALUE = re.compile(r"\b(?:misstated(?: [^.;]{1,70})? as|previously stated|previously reported|previously listed)\s+"
                            r"(\$\s*[\d,]+(?:\.\d+)?(?:\s+(?:thousand|million|billion))?)", re.I)


def text(value):
    return " ".join((value or "").split())


def source_excerpt(source):
    return text(source.get("excerpt"))


def source_host(source):
    return (urlsplit(source.get("url") or "").hostname or "").removeprefix("www.")


def readable_sources(sources):
    return [source for source in sources if source.get("id") is not None and source_excerpt(source)
            and source.get("kind", "").casefold() not in LEADS]


def documented_date(value):
    from .thread_synthesis import excerpt_date

    return excerpt_date(f"dated {value}") if value else None


def publication_date(source):
    """Use publication/filing metadata. Legacy House `published` is the trade date."""
    if value := source.get("publication_date") or source.get("filing_date"):
        return documented_date(value)
    if source.get("kind", "").casefold() == "house transaction":
        match = FILED_ON.search(source_excerpt(source))
        return documented_date(match[1]) if match else None
    if source.get("kind", "").casefold() == "filed public record":
        return None
    return documented_date(source.get("published"))


def record_keys(source):
    event=source.get('event_reference') or {}
    if event.get('event_id') and re.fullmatch(r'house:[A-Za-z0-9:_-]+',event['event_id']):
        return {('reconciled event',event['event_id'])}
    filing = source.get("filing") or {}
    if filing.get("filing_id") and filing.get("row"):
        return {("filing row", f"{filing['filing_id']}#{filing['row']}")}
    identifier, record_type = source.get("record_id"), source.get("record_type")
    if isinstance(identifier, str) and isinstance(record_type, str) and re.fullmatch(r"[A-Za-z0-9_./-]{1,180}", identifier):
        return {(record_type.casefold(), identifier.upper())}
    content = source_excerpt(source)
    matches = [*RECORD_ID.finditer(source.get("title", "")), *RECORD_ID.finditer(content)]
    return {("contract" if match["kind"].casefold() in {"award", "contract"} else match["kind"].casefold(),
             match["value"].upper().rstrip("./"))
            for match in matches if re.search(r"\d", match["value"]) and
            (re.search(r"[A-Z]", match["value"], re.I) or len(match["value"]) >= 6)}


def money(value):
    number, *scale = value.replace("$", "").replace(",", "").lower().split()
    return Decimal(number) * {"thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}.get(
        scale[0] if scale else "", 1)


def display_amount(value):
    whole, _, fraction = f"{value:f}".partition(".")
    fraction = fraction.rstrip("0")
    return f"${int(whole):,}" + (f".{fraction}" if fraction else "")


def revision(source):
    return bool(REVISION_HEADER.search(source.get("title", "")) or REVISION_TEXT.search(source_excerpt(source)))


def statement(source, value, quote):
    return {"source_id": source["id"], "value": value, "quote": quote,
            "publication_date": publication_date(source)}


def version_fields(source):
    excerpt = source_excerpt(source)
    if source.get("kind", "").casefold() == "house transaction":
        if match := TRADE_ROW.match(excerpt):
            lower, upper = re.split(r"\s*[–—-]\s*", match["range"])
            values = {"transaction action": match["action"].casefold(), "asset": match["asset"],
                      "transaction date": match["date"],
                      "disclosed amount range": f"{display_amount(money(lower))}–{display_amount(money(upper))}"}
            return {name: statement(source, value, match[0]) for name, value in values.items()}
        return {}
    fields = defaultdict(list)
    # A correction that explicitly supplies its current value can be compared to the archived value.
    if revision(source) and (current := CURRENT_VALUE.search(excerpt)):
        explicit = re.search(r"\b(?:contract value|contract amount|grant amount|award amount)\b", excerpt, re.I)
        label = explicit[0].casefold().replace("contract amount", "contract value") if explicit else "award amount"
        fields[label].append(statement(source, display_amount(money(current[1])), current[0]))
    else:
        for match in AMOUNTS.finditer(excerpt):
            label = (match["field"] or "award amount").casefold()
            if label in {"total award", "reported award amount"}:
                label = "award amount"
            if label == "contract amount":
                label = "contract value"
            fields[label].append(statement(source, display_amount(money(match["value"])), match[0]))
    for match in METRIC_DATE.finditer(excerpt):
        value = documented_date(match["value"])
        if value:
            label = {"signed on": "signature date", "took effect on": "effective date", "awarded on": "award date"}.get(
                match["field"].casefold(), match["field"].casefold())
            fields[label].append(statement(source, value, match[0]))
    # One document can describe multiple figures. Only extract unambiguous fields for cross-source comparison.
    return {name: versions[0] for name, versions in fields.items() if len({item["value"] for item in versions}) == 1}


def draft_stage(source):
    kind = source.get("kind", "").casefold()
    if kind in {"proposed rule", "rule"}:
        return kind
    return ""


def check(title, finding, status, sources, method, caveats=(), evidence=()):
    return {"title": title, "finding": finding, "status": status,
            "sources": list(dict.fromkeys(sources)), "method": method, "caveats": list(caveats),
            "evidence": list(evidence)}


IDENTITY_CHECKS = {
    "source-version-conflict": ("Compare versions of the same filing row", "conflicting"),
    "amendment-overlap": ("Compare the amended row with overlapping disclosures", "conflicting"),
    "member-ambiguous": ("Check the reporting member’s identity", "unresolved"),
    "member-unresolved": ("Check which member made the filing", "unresolved"),
    "possible-duplicate": ("Test whether matching rows repeat one trade", "unresolved"),
    "repeated-source-row": ("Check repeated citations of the same source row", "supported"),
    "security-unresolved": ("Check the filed security identifier", "unresolved"),
    "security-class-ambiguous": ("Check whether the reported share classes match", "unresolved"),
    "contract-terms-unverified": ("Check which option contract the row describes", "unresolved"),
    "amendment-as-filed": ("Check the original row behind the amendment label", "unresolved"),
}


def reference_key(reference):
    filing_id, row = reference.get("filing_id"), reference.get("row")
    return (str(filing_id), str(row), reference.get("sha256")) if filing_id and row else None


def identity_checks(sources, resolved=()):
    groups = defaultdict(list)
    by_key = defaultdict(list)
    by_row = defaultdict(list)
    by_id = {source["id"]: source for source in sources}
    for source in sources:
        if key := reference_key(source.get("filing") or {}):
            by_key[key].append(source["id"])
            by_row[key[:2]].append(source["id"])
        if source["id"] in resolved:
            continue
        for issue in (source.get("identity") or {}).get("issues", []):
            if issue.get("code") in IDENTITY_CHECKS:
                groups[issue["code"]].append((source, issue))
    checks = []
    for code, group in groups.items():
        title, status = IDENTITY_CHECKS[code]
        source_ids = {source["id"] for source, _ in group}
        references = {}
        for source, issue in group:
            for reference in [*issue.get("source_refs", []), source.get("filing") or {}]:
                if key := reference_key(reference):
                    matches = by_key[key] if key[-1] else by_row[key[:2]]
                    matched = matches[0] if len(matches) == 1 else None
                    if matched is not None:
                        source_ids.add(matched)
                    references[key] = {**reference, "source_id": matched}
        ids = sorted(source_ids)
        evidence = [statement(by_id[identifier], code, source_excerpt(by_id[identifier])) for identifier in ids
                    if source_excerpt(by_id[identifier])]
        finding = group[0][1].get("detail") or title
        checks.append({**check(title, finding, status, ids,
                              "Compared the filed identifiers, report references and matched row fields.",
                              ("The source references preserve each reported row and its document fingerprint.",), evidence),
                       "code": code, "source_refs": list(references.values())})
    return checks


def version_order(left, right):
    """Return older/current IDs only with affirmative evidence of a revision."""
    ea,eb=left.get('event_reference') or {},right.get('event_reference') or {}
    if ea.get('event_id') and ea.get('event_id')==eb.get('event_id') and ea.get('revision')==eb.get('revision'):
        if isinstance(ea.get('version'),int) and isinstance(eb.get('version'),int) and ea['version']!=eb['version']:
            return (left['id'],right['id']) if ea['version']<eb['version'] else (right['id'],left['id'])
    a, b = left.get("filing") or {}, right.get("filing") or {}
    if a.get("sha256") and b.get("sha256") and a["sha256"] != b["sha256"]:
        if bool(left.get("prior_case")) != bool(right.get("prior_case")):
            return (left["id"], right["id"]) if left.get("prior_case") else (right["id"], left["id"])
    issuing_host = source_host(left)
    if not issuing_host or issuing_host != source_host(right):
        return None
    left_revised, right_revised = revision(left), revision(right)
    if left_revised and right_revised:
        a_date, b_date = publication_date(left), publication_date(right)
        if a_date and b_date and a_date != b_date:
            return (left["id"], right["id"]) if a_date < b_date else (right["id"], left["id"])
        if left.get("url") == right.get("url") and bool(left.get("snapshot_version")) != bool(right.get("snapshot_version")):
            return (left["id"], right["id"]) if left.get("snapshot_version") else (right["id"], left["id"])
        return None
    if not left_revised and not right_revised:
        return None
    earlier, amended = (right, left) if left_revised else (left, right)
    old_date, current_date = publication_date(earlier), publication_date(amended)
    if old_date and current_date and current_date < old_date:
        return None
    return earlier["id"], amended["id"]


def reconcile_sources(sources):
    """Identify scoped field conflicts and revisions while preserving all observations."""
    readable = readable_sources(sources)
    lookup = {source["id"]: source for source in readable}
    grouped = defaultdict(lambda: defaultdict(list))
    conflicts, corrections = [], []
    changed_urls = {source["url"] for source in readable if source.get("url") and
                    (source.get("revision_of") == source["url"] or source.get("snapshot_version"))}
    for source in readable:
        keys = record_keys(source)
        if not keys and source.get("url") in changed_urls:
            keys = {("publication", source["url"])}
        if len(keys) != 1:
            continue
        key, = keys
        stage = draft_stage(source)
        for field, observation in version_fields(source).items():
            grouped[(*key, stage)][field].append(observation)

    for (kind, identifier, _stage), fields in grouped.items():
        record = f"{kind.title()} {identifier}" if kind != "publication" else next(
            (source["title"] for source in readable if source.get("url") == identifier), identifier)
        for field, items in fields.items():
            if len({item["value"] for item in items}) < 2:
                continue
            current = set()
            older = set()
            for i, left in enumerate(items):
                for right in items[i + 1:]:
                    if left["value"] == right["value"]:
                        continue
                    if order := version_order(lookup[left["source_id"]], lookup[right["source_id"]]):
                        earlier, amended = order
                        older.add(earlier)
                        current.add(amended)
            active = [item for item in items if item["source_id"] not in older] or items
            corrected = [item for item in active if item["source_id"] in current]
            if len({item["value"] for item in corrected}) == 1 and len(items) != len(active):
                newest = corrected[0]
                history = [item for item in items if item not in active or item in corrected]
                values = ", ".join(dict.fromkeys(item["value"] for item in items if item not in active))
                item = check(
                    "Compare the earlier and revised records",
                    f"The revised copy gives the {field} of {record} as {newest['value']}, replacing {values} in an earlier copy.",
                    "superseded", (entry["source_id"] for entry in history), "Compared an explicit revision or two fingerprinted versions of the same record.",
                    ("The earlier record remains in the case history. The comparison covers the cited field.",), history,
                )
                corrections.append({**item, "record": record, "field": field, "superseded_sources": sorted(older),
                                    "current_sources": [entry["source_id"] for entry in corrected]})
            if len({item["value"] for item in active}) > 1:
                values = " and ".join(dict.fromkeys(entry["value"] for entry in active))
                item = check(
                    "Compare the conflicting source records",
                    f"The collected records give different values for the {field} of {record}, including {values}.",
                    "conflicting", (entry["source_id"] for entry in active), "Matched the record identifier and compared the same named field.",
                    ("The collected evidence does not establish which value is current. Check the issuing authority or a dated revision.",), active,
                )
                conflicts.append({**item, "record": record, "field": field})

    covered = {identifier for correction in corrections for identifier in correction["sources"]}
    for source in readable:
        if source["id"] in covered or not revision(source):
            continue
        excerpt = source_excerpt(source)
        earlier, current = PREVIOUS_VALUE.search(excerpt), CURRENT_VALUE.search(excerpt)
        if not earlier or not current or money(earlier[1]) == money(current[1]):
            continue
        old, new = (display_amount(money(match[1])) for match in (earlier, current))
        item = check(
            "Read the source’s correction",
            f"The correction changes the previously reported amount from {old} to {new}.",
            "superseded", [source["id"]], "Located both values in the same publisher’s explicit correction.",
            ("An independent copy of the earlier publication was not available in the collected evidence.",),
            [statement(source, old, earlier[0]), statement(source, new, current[0])],
        )
        corrections.append({**item, "record": source["title"], "field": "reported amount", "superseded_sources": [],
                            "current_sources": [source["id"]]})
    return {"contradictions": conflicts, "corrections": corrections}


def date_check(spans):
    dated = {}
    dual_dates = []
    for span in spans:
        source_id = span.source["id"]
        if not span.event_date or source_id in dated:
            continue
        dated[source_id] = span
        published = publication_date(span.source)
        if published:
            dual_dates.append((span, published))
    if example := next(((span, published) for span, published in dual_dates if span.event_date != published), None):
        span, published = example
        kind = "filing" if span.source["kind"].casefold() == "house transaction" else "publication"
        days = (date.fromisoformat(published) - date.fromisoformat(span.event_date)).days
        offset = f"{abs(days)} {'day' if abs(days) == 1 else 'days'} {'after' if days > 0 else 'before'}"
        return check(
            "Separate event dates from reporting dates",
            f"“{span.source['title']}” lists {span.event_date} for the event and {published} for the {kind}, {offset} the event date.",
            "supported", [span.source["id"]], "Compared the date stated in the evidence with the filing or publication date.",
            ("The date offset describes the record. It does not establish when anyone learned about the event.",),
            [statement(span.source, span.event_date, span.quote)],
        )
    if len(dated) >= 2:
        ordered = sorted(dated.values(), key=lambda span: span.event_date)
        early, late = ordered[0], ordered[-1]
        if early.event_date != late.event_date:
            return check(
                "Order the explicitly dated events",
                f"The excerpts date “{early.source['title']}” to {early.event_date} and “{late.source['title']}” to {late.event_date}.",
                "supported", [early.source["id"], late.source["id"]], "Ordered dates expressly stated in readable excerpts.",
                ("Publication dates did not substitute for dates in the underlying evidence.",),
                [statement(span.source, span.event_date, span.quote) for span in (early, late)],
            )
    if dated:
        example = next(iter(dated.values()))
        return check(
            "Check whether the record establishes an event sequence",
            f"The dated excerpts establish {example.event_date}. They do not establish an earlier and later event in this case.",
            "unresolved", list(dated), "Looked for explicitly stated dates attached to separate events.",
            ("Publication timestamps cannot establish when the underlying events took place.",),
            [statement(example.source, example.event_date, example.quote)],
        )
    return None


def contract_date_check(trades, public):
    from .thread_identity import issuer_name

    by_issuer = defaultdict(list)
    for source, trade in trades:
        for name in [source.get("company_hint"), *((entity.get("name") for entity in source.get("entities", [])
                                                    if entity.get("kind") == "organization"))]:
            if name:
                by_issuer[issuer_name(name)].append((source, trade))
    for record in public:
        event = documented_date(record.get("event_date"))
        if record.get("record_type") != "contract" or not event or event not in source_excerpt(record):
            continue
        recipients = [entity["name"] for entity in record.get("entities", []) if entity.get("kind") == "organization" and entity.get("name")]
        for name in recipients:
            related = by_issuer.get(issuer_name(name), [])
            if not related:
                continue
            trade_source, trade = min(related, key=lambda item: abs((date.fromisoformat(item[1]["date"]) - date.fromisoformat(event)).days))
            days = (date.fromisoformat(event) - date.fromisoformat(trade["date"])).days
            difference = (f"{abs(days)} {'day' if abs(days) == 1 else 'days'} {'after' if days > 0 else 'before'} the cited trade"
                          if days else "on the same date as the cited trade")
            return check(
                "Compare the trade date with the named recipient’s contract record",
                f"{trade['member']} reported a {trade['action']} dated {trade['date']}. The contract record for {name} lists "
                f"{event} as its performance start, {difference}.",
                "supported", [trade_source["id"], record["id"]], "Matched the recorded issuer and recipient names, then compared the explicit dates.",
                ("The performance start is distinct from the award announcement, effective date and payment dates.",
                 "The date comparison cannot establish when the contract became public or how anyone learned about it."),
                [statement(trade_source, trade["date"], trade[0]), statement(record, event, source_excerpt(record))],
            )
    return None


def member_key(source, trade):
    identity = source.get("identity") or {}
    if identity.get("member_status") in {"ambiguous", "unresolved"}:
        return f"unresolved:{source['id']}"
    if key := identity.get("member_key"):
        return key.casefold()
    district, name = member_as_filed(source, trade)
    return f"filed:{district}:{name}"


def member_as_filed(source, trade):
    return text(source.get("district")).upper(), text(source.get("reporting_member") or trade["member"]).casefold()


def case_member_keys(trades):
    """Bridge an exact filed identity to a unique dated FEC match in the same district."""
    registry_matches = defaultdict(set)
    unresolved = set()
    result = {}
    for source, trade in trades:
        key = member_key(source, trade)
        result[source["id"]] = key
        district, name = member_as_filed(source, trade)
        if (source.get("identity") or {}).get("member_status") == "ambiguous":
            unresolved.add((district, name))
        if re.fullmatch(r"[A-Z]{2}\d{2}", district) and key.startswith("fec:"):
            registry_matches[district, name].add(key)
    for source, trade in trades:
        source_id = source["id"]
        key = result[source_id]
        filed = member_as_filed(source, trade)
        matches = registry_matches.get(filed, set())
        if filed not in unresolved and len(matches) == 1 and key.startswith(("house:", "filed:")):
            result[source_id] = next(iter(matches))
    return result


def member_labels(trades):
    duplicate = defaultdict(int)
    for _, trade in trades:
        duplicate[text(trade["member"]).casefold()] += 1
    labels = {}
    for source, trade in trades:
        name = text(trade["member"])
        label = f"{name} ({source['district']})" if source.get("district") and duplicate[name.casefold()] > 1 else name
        labels.setdefault(label.casefold(), label)
    return list(labels.values())


def asset_key(source, trade):
    return (source.get("identity") or {}).get("security_key") or trade["asset"].casefold()


def owner_check(trades):
    by_code = defaultdict(list)
    for source, trade in trades:
        by_code[(source.get("owner_code") or "").upper()].append((source, trade))
    codes = [code for code in ("SP", "JT", "DC") if by_code.get(code)]
    if not codes:
        return None
    references = [item for code in codes for item in by_code[code]]
    findings = [f"{code} on {len(by_code[code])} {'row' if len(by_code[code]) == 1 else 'rows'}" for code in codes]
    labels = findings[0] if len(findings) == 1 else ", ".join(findings[:-1]) + " and " + findings[-1]
    unknown = len(by_code.get("", ()))
    return check(
        "Test whether the filing identifies an account owner other than the reporting member alone",
        f"The collected filings show {labels}." + (f" {unknown} {'row carries' if unknown == 1 else 'rows carry'} no owner code." if unknown else ""),
        "supported", (source["id"] for source, _ in references), "Counted the explicit owner codes from the original House rows.",
        ("SP denotes spouse, JT denotes joint ownership and DC denotes dependent child in the House disclosures. An omitted code leaves ownership unassigned here.",),
        [statement(source, source["owner_code"].upper(), source_excerpt(source)) for source, _ in references],
    )


def recurrence_check(trades, members):
    groups = defaultdict(dict)
    for source, trade in trades:
        groups[members[source["id"]], asset_key(source, trade)].setdefault(trade["date"], (source, trade))
    repeated = max(groups.values(), key=len, default={})
    if len(repeated) < 3:
        return None
    ordered = [repeated[day] for day in sorted(repeated)]
    first, last = ordered[0][1], ordered[-1][1]
    return check(
        "Test a one-time reported trade against repeated dated disclosures",
        f"{first['member']} reported {first['asset']} activity on {len(ordered)} distinct trade dates from "
        f"{first['date']} to {last['date']}. The collected rows establish activity on more than one date.",
        "supported", (source["id"] for source, _ in ordered), "Grouped the same reported member and security, then counted distinct explicit trade dates.",
        ("Repeated reported dates describe disclosure activity. They do not establish intent or a common explanation.",),
        [statement(source, trade["date"], trade[0]) for source, trade in ordered],
    )


def trade_checks(trades, public, known_corrections):
    checks = []
    amendments = [source for source, _ in trades if str(source.get("filing_status") or "").casefold() == "amended"
                  and source["id"] not in known_corrections]
    if amendments:
        checks.append(check(
            "Check the amendment against its original row",
            f"{len(amendments)} collected {'row carries' if len(amendments) == 1 else 'rows carry'} an amended status. "
            "The collected records did not identify a confirmed superseded row for comparison.",
            "unresolved", (source["id"] for source in amendments), "Inspected the filed amendment labels and looked for a matching original record.",
            ("A revised filing and a separate trade can share dates, assets and ranges.",),
        ))
    countable = [(source, trade) for source, trade in trades if (source.get("identity") or {}).get("usable_for_count") is not False]
    members = case_member_keys(trades)
    if owners := owner_check(countable):
        checks.append(owners)
    if recurrence := recurrence_check(countable, members):
        checks.append(recurrence)
    groups = defaultdict(list)
    for source, trade in countable:
        groups[members[source["id"]], asset_key(source, trade), trade["date"], trade["action"]].append((source, trade))
    repeated = next((group for group in groups.values() if len({(source.get("filing") or {}).get("filing_id")
                                                               for source, _ in group}) > 1), None)
    if repeated:
        _, same = repeated[0]
        checks.append(check(
            "Test whether repeated filings could describe the same trade",
            f"Separate filing IDs describe a {same['action']} of {same['asset']} by {same['member']} on {same['date']}. "
            "The collected rows lack a shared transaction identifier that would settle whether these represent the same trade.",
            "unresolved", (source["id"] for source, _ in repeated), "Matched reporting name, asset, action and event date across distinct filing IDs.",
            ("Matching fields are compatible with separate trades or a repeat disclosure.",),
            [statement(source, trade["date"], trade[0]) for source, trade in repeated],
        ))

    names = {}
    canonical = any((source.get("identity") or {}).get("member_key") for source, _ in countable)
    for source, trade in countable:
        names.setdefault(members[source["id"]], (source, trade))
    if len(names) > 1:
        examples = list(names.values())[:2]
        labels = member_labels(examples)
        finding = (f"{len(names)} {'reporting identities' if canonical else 'filed name and district combinations'} appear across "
                   f"the collected trade rows, including {' and '.join(labels)}.")
        checks.append(check(
            "Test whether only one reporting member appears in the rows",
            finding,
            "supported", (source["id"] for source, _ in names.values()),
            "Grouped transaction rows using reconciled member IDs where available and original reporting names otherwise.",
            ("A filing identifies its reporting member. The count does not settle ownership or coordination.",),
            [statement(source, trade["member"], trade[0]) for source, trade in examples],
        ))
    elif names:
        source, trade = next(iter(names.values()))
        checks.append(check(
            "Test the routine changes in holdings explanation",
            f"The {trade['member']} filing excerpts report dates and amount ranges. The collected trade rows do not include a complete position history or execution prices.",
            "unresolved", (item["id"] for item, _ in countable), "Checked which position and price fields the House transaction excerpts contain.",
            ("The available amounts are ranges. They cannot establish the change in a complete position or the result of a trade.",),
            [statement(source, trade["range"], trade[0])],
        ))

    if not public or not trades:
        return checks
    filings = {str(filing_id): source for source, _ in trades
               if (filing_id := (source.get("filing") or {}).get("filing_id"))}
    for source in public:
        match = next((key for key in record_keys(source) if key[0] in {"filing", "report"} and key[1] in filings), None)
        if match:
            identifier = match[1]
            quote = next((hit[0] for hit in RECORD_ID.finditer(source_excerpt(source))
                          if hit["value"].upper().rstrip("./") == identifier), source.get("title"))
            checks.append(check(
                "Check for a direct public reference to a House filing",
                f"The published account explicitly references House filing {identifier}.",
                "supported", [filings[identifier]["id"], source["id"]], "Matched a filing number by exact identifier.",
                ("The shared identifier links the report and the filing. It does not explain the trading decision.",),
                [statement(source, identifier, quote)],
            ))
            return checks
    example, trade = trades[0]
    checks.append(check(
        "Check for a documentary link between public context and the trades",
        f"Compared {len(public)} readable public {'record' if len(public) == 1 else 'records'} with the collected House rows. "
        f"None explicitly cites the filing for the examined {trade['asset']} activity or another collected filing by its number.",
        "unresolved", [example["id"], *(source["id"] for source in public)], "Searched source text for the exact House filing identifiers.",
        ("A temporal overlap or a named company does not resolve an explanation for the trading activity.",),
    ))
    return checks


def verify_case(topic, sources, narrative) -> dict:
    """Run comparisons against the collected evidence and return their actual outcomes."""
    from .thread_synthesis import source_spans

    history = reconcile_sources(sources)
    readable = readable_sources(sources)
    superseded = {identifier for correction in history["corrections"] for identifier in correction["superseded_sources"]}
    current = [source for source in readable if source["id"] not in superseded]
    spans = source_spans(topic, current)
    known_corrections = {identifier for correction in history["corrections"] for identifier in correction["sources"]}
    issues = identity_checks(readable, known_corrections)
    checks = [*history["contradictions"], *history["corrections"], *issues]
    if chronology := date_check(spans):
        checks.append(chronology)
    trades = [(source, match) for source in current if source.get("kind", "").casefold() == "house transaction"
              and (match := TRADE_ROW.match(source_excerpt(source)))]
    public = [source for source in current if source.get("kind", "").casefold() != "house transaction"
              and source.get("content_status") not in {"metadata_only", "structured_data"}]
    metadata = [source for source in current if source.get("content_status") == "metadata_only"]
    if metadata:
        checks.append(check(
            "Read the original company filing text",
            f"Verified filing details for {len(metadata)} company records. Their original document text was unavailable.",
            "unresolved", (source["id"] for source in metadata),
            "Confirmed issuer, accession and filing dates against the SEC submissions index.",
            ("These records support the filing details. Statements inside the original documents remain unchecked.",),
        ))
    if contract_timing := contract_date_check(trades, public):
        checks.append(contract_timing)
    checks.extend(trade_checks(trades, public, known_corrections))

    cited = {identifier for claim in narrative.get("claims", []) for identifier in claim.get("sources", [])}
    versions = defaultdict(list)
    for source in readable:
        if source.get("url") and source["id"] not in known_corrections:
            # Multiple transaction excerpts on one PDF are separate rows, not changed pages.
            event=source.get('event_reference') or {}
            filing=source.get('filing') or {}
            coordinate=event.get('event_id') or ((filing.get('filing_id'),filing.get('row')) if filing.get('row') else None)
            versions[source['url'],coordinate].append(source)
    for version in versions.values():
        if len({source_excerpt(source) for source in version}) < 2 or not any(source.get("snapshot_version") for source in version):
            continue
        checks.append(check(
            "Compare changed text at the same source URL",
            f"“{version[0]['title']}” has different captured excerpts at the same URL. Both excerpts remain available.",
            "unresolved", (source["id"] for source in version), "Compared current and prior snapshots of the same source URL.",
            ("Different excerpts can come from changes to the page or from a different passage in the same page.",),
        ))
    if not checks:
        reviewed = [source for source in readable if not cited or source["id"] in cited]
        documents = {urlsplit(source.get("url") or "").netloc for source in reviewed} - {""}
        checks.append(check(
            "Check independent support for the account",
            f"The cited account draws from {len(reviewed)} readable {'record' if len(reviewed) == 1 else 'records'} across "
            f"{len(documents)} {'publisher host' if len(documents) == 1 else 'publisher hosts'}. The excerpts lack a common record identifier or an explicitly dated sequence to cross-check.",
            "unresolved", (source["id"] for source in reviewed), "Compared document identifiers, publisher hosts and explicit dates in the collected evidence.",
            ("Different hosts can repeat the same original account. The count is a coverage measure.",),
        ))
    return {**history, "evidence_checks": checks, "identity_issues": issues}
