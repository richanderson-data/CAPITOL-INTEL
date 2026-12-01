"""Collect named, dated context from dedicated public-record source families."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from html.parser import HTMLParser
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urlsplit
from xml.etree.ElementTree import ParseError
import re

import httpx

from . import argus_public_search as public_search, argus_web
from .thread_candidates import issuer_name

FAMILIES = {
    "legislation": ("site:congress.gov/bill", ("congress.gov",)),
    "committee": ("site:house.gov hearing", ("house.gov",)),
    "company": ("site:sec.gov/Archives/edgar", ("sec.gov",)),
    "announcements": ("investor relations announcement", ()),
    "news": ("reporting", ()),
    "corrections": ("correction amendment denial", ()),
}


def publication_metadata(html):
    class Metadata(HTMLParser):
        def __init__(self):
            super().__init__()
            self.published = set()
        def handle_starttag(self, tag, attributes):
            attributes = dict(attributes)
            key = (attributes.get("property") or attributes.get("name") or attributes.get("itemprop") or "").casefold()
            if tag == "meta" and key in {"article:published_time", "datepublished", "dcterms.issued", "citation_publication_date"}:
                self.published.add((attributes.get("content") or "")[:10].replace("/", "-"))
    parser = Metadata()
    parser.feed(html)
    parser.published.update(re.findall(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})', html))
    valid = set()
    for value in parser.published:
        try:
            valid.add(date.fromisoformat(value).isoformat())
        except ValueError:
            continue
    return next(iter(valid)) if len(valid) == 1 else None


def page_relationships(family, url, title, excerpt, people, companies):
    document_id = "document:" + url
    entities = [{"id": document_id, "name": title, "kind": "document"}]
    relationships = []
    if family == "legislation" and (bill := re.search(r"/bill/(\d+)[a-z-]*congress/([a-z-]+)/(\d+)", url)):
        identifier = "bill:" + ":".join(bill.groups())
        entities.append({"id": identifier, "name": f"{bill[2]} {bill[3]} · Congress {bill[1]}", "kind": "legislation"})
        relationships.append({"from_id": document_id, "to_id": identifier, "type": "legislation",
                              "note": "This Congress.gov document describes the identified bill."})
    for name in [*people, *companies]:
        if not matching_subject(excerpt, [name], []):
            continue
        identifier = "name:" + issuer_name(name)
        entities.append({"id": identifier, "name": name, "kind": "person" if name in people else "organization"})
        relationships.append({"from_id": document_id, "to_id": identifier, "type":
            {"committee": "committee-record", "announcements": "company-announcement", "company": "company-filing"}.get(family, "name-match"),
            "note": f"The document explicitly mentions {name}. The name match alone does not establish a further relationship."})
    return entities, relationships


def source_subjects(topic, sources):
    people = list(dict.fromkeys(s["reporting_member"] for s in sources if s.get("reporting_member")))
    companies = list(dict.fromkeys(s["company_hint"] for s in sources if s.get("company_hint")))
    dates = sorted(s["published"][:10] for s in sources if s.get("filing") and s.get("published"))
    return people[:2], companies[:2], dates


def matching_subject(text, people, companies):
    normalized = " ".join(re.findall(r"[a-z0-9]+", text.casefold()))
    names = [*people, *companies]
    return any(re.search(r"\b" + re.escape(" ".join(re.findall(r"[a-z0-9]+", name.casefold()))) + r"\b", normalized)
               for name in names if len(name) > 5)


def targeted_pages(family, topic, people, companies, year):
    suffix, hosts = FAMILIES[family]
    subject = companies[0] if companies and family in {"company", "announcements"} else " ".join([*people[:1], *companies[:1]])
    subject = subject or topic
    query = f'{argus_web.public_query(subject)[:110]} {year or ""} {suffix}'.strip()
    matches = []
    errors = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        searches = {engine.__name__: pool.submit(engine, query) for engine in (public_search.bing, public_search.duckduckgo)}
        for name, future in searches.items():
            try:
                matches.extend(future.result())
            except (httpx.HTTPError, OSError, ValueError, ParseError):
                errors.append(name)
    unique = {}
    for match in matches:
        host = urlsplit(match.url).hostname or ""
        if not hosts or any(host == allowed or host.endswith("." + allowed) for allowed in hosts):
            unique.setdefault(match.url, match)
    records = []
    for match in list(unique.values())[:3]:
        host = urlsplit(match.url).hostname or ""
        if hosts and not any(host == allowed or host.endswith("." + allowed) for allowed in hosts):
            continue
        try:
            resolved, html = public_search.fetch_page(match.url)
            resolved_host = urlsplit(resolved).hostname or ""
            if hosts and not any(resolved_host == allowed or resolved_host.endswith("." + allowed) for allowed in hosts):
                continue
            excerpt = argus_web.page_excerpt(html, subject)
        except (httpx.HTTPError, OSError, ValueError):
            errors.append(host)
            continue
        if not excerpt or not matching_subject(match.title + " " + excerpt, people, companies):
            continue
        if family == "legislation" and not re.search(r"/bill/\d+[a-z-]*congress/", resolved):
            continue
        if family == "committee" and not re.search(r"\b(?:committee|subcommittee|hearing|markup)\b", excerpt, re.I):
            continue
        if family == "company" and "/Archives/edgar/" not in urlsplit(resolved).path:
            continue
        if family == "announcements" and not re.search(r"\b(?:announce\w*|press release|launch\w*|earnings|quarterly results)\b", excerpt, re.I):
            continue
        if family == "news" and not re.search(r"<article\b|NewsArticle|article:published_time|name=[\"']author|/(?:news|article|story)/", html + " " + resolved, re.I):
            continue
        if family == "corrections" and not re.search(r"\b(?:correct\w*|amend\w*|retract\w*|denial|denied|disputed)\b", excerpt, re.I):
            continue
        kind = "Official public page" if hosts else "Public page"
        entities, relationships = page_relationships(family, resolved, match.title, excerpt, people, companies)
        records.append(dict(title=match.title, publisher=resolved_host, url=resolved, excerpt=excerpt,
                            kind=kind, published=publication_metadata(html), context_family=family,
                            entities=entities, relationships=relationships,
                            date_basis="Event dates require explicit text in this excerpt."))
        if len(records) == 2:
            break
    return records, dict(family=family, query=query, status="retrieved" if records else "unavailable" if errors else "no_match",
                         retrieved=len(records), unavailable=sorted(set(errors)))


def contract_awards(company, start, end):
    fields = ["Award ID", "Recipient Name", "Start Date", "Award Amount", "Awarding Agency", "Description",
              "generated_internal_id", "Recipient UEI"]
    payload = dict(filters={"recipient_search_text": [company], "award_type_codes": ["A", "B", "C", "D"],
                            "time_period": [{"start_date": start, "end_date": end}]},
                   fields=fields, sort="Start Date", order="desc", limit=5, page=1)
    with httpx.Client(timeout=httpx.Timeout(12, connect=4), trust_env=False, headers=public_search.HEADERS) as client:
        with client.stream("POST", "https://api.usaspending.gov/api/v2/search/spending_by_award/", json=payload) as response:
            response.raise_for_status()
            import json
            data = json.loads(public_search.bounded_read(response, 500_000))
    records = []
    for result in data.get("results", []):
        if issuer_name(result.get("Recipient Name") or "") != issuer_name(company):
            continue
        identifier = result.get("generated_internal_id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_\-]{1,180}", identifier):
            continue
        day = result.get("Start Date")
        try:
            parsed = date.fromisoformat(day)
            amount = Decimal(str(result["Award Amount"]))
            if not start <= parsed.isoformat() <= end or not amount.is_finite():
                continue
        except (ValueError, TypeError, KeyError, InvalidOperation):
            continue
        agency = result.get("Awarding Agency") or "the reported awarding agency"
        excerpt = (f"USAspending lists {result['Recipient Name']} as the recipient of contract ID {result['Award ID']} "
                   f"from {agency}, with a recorded performance start date of {day} and a reported award amount of ${amount:,.2f}. "
                   f"The recipient UEI is {result.get('Recipient UEI') or 'not provided'}. "
                   f"Performance start is a different field from an award announcement or payment date.")
        records.append(dict(title=f"{company} · federal contract ID {result['Award ID']}", publisher="USAspending.gov",
            url="https://www.usaspending.gov/award/" + quote(identifier, safe=""), excerpt=excerpt,
            kind="Filed public record", published=None, event_date=day, context_family="contract",
            entity_id=result.get("Recipient UEI"), record_id=identifier, record_type="contract",
            date_basis="Recorded contract performance start",
            entities=[{"id": "issuer:" + issuer_name(company), "name": result["Recipient Name"], "kind": "organization"},
                      {"id": "contract:" + identifier, "name": f"Contract {result['Award ID']}", "kind": "contract"}],
            relationships=[{"from_id": "issuer:" + issuer_name(company),
                            "to_id": "contract:" + identifier, "type": "contract",
                            "note": f"USAspending names this recipient on contract {result['Award ID']}."}]))
    return records


def collect_context(topic, sources, year=None):
    people, companies, dates = source_subjects(topic, sources)
    if not people and not companies:
        return {"sources": [], "coverage": [{"family": family, "status": "needs_named_subject", "retrieved": 0}
                                            for family in [*FAMILIES, "contract"]]}
    start = (date.fromisoformat(dates[0]) - timedelta(days=90)).isoformat() if dates else f"{year or date.today().year}-01-01"
    end = (date.fromisoformat(dates[-1]) + timedelta(days=90)).isoformat() if dates else f"{year or date.today().year}-12-31"
    records, coverage = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {family: pool.submit(targeted_pages, family, topic, people, companies, year)
                   for family in FAMILIES if family not in {"company", "legislation", "committee", "news"}}
        from .public_news import search_news
        news_query = companies[0] if companies else people[0] if people else topic
        news_future = pool.submit(search_news, news_query, start, end, limit=6)
        from .thread_government import government_context
        government_future = pool.submit(government_context, people, companies, start, end, sources)
        if companies:
            from .thread_company import company_context
            company_future = pool.submit(company_context, companies[0], start, end)
        for family, future in futures.items():
            try:
                found, status = future.result()
                records.extend(found)
                coverage.append(status)
            except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, ParseError):
                coverage.append(dict(family=family, status="unavailable", retrieved=0))
        if companies:
            company_result = company_future.result()
            records.extend(company_result["sources"])
            for item in company_result["coverage"]:
                previous = next((entry for entry in coverage if entry["family"] == item["family"]), None)
                if previous:
                    pages = previous["retrieved"]
                    previous.update({**item, "retrieved": item["retrieved"] + pages,
                                     "documents_read": item.get("documents_read", 0) + pages,
                                     "status": "retrieved" if pages else item["status"],
                                     "unavailable": sorted(set(previous.get("unavailable", []) + item.get("unavailable", [])))})
                else:
                    coverage.append(item)
        else:
            coverage.append(dict(family="company", status="needs_named_issuer", retrieved=0))
        government = government_future.result()
        records.extend(government["sources"])
        coverage.extend(government["coverage"])
        try:
            news = news_future.result()
            news_sources = [{**source, "context_family": "news"} for source in news["sources"]]
            records.extend(news_sources)
            read = sum(bool(source.get("excerpt")) and source["kind"] not in {"News headline", "Search result"} for source in news_sources)
            coverage.append(dict(family="news", status="retrieved" if read else "leads_only" if news_sources else "partial",
                                 retrieved=len(news_sources), documents_read=read, query=news_query, start=start, end=end,
                                 unavailable=news.get("unavailable", []), note=news.get("coverage_note")))
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
            coverage.append(dict(family="news", status="unavailable", retrieved=0, start=start, end=end))
    if companies:
        try:
            found = contract_awards(companies[0], start, end)
            records.extend(found)
            coverage.append(dict(family="contract", status="retrieved" if found else "no_exact_recipient_match",
                                 retrieved=len(found), query=companies[0], start=start, end=end))
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
            coverage.append(dict(family="contract", status="unavailable", retrieved=0, query=companies[0]))
    else:
        coverage.append(dict(family="contract", status="needs_named_issuer", retrieved=0))
    return {"sources": records, "coverage": coverage}
