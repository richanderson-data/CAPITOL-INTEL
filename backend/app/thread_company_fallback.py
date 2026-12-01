"""Verify public financial data and independently published issuer releases."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re

import httpx

from . import argus_public_search, argus_web
from .thread_company import FINANCIAL_CONCEPTS, company_key, read_json, valid_day
from .thread_identity import issuer_name


def financial_context(company, cik, filings):
    coverage = dict(family="financials", status="no_match", retrieved=0, documents_read=0,
                    provider="SEC Company Facts", query=company)
    eligible = [source for source in filings if source.get("form", "").removesuffix("/A") in {"10-K", "10-Q", "20-F", "40-F"}]
    if not eligible:
        return {"sources": [], "coverage": coverage}
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    try:
        packet = read_json(url)
        if str(packet.get("cik", "")).zfill(10) != cik or company_key(packet.get("entityName")) != company_key(company):
            coverage["status"] = "issuer_mismatch"
            return {"sources": [], "coverage": coverage}
        gaap = packet.get("facts", {}).get("us-gaap", {})
        sources = []
        for filing in eligible[:2]:
            metrics = []
            for label, concepts in FINANCIAL_CONCEPTS.items():
                for concept in concepts:
                    observations = {}
                    for item in gaap.get(concept, {}).get("units", {}).get("USD", []):
                        if (item.get("accn") != filing["record_id"] or item.get("filed") != filing["published"]
                                or item.get("end") != filing.get("report_period") or item.get("form") != filing["form"]
                                or not valid_day(item.get("start")) or not valid_day(item.get("end"))):
                            continue
                        duration = (date.fromisoformat(item["end"]) - date.fromisoformat(item["start"])).days
                        try:
                            value = Decimal(str(item["val"]))
                        except (KeyError, InvalidOperation):
                            continue
                        if not value.is_finite() or not 50 <= duration <= 380:
                            continue
                        key = duration, item["start"], item["end"]
                        observations.setdefault(key, {})[value] = item
                    if not observations:
                        continue
                    key = max(observations) if filing["form"].removesuffix("/A") in {"10-K", "20-F", "40-F"} else min(observations)
                    values = observations[key]
                    # Multiple values for the same context need reconciliation, not an arbitrary pick.
                    if len(values) != 1:
                        break
                    value, item = next(iter(values.items()))
                    metrics.append(dict(label=label, concept=concept, value=format(value, "f"), unit="USD",
                        start=item["start"], end=item["end"], accession=item["accn"], filed=item["filed"],
                        fiscal_year=item.get("fy"), fiscal_period=item.get("fp")))
                    break
            if not metrics:
                continue
            excerpt = f"On {filing['published']}, {company} filed {filing['form']} under SEC accession {filing['record_id']}. "
            excerpt += " ".join(f"For {metric['start']} through {metric['end']}, the SEC financial-facts record reports "
                                f"{metric['label']} of ${Decimal(metric['value']):,.2f} USD."
                                for metric in metrics)
            entity, document = "issuer:" + issuer_name(company), "sec-filing:" + filing["record_id"]
            sources.append(dict(title=f"{company} · reported financials filed {filing['published']}",
                publisher="SEC Company Facts", kind="Filed public record", url=url + "#" + filing["record_id"],
                document_url=filing["document_url"], published=filing["published"], publication_date=filing["published"],
                event_date=filing["published"], date_basis="SEC filing date", report_period=filing["report_period"],
                excerpt=excerpt, company_hint=company, cik=cik, context_family="financials", metrics=metrics,
                content_status="structured_data", observation_key=filing["record_id"],
                record_type="SEC financial data", record_id=filing["record_id"],
                entities=[{"id": entity, "name": company, "kind": "organization"},
                          {"id": document, "name": f"{filing['form']} · {filing['published']}", "kind": "document"}],
                relationships=[{"from_id": entity, "to_id": document, "type": "reports-financials",
                                "note": "Financial facts match this issuer, accession, form, filing date and reporting-period end."}]))
        coverage.update(status="structured_data" if sources else "no_match", retrieved=len(sources))
        return {"sources": sources, "coverage": coverage}
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
        coverage.update(status="unavailable", unavailable=["SEC Company Facts"])
        return {"sources": [], "coverage": coverage}


def issuer_releases(company, cik, financials, filings):
    # The issuer's own public archive is an alternative publication, not an SEC document proxy.
    if cik != "0000789019" or company_key(company) != company_key("Microsoft Corporation"):
        return []
    current_reports = {source["published"]: source for source in filings
                       if source.get("form", "").removesuffix("/A") == "8-K"}
    urls, sources = set(), []
    for financial in financials[:2]:
        report = current_reports.get(financial["published"])
        metric = next((item for item in financial["metrics"] if isinstance(item.get("fiscal_year"), int)
                       and item.get("fiscal_period") in {"Q1", "Q2", "Q3", "FY"}), None)
        if not report or not metric or not 2000 <= metric["fiscal_year"] <= date.today().year + 1:
            continue
        quarter = "Q4" if metric["fiscal_period"] == "FY" else metric["fiscal_period"]
        url = f"https://www.microsoft.com/en-us/Investor/earnings/FY-{metric['fiscal_year']}-{quarter}/press-release-webcast"
        if url in urls:
            continue
        urls.add(url)
        try:
            resolved, html = argus_public_search.fetch_page(url)
            if resolved.casefold() != url.casefold():
                continue
            main = re.search(r"<main\b[^>]*>(.*?)</main\s*>", html, re.S | re.I)
            parser = argus_web.Text()
            parser.feed(main[1] if main else html)
            text = re.sub(r"[^\S\n]+", " ", " ".join(parser.parts))
            dateline = re.search(r"REDMOND,\s*Wash\.?\s*[—–-]\s*([A-Z][a-z]+ \d{1,2}, \d{4})\s*[—–-]\s*Microsoft Corp\.?", text)
            if not dateline or datetime.strptime(dateline[1], "%B %d, %Y").date().isoformat() != report["published"]:
                continue
            period = datetime.strptime(financial["report_period"], "%Y-%m-%d").strftime("%B %d, %Y").replace(" 0", " ")
            excerpt = text[dateline.start():dateline.start() + 1400]
            if period not in excerpt or "quarter ended" not in excerpt:
                continue
            # Keep complete source sentences instead of cutting a financial number mid-sentence.
            boundary = max(excerpt.rfind(". "), excerpt.rfind('.” '), excerpt.rfind("\n"))
            if boundary <= 300:
                continue
            excerpt = " ".join(excerpt[:boundary + 1].split())
            entity, document = "issuer:" + issuer_name(company), "issuer-release:" + url
            sources.append(dict(title=f"{company} · earnings release {report['published']}",
                publisher="Microsoft Investor Relations", kind="Official public page", url=resolved,
                published=report["published"], publication_date=report["published"], report_period=financial["report_period"],
                excerpt=excerpt, content_status="document_read", context_family="announcements", company_hint=company,
                related_accession=report["record_id"], date_basis="Issuer release publication date",
                entities=[{"id": entity, "name": company, "kind": "organization"},
                          {"id": document, "name": f"Earnings release · {report['published']}", "kind": "document"},
                          {"id": "sec-filing:" + report["record_id"], "name": f"8-K · {report['published']}", "kind": "document"}],
                relationships=[{"from_id": entity, "to_id": document, "type": "company-announcement",
                                "note": "The issuer independently publishes this dated earnings release."},
                               {"from_id": document, "to_id": "sec-filing:" + report["record_id"], "type": "same-date-filing",
                                "note": "The release and current report match by issuer, filing/publication date and reporting period context."}]))
        except (httpx.HTTPError, OSError, ValueError, TypeError):
            continue
    return sources
