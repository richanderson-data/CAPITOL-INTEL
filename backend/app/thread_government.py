"""Historical bills and hearings from GovInfo's public search and original records."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from time import time
from xml.etree import ElementTree as ET
import json
import re

import httpx

from . import argus_public_search, argus_web
from .thread_company import valid_day
from .thread_identity import issuer_name

MODS = "{http://www.loc.gov/mods/v3}"
POLICY_TERMS = ("securities", "financial", "banking", "investment", "stock", "trading", "disclosure",
                "lobbying", "procurement", "contract", "technology", "cybersecurity", "artificial intelligence")


def government_excerpt(html, people, companies, title):
    parser = argus_web.Text()
    parser.feed(html)
    raw = " ".join(parser.parts)
    # Printed tables of contents are discovery aids, not substantive testimony.
    raw = re.sub(r"[^\n]*\.{4,}[^\n]*(?:\n|$)", " ", raw)
    text = " ".join(raw.split())[:240_000]
    title_words = argus_web.keywords(title)
    candidates = []
    for company in companies:
        pattern = r"\b" + r"\s+".join(re.escape(word) for word in company.split()) + r"\b"
        for match in list(re.finditer(pattern, text, re.I))[:20]:
            start = max(0, match.start() - 160)
            prior = text.rfind(". ", start, match.start())
            start = prior + 2 if prior >= 0 else start
            block = text[start:start + 1400]
            boundary = block.rfind(". ")
            if boundary > match.end() - start:
                block = block[:boundary + 1]
            score = len(argus_web.keywords(block) & title_words) + 2 * bool(re.search(r"\$\s*\d", block))
            candidates.append((score, -start, block))
    if candidates:
        return max(candidates)[2]
    return argus_web.page_excerpt(html, " ".join([*companies, *people]))


@lru_cache(maxsize=128)
def public_search(query, cache_window=0):
    body = dict(query=query, offset=0, pageSize=3, historical=False,
                facetToExpand="non_existing_facet", facets={}, filterOrder=[], sortBy="0")
    with httpx.Client(timeout=httpx.Timeout(12, connect=3), trust_env=False,
                      headers=argus_public_search.HEADERS) as client:
        with client.stream("POST", "https://www.govinfo.gov/wssearch/search", json=body) as response:
            response.raise_for_status()
            packet = json.loads(argus_public_search.bounded_read(response, 500_000))
    if not isinstance(packet, dict) or not isinstance(packet.get("resultSet"), list):
        raise ValueError("Unexpected government search response")
    return packet


@lru_cache(maxsize=256)
def metadata(package, cache_window=0):
    url = f"https://www.govinfo.gov/metadata/pkg/{package}/mods.xml"
    with httpx.Client(timeout=httpx.Timeout(8, connect=3), trust_env=False,
                      headers=argus_public_search.HEADERS) as client:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            data = argus_public_search.bounded_read(response, 1_000_000)
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("Unexpected XML declarations")
    return data


def person_key(name, sources, bioguide):
    normalized = " ".join(name.casefold().split())
    identifiers = {entity["id"] for source in sources for entity in source.get("entities", [])
                   if entity.get("kind") == "person" and " ".join(entity.get("name", "").casefold().split()) == normalized}
    return next(iter(identifiers)) if len(identifiers) == 1 else "bioguide:" + bioguide


def government_family(family, people, companies, start, end, known_sources):
    from .thread_context import matching_subject
    collection = "BILLS" if family == "legislation" else "CHRG"
    subject = people[0].split()[-1] if family == "legislation" and people else (companies or people or [""])[0]
    subject = argus_web.public_query(subject)
    coverage = dict(family=family, provider="GovInfo", query=subject, start=start, end=end,
                    retrieved=0, documents_read=0, status="no_match")
    if len(subject) < 3:
        coverage["status"] = "needs_named_subject"
        return [], coverage
    query = f'collection:{collection} AND "{subject}" AND publishdate:range({start},{end})'
    if family == "legislation" and companies:
        query += " AND (" + " OR ".join(f'"{term}"' for term in POLICY_TERMS) + ")"
        coverage["scope"] = "Named member's financial, market, procurement or technology legislation"
    coverage["query"] = query
    try:
        packet = public_search(query, int(time() // 600))
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
        coverage.update(status="unavailable", unavailable=["GovInfo search"])
        return [], coverage
    sources, errors = [], []
    coverage["total_matches"] = packet.get("iTotalCount")
    seen = set()
    for result in packet["resultSet"][:3]:
        fields = result.get("fieldMap", {})
        package = fields.get("packageid", "")
        pattern = (r"BILLS-(\d{3})(hr|s|hjres|sjres|hconres|sconres|hres|sres)(\d+)([a-z]{1,4})"
                   if collection == "BILLS" else r"CHRG-\d{3}[hs]hrg\d+")
        match = re.fullmatch(pattern, package) if isinstance(package, str) else None
        if not match or fields.get("collectionCode") != collection or package in seen:
            continue
        seen.add(package)
        url = f"https://www.govinfo.gov/content/pkg/{package}/html/{package}.htm"
        metadata_url = f"https://www.govinfo.gov/metadata/pkg/{package}/mods.xml"
        try:
            root = ET.fromstring(metadata(package, int(time() // 3600)))
            published = {node.text for node in root.findall(f".//{MODS}dateIssued") if valid_day(node.text)}
            if len(published) != 1:
                continue
            day = next(iter(published))
            if not start <= day <= end:
                continue
            identifier_text = " ".join(node.text or "" for node in root.findall(f".//{MODS}identifier"))
            if package not in identifier_text:
                continue
        except (httpx.HTTPError, OSError, ValueError, ET.ParseError, TypeError):
            errors.append("GovInfo metadata")
            continue
        title = fields.get("title") or package
        record = "govinfo:" + package
        entities = [{"id": record, "name": title, "kind": "legislation" if collection == "BILLS" else "document"}]
        relationships, role_statements = [], []
        for member in root.findall(f".//{MODS}congMember"):
            name = next((node.text for node in member.findall(f"{MODS}name") if node.get("type") == "authority-fnf"), None)
            role, bioguide = member.get("role", "").casefold(), member.get("bioGuideId", "")
            if (not name or name.casefold() not in {person.casefold() for person in people}
                    or role not in {"sponsor", "cosponsor"} or not re.fullmatch(r"[A-Z]\d{6}", bioguide)):
                continue
            identifier = person_key(name, known_sources, bioguide)
            entities.append({"id": identifier, "name": name, "kind": "person"})
            role_statements.append(f"GovInfo identifies {name} (Bioguide {bioguide}) as a {role} of {title}.")
            relationships.append({"from_id": identifier, "to_id": record, "type": role,
                                  "note": f"The original GovInfo metadata explicitly records the {role} role."})
        for committee in root.findall(f".//{MODS}congCommittee"):
            name = next((node.text for node in committee.findall(f"{MODS}name") if node.text), None)
            if not name:
                continue
            identifier = "committee:" + committee.get("chamber", "") + ":" + issuer_name(name)
            entities.append({"id": identifier, "name": name, "kind": "organization"})
            relationships.append({"from_id": identifier, "to_id": record, "type": "named-committee",
                                  "note": "GovInfo metadata names this committee for the document."})
        excerpt = ""
        try:
            resolved, html = argus_public_search.fetch_page(url)
            if resolved == url:
                excerpt = government_excerpt(html, people, companies, title)
        except (httpx.HTTPError, OSError, ValueError):
            errors.append("GovInfo document")
        body_matches = bool(excerpt and (role_statements or matching_subject(excerpt, people, companies)))
        if family == "legislation" and companies and not (
                matching_subject(excerpt, [], companies) or any(
                    re.search(r"\b" + re.escape(term) + r"\b", title + " " + excerpt, re.I) for term in POLICY_TERMS)):
            continue
        if not role_statements and not body_matches:
            continue
        if role_statements or relationships:
            description = " ".join(role_statements) or f"GovInfo records {title}, issued {day}."
            description += f" GovInfo lists {day} as the document's date issued."
            description += " " + " ".join(f"The metadata names {entity['name']} for this document."
                                          for entity in entities if entity["kind"] == "organization")
            sources.append(dict(title=f"{title} · government metadata", publisher="U.S. Government Publishing Office",
                kind="Filed public record", url=metadata_url, published=None, event_date=day,
                excerpt=description.strip(), content_status="structured_data", context_family=family,
                record_type="GovInfo metadata", record_id=package, observation_key=package + ":metadata",
                entities=list(entities), relationships=relationships, date_basis="GovInfo date issued"))
        if body_matches:
            mentions, body_entities = [], [entities[0]]
            for company in companies:
                if matching_subject(excerpt, [], [company]):
                    identifier = "issuer:" + issuer_name(company)
                    body_entities.append({"id": identifier, "name": company, "kind": "organization"})
                    mentions.append({"from_id": record, "to_id": identifier, "type": "document-mention",
                                     "note": "The cited document excerpt explicitly mentions this organization."})
            sources.append(dict(title=title, publisher="U.S. Government Publishing Office", kind="Official public page",
                url=url, published=None, event_date=day, excerpt=excerpt, content_status="document_read",
                context_family=family, metadata_url=metadata_url, record_type="GovInfo document", record_id=package,
                entities=body_entities, relationships=mentions, date_basis="GovInfo date issued"))
            coverage["documents_read"] += 1
        if coverage["documents_read"] == 2 or len(sources) >= 4:
            break
    coverage.update(retrieved=len(sources), status="retrieved" if coverage["documents_read"] else
                    "metadata_only" if sources else "unavailable" if errors else "no_match",
                    unavailable=sorted(set(errors)))
    return sources, coverage


def government_context(people, companies, start, end, known_sources):
    records, coverage = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(government_family, family, people, companies, start, end, known_sources)
                   for family in ("legislation", "committee")]
        for future in futures:
            sources, status = future.result()
            records.extend(sources)
            coverage.append(status)
    return {"sources": records, "coverage": coverage}
