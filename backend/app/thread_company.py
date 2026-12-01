"""Bounded SEC issuer discovery and dated submissions, independent of web search."""
from datetime import date
from functools import lru_cache
from time import time
import json
import re

import httpx

from . import argus_public_search, argus_web
from .thread_identity import issuer_name

FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A", "8-K", "8-K/A", "6-K"}
FINANCIAL_CONCEPTS = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"),
    "net income": ("NetIncomeLoss", "ProfitLoss"),
}


def company_key(name):
    return issuer_name(name.replace("&", " and ")) if isinstance(name, str) else ""


@lru_cache(maxsize=128)
def sec_json(url, parameters=(), cache_window=0):
    # Callers construct the three fixed public SEC endpoints below.
    with httpx.Client(timeout=httpx.Timeout(10, connect=3), trust_env=False,
                      headers=argus_public_search.HEADERS) as client:
        with client.stream("GET", url, params=dict(parameters)) as response:
            response.raise_for_status()
            facts = url.startswith("https://data.sec.gov/api/xbrl/companyfacts/CIK")
            packet = json.loads(argus_public_search.bounded_read(response, 8_000_000 if facts else 2_000_000))
    if not isinstance(packet, dict):
        raise ValueError("Unexpected SEC response")
    if facts:
        # Cache only the required concepts, keeping multi-megabyte source packets transient.
        gaap = packet.get("facts", {}).get("us-gaap", {})
        packet = {"cik": packet.get("cik"), "entityName": packet.get("entityName"),
                  "facts": {"us-gaap": {key: gaap[key] for values in FINANCIAL_CONCEPTS.values()
                                        for key in values if key in gaap}}}
    return packet


def read_json(url, parameters=()):
    return sec_json(url, tuple(sorted(parameters)), int(time() // 600))


def resolve_issuer(company, start, end):
    params = (("q", '"' + argus_web.public_query(company) + '"'), ("dateRange", "custom"),
              ("startdt", start), ("enddt", end), ("forms", "10-K,10-Q,8-K,20-F,40-F,6-K"))
    search = read_json("https://efts.sec.gov/LATEST/search-index", params)
    if search.get("timed_out") or search.get("_shards", {}).get("failed", 0):
        raise ValueError("SEC search was incomplete")
    identifiers = set()
    for hit in search.get("hits", {}).get("hits", []):
        entry = hit.get("_source", {})
        for label in entry.get("display_names", []):
            match = re.fullmatch(r"(.+?)\s+(?:\([^()]*\)\s+)?\(CIK (\d{10})\)", label.strip())
            if match and company_key(match[1]) == company_key(company) and match[2] in entry.get("ciks", []):
                identifiers.add(match[2])
    if len(identifiers) != 1:
        return None, "ambiguous_issuer" if identifiers else "no_match"
    cik = next(iter(identifiers))
    submissions = read_json(f"https://data.sec.gov/submissions/CIK{cik}.json")
    if str(submissions.get("cik", "")).zfill(10) != cik or company_key(submissions.get("name", "")) != company_key(company):
        return None, "issuer_mismatch"
    return submissions, "matched"


def filing_rows(columns):
    keys = ("accessionNumber", "filingDate", "reportDate", "form", "primaryDocument", "items")
    required = ("accessionNumber", "filingDate", "form", "primaryDocument")
    if not isinstance(columns, dict) or not all(isinstance(columns.get(key), list) for key in required):
        return []
    count = len(columns["accessionNumber"])
    if any(len(columns[key]) != count for key in required):
        return []
    return [{key: columns[key][i] if isinstance(columns.get(key), list) and i < len(columns[key]) else ""
             for key in keys} for i in range(count)]


def valid_day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return None


def company_context(company, start, end):
    coverage = {family: dict(family=family, status="no_match", retrieved=0, start=start, end=end,
                            query=company, provider="SEC EDGAR") for family in ("company", "announcements")}
    try:
        issuer, status = resolve_issuer(company, start, end)
        if issuer is None:
            for item in coverage.values():
                item["status"] = status
            return {"sources": [], "coverage": list(coverage.values())}
        cik = str(issuer["cik"]).zfill(10)
        current_index = f"https://data.sec.gov/submissions/CIK{cik}.json"
        rows = [{**row, "index_url": current_index}
                for row in filing_rows(issuer.get("filings", {}).get("recent", {}))]
        files = [item for item in issuer.get("filings", {}).get("files", [])
                 if (valid_day(item.get("filingFrom")) and valid_day(item.get("filingTo"))
                     and item["filingFrom"] <= end and item["filingTo"] >= start)]
        incomplete = len(files) > 2
        for historical in files[:2]:
            name = historical.get("name", "")
            if not re.fullmatch(r"CIK" + cik + r"-submissions-\d{3}\.json", name):
                incomplete = True
                continue
            try:
                index_url = "https://data.sec.gov/submissions/" + name
                rows.extend({**row, "index_url": index_url} for row in filing_rows(read_json(index_url)))
            except (httpx.HTTPError, OSError, ValueError, TypeError):
                incomplete = True
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
        for item in coverage.values():
            item.update(status="unavailable", unavailable=["SEC EDGAR"])
        return {"sources": [], "coverage": list(coverage.values())}

    unique = {}
    for row in rows:
        if (not all(isinstance(row.get(key), str) for key in ("form", "filingDate", "accessionNumber", "primaryDocument"))
                or row["form"] not in FORMS or not valid_day(row["filingDate"]) or not start <= row["filingDate"] <= end
                or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", row["accessionNumber"])
                or not re.fullmatch(r"[\w.-]+\.(?:htm|html|txt)", row["primaryDocument"], re.I)):
            continue
        unique.setdefault(row["accessionNumber"], row)
    grouped = {"company": [], "announcements": []}
    for row in sorted(unique.values(), key=lambda r: (r["filingDate"], r["accessionNumber"]), reverse=True):
        family = "announcements" if row["form"].removesuffix("/A") in {"8-K", "6-K"} else "company"
        grouped[family].append(row)
    sources = []
    document_reads = 0
    documents_blocked = False
    for family in ("announcements", "company"):
        entries = grouped[family]
        full_text = 0
        for row in entries[:2]:
            accession = row["accessionNumber"]
            document = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{row['primaryDocument']}"
            index_url = row["index_url"]
            quote = ""
            if document_reads < 2 and not documents_blocked:
                document_reads += 1
                try:
                    resolved, html = argus_public_search.fetch_page(document)
                    if resolved == document:
                        quote = argus_web.page_excerpt(html, company)
                except httpx.HTTPStatusError as error:
                    documents_blocked = error.response.status_code in {403, 429}
                except (httpx.HTTPError, OSError, ValueError):
                    pass
            full_text += bool(quote)
            period = row.get("reportDate") if valid_day(row.get("reportDate")) else None
            excerpt = (f"The SEC submissions index records {issuer['name']} (CIK {cik}) filing Form {row['form']} "
                       f"on {row['filingDate']}, accession {accession}. "
                       + (f"Its reported period is {period}. " if period else "")
                       + (f"The recorded item codes are {row['items']}. " if row.get("items") else "")
                       + (f"Document excerpt: {quote}" if quote else "Only the filing metadata was retrieved; the document text was not read."))
            entity = "issuer:" + issuer_name(company)
            record = "sec-filing:" + accession
            sources.append(dict(title=f"{company} · {row['form']} filed {row['filingDate']}",
                publisher="SEC EDGAR", kind="Filed public record", url=index_url + "#" + accession,
                document_url=document, published=row["filingDate"], publication_date=row["filingDate"],
                report_period=period, date_basis="SEC filing date", excerpt=excerpt,
                context_family=family, observation_key=accession, record_type="SEC filing", record_id=accession,
                content_status="document_read" if quote else "metadata_only", company_hint=company,
                form=row["form"], cik=cik, amended=row["form"].endswith("/A"),
                entities=[{"id": entity, "name": company, "kind": "organization"},
                          {"id": record, "name": f"Form {row['form']} · {row['filingDate']}", "kind": "document"}],
                relationships=[{"from_id": entity, "to_id": record, "type": "company-filing",
                                "note": f"SEC CIK {cik} filed this {row['form']} under accession {accession}."}]))
        coverage[family].update(status=("metadata_only" if entries and not full_text else "retrieved" if entries
                                       else "partial" if incomplete else "no_match"),
                                retrieved=min(2, len(entries)), documents_read=full_text,
                                available=len(entries), selection="Latest two filings in the specified window",
                                incomplete=incomplete, cik=cik)
    from .thread_company_fallback import financial_context, issuer_releases
    financial = financial_context(company, cik, sources)
    sources.extend(financial["sources"])
    coverage["financials"] = financial["coverage"]
    releases = issuer_releases(company, cik, financial["sources"], sources)
    if releases:
        sources.extend(releases)
        updates = coverage["announcements"]
        updates.update(status="retrieved", retrieved=updates["retrieved"] + len(releases),
                       documents_read=updates["documents_read"] + len(releases))
    return {"sources": sources, "coverage": list(coverage.values())}
