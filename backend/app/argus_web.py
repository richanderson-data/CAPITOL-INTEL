"""Bounded, read-only public research for ARGUS."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import re
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx

from . import argus_public_search as public_search


MAX_BYTES = 450_000
MAX_SOURCES = 6
NEWS_WORDS = re.compile(r"\b(?:latest|recent(?:ly)?|today|this (?:week|month|year)|news|current|as of)\b", re.I)
RULE_WORDS = re.compile(r"\b(?:federal|regulat\w*|rule\w*|policy|legislat\w*|statute|agency|congress\w*|sec|fdic)\b", re.I)
STOP_WORDS = set("about and are can did does from how into its should that the their this what when where who why with would latest explain please research".split())
STOP_WORDS.update("summarize summarise summary summarizing summarising give tell show find using cite citing sources source original recent recently me us provide describe".split())
NAMED_TOPICS = (
    r"\bstock act\b|\bstop trading on congressional knowledge\b",
    r"\bpalantir\b|\bpltr\b",
    r"\bexchange.traded funds?\b|\betfs?\b",
    r"\bindependent expenditures?\b|\bsuper[ -]?pacs?\b",
)
PRIMARY_PAGES = (
    (r"\bstock act\b.{0,65}\b(?:disclos\w*|report\w*|require\w*|deadline\w*)\b|financial disclos\w*|periodic transaction report|\bptrs?\b",
     "House financial disclosure and transaction reporting", "House Committee on Ethics",
     "https://ethics.house.gov/financial-disclosure/", None, r"disclose transactions over", "Official reference"),
    (r"\bstock act\b|\bcongress\w*\b.{0,40}\b(?:trade|trading|disclosure|filing)\w*\b", "STOCK Act (Public Law 112–105)", "U.S. Government Publishing Office",
     "https://www.govinfo.gov/content/pkg/PLAW-112publ105/html/PLAW-112publ105.htm", "2012-04-04", r"not later than 30 days after receiving notification", "Official reference"),
    (r"independent expenditure|super[ -]?pac", "Making independent expenditures", "Federal Election Commission",
     "https://www.fec.gov/help-candidates-and-committees/making-independent-expenditures/", None, r"an independent expenditure is", "Official reference"),
    (r"\betfs?\b|exchange.traded funds?", "Exchange-Traded Fund (ETF)", "SEC Investor.gov",
     "https://www.investor.gov/introduction-investing/investing-basics/glossary/exchange-traded-fund-etf", None,
     r"An ETF is an exchange.traded investment product", "Official reference"),
    (r"\b(?:palantir|pltr)\b", "About Palantir", "Palantir Technologies",
     "https://www.palantir.com/about", None, r"products for human.driven analysis", "Company description"),
    (r"\b(?:bank failures?|failed banks?)\b", "Failed Bank List", "Federal Deposit Insurance Corporation",
     "https://www.fdic.gov/bank-failures/failed-bank-list", None, r"this list includes banks", "Official reference"),
)


@dataclass(frozen=True)
class Source:
    title: str
    publisher: str
    url: str
    excerpt: str
    kind: str
    published: str | None = None


class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav", "header", "footer", "noscript"}:
            self.skip.append(tag)

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()
        if tag in {"p", "li", "br", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def clean_text(value: str, limit: int) -> str:
    return re.sub(r"\s+", " ", value).strip()[:limit]


def keywords(value: str) -> set[str]:
    return {word for word in re.findall(r"[^\W_]+", value.casefold()) if len(word) >= 3 and word not in STOP_WORDS}


def public_query(value: str) -> str:
    """Send search keywords, without links, emails, or long numeric identifiers."""
    value = re.sub(r"(?:https?://|www\.)\S+|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", " ", value, flags=re.I)
    value = re.sub(r"\b(?:\d[\s.-]?){7,}\d\b", " ", value)
    return clean_text(re.sub(r"[^\w\s'-]", " ", value), 150)


def get_public(url: str, params=None) -> bytes:
    # Only the provider functions below set the destination. Redirects are disabled.
    with httpx.Client(timeout=httpx.Timeout(5, connect=3), follow_redirects=False, trust_env=False,
                      headers={"User-Agent": "CapitolIntel/0.4 (local public-records research)"}) as client:
        with client.stream("GET", url, params=params) as response:
            response.raise_for_status()
            content = bytearray()
            for chunk in response.iter_bytes():
                content.extend(chunk)
                if len(content) > MAX_BYTES:
                    raise ValueError("Source response exceeds the research limit")
    return bytes(content)


def https_host(url: str, allowed: set[str]) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc in allowed


def federal_register(query: str, *, after: str | None = None, before: str | None = None) -> list[Source]:
    params = {
        "conditions[term]": query, "per_page": 12 if after else 5, "order": "relevance",
        "fields[]": ["title", "publication_date", "abstract", "html_url", "type", "agencies"],
    }
    if after and before:
        params.update({"conditions[publication_date][gte]": after, "conditions[publication_date][lt]": before})
    payload = json.loads(get_public("https://www.federalregister.gov/api/v1/documents.json", params))
    sources = []
    for item in payload.get("results", []):
        url = item.get("html_url") or ""
        abstract = clean_text(item.get("abstract") or "", 1150)
        if abstract and https_host(url, {"www.federalregister.gov", "federalregister.gov"}):
            agency = ", ".join(item["name"] for item in item.get("agencies", []) if item.get("name"))
            sources.append(Source(item["title"], agency or "Federal Register", url, abstract,
                                  item.get("type") or "Federal document", item.get("publication_date")))
    return sources


def wikipedia(query: str) -> list[Source]:
    payload = json.loads(get_public("https://en.wikipedia.org/w/api.php", {
        "action": "query", "generator": "search", "gsrsearch": query, "gsrnamespace": 0, "gsrlimit": 4,
        "prop": "extracts|pageprops", "exintro": 1, "explaintext": 1, "exchars": 1050,
        "exlimit": "max", "format": "json", "formatversion": 2,
    }))
    pages = sorted(payload.get("query", {}).get("pages", []), key=lambda page: page.get("index", 100))
    return [Source(page["title"], "Wikipedia", "https://en.wikipedia.org/wiki/" + quote(page["title"].replace(" ", "_"), safe=""),
                   clean_text(page["extract"], 1050), "Background") for page in pages
            if page.get("extract") and "disambiguation" not in page.get("pageprops", {})]


def news_headlines(query: str, limit: int = 5) -> list[Source]:
    payload = ElementTree.fromstring(get_public("https://news.google.com/rss/search", {
        "q": query, "hl": "en-US", "gl": "US", "ceid": "US:en",
    }))
    sources = []
    for item in payload.findall("./channel/item")[:limit]:
        url, title = item.findtext("link", ""), item.findtext("title", "")
        if not title or not https_host(url, {"news.google.com"}):
            continue
        published = item.findtext("pubDate")
        published = parsedate_to_datetime(published).date().isoformat() if published else None
        sources.append(Source(title, item.findtext("source", "News publisher"), url, "", "News headline", published))
    return sources


def official_reference(query: str) -> list[Source]:
    for pattern, title, publisher, url, published, focus, kind in PRIMARY_PAGES:
        if not re.search(pattern, query, re.I):
            continue
        parser = Text()
        parser.feed(get_public(url).decode("utf-8", errors="replace"))
        plain = clean_text(" ".join(parser.parts), MAX_BYTES)
        anchor = re.search(focus, plain, re.I)
        if anchor:
            excerpt = plain[max(0, anchor.start() - 240):anchor.start() + 1550]
        else:
            query_words = keywords(query)
            sections = [plain[start:start + 1250] for start in range(0, len(plain), 850)]
            excerpt = max(sections, key=lambda value: len(query_words & keywords(value)), default="")
        if excerpt:
            return [Source(title, publisher, url, excerpt, kind, published)]
    return []


def page_excerpt(html: str, query: str) -> str:
    parser = Text()
    parser.feed(html)
    text = clean_text(" ".join(parser.parts), 180_000)
    if len(text) < 120:
        return ""
    if len(text) < 2700 and re.search(r"captcha|enable javascript|verify (?:that )?you are human|access denied", text, re.I):
        return ""
    words = keywords(query)
    windows = (text[offset:offset + 1400] for offset in range(0, len(text), 600))
    content = max(windows, key=lambda block: len(keywords(block) & words), default="")
    return content if words & keywords(content) else ""


def discover_public(query: str) -> list[Source]:
    errors = 0
    discovered = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(provider, query) for provider in (public_search.duckduckgo, public_search.bing)]
        for request in pending:
            try:
                for match in request.result():
                    discovered.setdefault(match.url, match)
            except (httpx.HTTPError, ValueError, ElementTree.ParseError):
                errors += 1
    if errors == len(pending):
        raise ValueError("Public search is unavailable")

    words = keywords(query)
    matches = sorted(discovered.values(), key=lambda match: (len(words & keywords(match.title)),
                                                              len(words & keywords(match.snippet))), reverse=True)
    candidates = []
    seen_hosts = set()
    for match in matches:
        host = urlsplit(match.url).hostname
        if re.search(r"\b(?:log in|sign in|client login|online banking)\b", match.title, re.I):
            continue
        if host in seen_hosts or not words & keywords(match.title + " " + match.snippet):
            continue
        candidates.append(match)
        seen_hosts.add(host)
        if len(candidates) == 4:
            break

    def inspect(match):
        source_url, content = match.url, ""
        try:
            resolved, html = public_search.fetch_page(match.url)
            if excerpt := page_excerpt(html, query):
                source_url, content = resolved, excerpt
        except (httpx.HTTPError, OSError, ValueError):
            pass
        if content:
            publisher = urlsplit(source_url).hostname.removeprefix("www.")
            kind = "Official public page" if publisher.endswith(".gov") else "Public page"
            return Source(match.title, publisher, source_url, content, kind)
        return Source(match.title, urlsplit(source_url).hostname.removeprefix("www."), source_url,
                      match.snippet, "Search result")

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(inspect, candidates))


def publisher_news(query: str) -> list[Source]:
    from .public_news import search_news
    years = [int(value) for value in re.findall(r"\b20\d{2}\b", query)]
    window = {"start": f"{min(years)}-01-01", "end": f"{max(years)}-12-31"} if years else {}
    result = search_news(query, limit=4, **window)
    return [Source(**{key: source.get(key) for key in ("title", "publisher", "url", "excerpt", "kind", "published")})
            for source in result["sources"]]


def search(query: str, *, recent: bool) -> dict:
    providers = {"Official references": official_reference, "Wikipedia": wikipedia, "Public web search": discover_public}
    providers["Public news service"] = publisher_news
    if RULE_WORDS.search(query):
        providers["Federal Register"] = federal_register
    if recent:
        providers["Google News"] = news_headlines
    results, unavailable = [], []
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        requests = {name: pool.submit(provider, query) for name, provider in providers.items()}
        for name, request in requests.items():
            try:
                results.extend(request.result())
            except (httpx.HTTPError, ValueError, TypeError, KeyError, ElementTree.ParseError):
                unavailable.append(name)

    query_words = keywords(query)
    topics = [pattern for pattern in NAMED_TOPICS if re.search(pattern, query, re.I)]

    def relevance(source: Source):
        return 2 * len(query_words & keywords(source.title)) + len(query_words & keywords(source.excerpt))

    def related(source: Source) -> bool:
        content = source.title + " " + source.excerpt
        matches = query_words & keywords(content)
        return len(matches) >= min(2, len(query_words)) and (not topics or any(re.search(pattern, content, re.I) for pattern in topics))

    primary = {"Official reference", "Company description", "Official public page"}
    priority = {"Official reference": 3, "Company description": 3, "Official public page": 2,
                "Background": 1, "Public page": 1, "Search result": -1}
    ranked = sorted(results, key=lambda source: (priority.get(source.kind, 0), relevance(source)), reverse=True)
    selected: list[Source] = []
    for source in ranked:
        if not related(source):
            continue
        if (source.kind not in primary and relevance(source) < 2 and len(query_words) > 1) or not relevance(source):
            continue
        if any(item.url == source.url for item in selected):
            continue
        if sum(item.publisher == source.publisher for item in selected) < 2:
            selected.append(source)
        if len(selected) == MAX_SOURCES - int(recent):
            break
    if recent and not any(item.kind == "News headline" for item in selected):
        headline = next((item for item in ranked if item.kind == "News headline" and relevance(item) and related(item)), None)
        if headline:
            selected.append(headline)
    return {
        "query": query, "sources": [{"id": i, **asdict(source)} for i, source in enumerate(selected, 1)],
        "unavailable": unavailable, "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
