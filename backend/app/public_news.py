"""Search public publisher feeds and retain attributed, readable article evidence."""

from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
from threading import Lock
from time import monotonic
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from fastapi import APIRouter, HTTPException, Query
import httpx

from . import argus_public_search as public_search, argus_web

router = APIRouter(prefix="/api/news", tags=["Public news"])
GOOGLE_FEED = "https://news.google.com/rss/search"
MAX_ITEMS = 90
EXCERPT_WORDS = 25
PROVIDER_WINDOW = "Publisher feeds contain recent selections. Indexed search results are partial."
ACCESS_PATH = re.compile(r"/(?:login|signin|sign-in|subscribe|register|membership|account)(?:/|$)", re.I)
ACCESS_PAGE = re.compile(r"(?:captcha|verify (?:that )?you are human|subscribe to (?:continue|read)|"
                         r"sign in to (?:continue|read)|access denied)", re.I)
NONFREE = re.compile(r'''["']isAccessibleForFree["']\s*:\s*(?:["']false["']|false\b)''', re.I)
TRACKING = {"ref", "cmpid", "fbclid", "gclid", "ocid", "guccounter"}
STOP_TERMS = argus_web.STOP_WORDS | {"by", "for", "in", "is", "of", "on", "to", "up", "an", "as", "at", "be", "it", "or", "so", "us",
                                        "news", "report", "reports", "story", "stories", "coverage", "breaking", "recent", "update", "updates",
                                        "corp", "corporation", "inc", "incorporated", "company", "ltd", "limited", "plc"}
PUBLISHED_META = {"article:published_time", "datepublished", "dcterms.issued", "citation_publication_date", "pubdate"}
HIDDEN_ARTICLE_REGIONS = {"header", "nav", "aside", "footer", "script", "style", "noscript"}


@dataclass(frozen=True)
class Provider:
    id: str
    publisher: str
    feed: str
    article_hosts: tuple[str, ...]
    primary: bool = False


PROVIDERS = (
    Provider("bbc_business", "BBC News", "https://feeds.bbci.co.uk/news/business/rss.xml", ("bbc.co.uk", "bbc.com")),
    Provider("cnbc_top", "CNBC", "https://www.cnbc.com/id/10001147/device/rss/rss.html", ("cnbc.com",)),
    Provider("npr_business", "NPR", "https://feeds.npr.org/1006/rss.xml", ("npr.org",)),
    Provider("fed_releases", "Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", ("federalreserve.gov",), True),
    Provider("apple_newsroom", "Apple Newsroom", "https://www.apple.com/newsroom/rss-feed.rss", ("apple.com",), True),
)


@dataclass(frozen=True)
class FeedItem:
    provider_id: str
    title: str
    publisher: str
    url: str
    description: str
    published: str | None
    updated: str | None = None


class TTLCache:
    def __init__(self, maximum):
        self.maximum = maximum
        self.entries = OrderedDict()
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            if item := self.entries.get(key):
                if item[0] > monotonic():
                    self.entries.move_to_end(key)
                    return item[1]
                del self.entries[key]
        return None

    def remember(self, key, value, ttl):
        with self.lock:
            self.entries[key] = monotonic() + ttl, value
            self.entries.move_to_end(key)
            if len(self.entries) > self.maximum:
                self.entries.popitem(last=False)
        return value


FEED_CACHE = TTLCache(64)
ARTICLE_CACHE = TTLCache(96)
ROBOTS_CACHE = TTLCache(40)


class FeedText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def feed_text(raw, limit):
    parser = FeedText()
    parser.feed(raw or "")
    return public_search.clean(" ".join(parser.parts), limit)


def clean_url(raw):
    if not (url := public_search.public_url(raw)):
        return ""
    parts = urlsplit(url)
    params = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
              if not key.casefold().startswith("utm_") and key.casefold() not in TRACKING]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), ""))


def owned_host(host, provider):
    return host and any(host == allowed or host.endswith("." + allowed) for allowed in provider.article_hosts)


def iso_day(raw):
    raw = (raw or "").strip()
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}(?:[Tt ]|$)", raw):
            return date.fromisoformat(raw[:10]).isoformat()
        return parsedate_to_datetime(raw).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def parse_feed(payload, provider=None):
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", payload, re.I):
        raise ValueError("Unsupported XML declarations in feed")
    root = ElementTree.fromstring(payload)
    for child in root.iter():
        child.tag = child.tag.rsplit("}", 1)[-1]
    if root.tag not in {"rss", "feed", "RDF"}:
        raise ValueError("Source did not return an RSS or Atom feed")
    entries = [*root.findall("./channel/item"), *root.findall("./item"), *root.findall("./entry")]
    result = []
    for item in entries[:MAX_ITEMS]:
        title = feed_text(item.findtext("title"), 250)
        link = item.findtext("link", "")
        if not link:
            link = next((child.get("href", "") for child in item.findall("link") if child.get("rel", "alternate") == "alternate"), "")
        url = clean_url(urljoin(provider.feed if provider else GOOGLE_FEED, link.strip())) if link else ""
        host = urlsplit(url).hostname
        if not title or not url or (provider and not owned_host(host, provider)) or (not provider and host != "news.google.com"):
            continue
        description = feed_text(item.findtext("description") or item.findtext("summary"), 450)
        publisher = provider.publisher if provider else feed_text(item.findtext("source"), 130) or "Google News"
        if not provider:
            title = title.removesuffix(" - " + publisher)
        published = next((day for field in ("pubDate", "published", "date", "issued") if (day := iso_day(item.findtext(field)))), None)
        result.append(FeedItem(provider.id if provider else "google_news", title, publisher, url, description, published,
                               iso_day(item.findtext("updated"))))
    return result


def fetch_feed(provider, params=None):
    endpoint = provider.feed if provider else GOOGLE_FEED
    key = endpoint, tuple(params.items()) if params else ()
    if cached := FEED_CACHE.get(key):
        return cached
    try:
        entries = parse_feed(public_search.search_response(endpoint, params), provider)
        result = entries, None
    except httpx.HTTPStatusError as error:
        result = [], f"HTTP {error.response.status_code}"
    except (httpx.HTTPError, OSError):
        result = [], "Connection unavailable"
    except (ElementTree.ParseError, ValueError):
        result = [], "Invalid or unreadable feed"
    return FEED_CACHE.remember(key, result, 300 if not result[1] else 45)


def robots_allowed(url):
    parts = urlsplit(url)
    if not (policy := ROBOTS_CACHE.get(parts.hostname)):
        try:
            _, content = public_search.fetch_page(f"https://{parts.hostname}/robots.txt")
            parser = RobotFileParser()
            parser.parse(content.splitlines())
            policy = "rules", parser
        except httpx.HTTPStatusError as error:
            policy = ("allow", None) if error.response.status_code in {404, 410} else ("unknown", None)
        except (httpx.HTTPError, OSError, ValueError):
            policy = "unknown", None
        ROBOTS_CACHE.remember(parts.hostname, policy, 1800 if policy[0] != "unknown" else 120)
    mode, rules = policy
    return mode == "allow" or (mode == "rules" and rules.can_fetch("CapitolIntel", url))


class Article(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scope = []
        self.paragraph = None
        self.paragraphs = []
        self.published = set()
        self.article_metadata = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in {"main", "article"} | HIDDEN_ARTICLE_REGIONS:
            self.scope.append(tag)
        if tag == "meta":
            key = str(attributes.get("property") or attributes.get("name") or attributes.get("itemprop") or "").casefold()
            content = attributes.get("content")
            if key in PUBLISHED_META and (day := iso_day(content)):
                self.published.add(day)
                self.article_metadata = True
            if key == "og:type" and str(content).casefold() == "article":
                self.article_metadata = True
        if tag == "time" and str(attributes.get("itemprop")).casefold() == "datepublished":
            if day := iso_day(attributes.get("datetime")):
                self.published.add(day)
                self.article_metadata = True
        if tag == "p" and not HIDDEN_ARTICLE_REGIONS.intersection(self.scope):
            location = "article" if "article" in self.scope else "page"
            self.paragraph = location, []

    def handle_data(self, data):
        if self.paragraph and not HIDDEN_ARTICLE_REGIONS.intersection(self.scope):
            self.paragraph[1].append(data)

    def handle_endtag(self, tag):
        if tag == "p" and self.paragraph:
            location, parts = self.paragraph
            if text := public_search.clean(" ".join(parts), 1600):
                self.paragraphs.append((location, text))
            self.paragraph = None
        if tag in self.scope:
            self.scope.pop(len(self.scope) - 1 - self.scope[::-1].index(tag))


def read_article(item, provider):
    if not provider or ACCESS_PATH.search(urlsplit(item.url).path):
        return item.url, (), None, "headline_only"
    if cached := ARTICLE_CACHE.get(item.url):
        return cached

    def load():
        if not robots_allowed(item.url):
            return item.url, (), None, "access_restricted"
        try:
            resolved, html = public_search.fetch_page(item.url)
        except httpx.HTTPStatusError as error:
            status = "access_restricted" if error.response.status_code in {401, 402, 403, 429, 451} else "article_unavailable"
            return item.url, (), None, status
        except (httpx.HTTPError, OSError, ValueError):
            return item.url, (), None, "article_unavailable"
        host = urlsplit(resolved).hostname
        if not owned_host(host, provider) or ACCESS_PATH.search(urlsplit(resolved).path) or not robots_allowed(resolved) or NONFREE.search(html):
            return item.url, (), None, "access_restricted"
        page = Article()
        page.feed(html)
        structured = re.search(r'''["']@type["']\s*:\s*["'](?:NewsArticle|Article|PressRelease)["']''', html, re.I)
        paragraphs = [part for location, part in page.paragraphs if location == "article"]
        if not paragraphs and (page.article_metadata or structured or provider.primary):
            paragraphs = [part for _, part in page.paragraphs]
        visible = " ".join(part for _, part in page.paragraphs)
        if not paragraphs or (len(visible) < 2000 and ACCESS_PAGE.search(visible)):
            return item.url, (), None, "headline_only"
        dates = {*page.published, *(re.findall(r'''["']datePublished["']\s*:\s*["'](\d{4}-\d{2}-\d{2})''', html))}
        dates = {day for value in dates if (day := iso_day(value))}
        published = next(iter(dates)) if len(dates) == 1 else None
        return clean_url(resolved) or item.url, tuple(paragraphs[:60]), published, "readable"

    result = load()
    return ARTICLE_CACHE.remember(item.url, result, 3600 if result[3] == "readable" else 180)


def terms(value):
    return {word for word in re.findall(r"[^\W_]+", value.casefold()) if len(word) >= 2 and not word.isdigit()} - STOP_TERMS


def relevant(needles, combined):
    return len(needles & terms(combined)) >= min(2, len(needles))


def article_excerpt(parts, needles):
    matches = [part for part in parts if len(part.split()) >= 7 and relevant(needles, part)]
    if not matches:
        return ""
    sentences = [sentence for part in matches for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z“])", part)
                 if sentence.endswith((".", "!", "?")) and 7 <= len(sentence.split()) <= EXCERPT_WORDS and relevant(needles, sentence)]
    if sentences:
        return max(sentences, key=lambda value: len(needles & terms(value)))
    paragraph = max(matches, key=lambda value: len(needles & terms(value)))
    tokens = paragraph.split()
    focus = next((i for i, token in enumerate(tokens) if terms(token) & needles), 0)
    offset = min(max(0, focus - 7), max(0, len(tokens) - EXCERPT_WORDS))
    return " ".join(tokens[offset:offset + EXCERPT_WORDS])


def coverage_entry(key, name, entries, error, start, end, relevant_count):
    dates = sorted(item.published for item in entries if item.published)
    if error:
        status = "unavailable"
    elif dates and (end < dates[0] or start > dates[-1]):
        status = "outside_feed_window"
    else:
        status = "searched" if relevant_count else "no_match"
    return {"provider": key, "publisher": name, "status": status, "detail": error, "items_scanned": len(entries),
            "matched": relevant_count, "oldest_published": dates[0] if dates else None, "newest_published": dates[-1] if dates else None,
            "undated_items": len(entries) - len(dates)}


def search_news(query, start=None, end=None, *, limit=8, include_google=True):
    """Return inclusive date-range results from accessible, partial public sources."""
    query = argus_web.public_query(query)
    needles = terms(query)
    if not needles:
        raise ValueError("Enter a company, person, or news topic.")
    end = date.fromisoformat(str(end)) if end else date.today()
    start = date.fromisoformat(str(start)) if start else end - timedelta(days=14)
    if end < start or end == date.max:
        raise ValueError("Choose a valid publication date range.")
    limit = max(1, min(20, limit))
    first, last = start.isoformat(), end.isoformat()
    google_query = {"q": f"{query} after:{first} before:{(end + timedelta(days=1)).isoformat()}", "hl": "en-US", "gl": "US", "ceid": "US:en"}
    results, coverage = [], []
    providers = {provider.id: provider for provider in PROVIDERS}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [(provider.id, provider.publisher, pool.submit(fetch_feed, provider)) for provider in PROVIDERS]
        if include_google:
            jobs.append(("google_news", "Google News", pool.submit(fetch_feed, None, google_query)))
        for key, name, future in jobs:
            entries, error = future.result()
            filtered = [item for item in entries if (day := item.published or item.updated) and first <= day <= last
                        and relevant(needles, item.title + " " + item.description)]
            results.extend(filtered)
            coverage.append(coverage_entry(key, name, entries, error, first, last, len(filtered)))

    def rank(item):
        score = 3 * len(needles & terms(item.title)) + len(needles & terms(item.description))
        return item.provider_id != "google_news", score, item.published or item.updated or ""

    candidates = []
    urls, headlines = set(), set()
    per_publisher = Counter()
    for item in sorted(results, key=rank, reverse=True):
        title_key = " ".join(re.findall(r"[^\W_]+", item.title.casefold()))
        publisher = item.publisher.casefold()
        if item.url in urls or title_key in headlines or per_publisher[publisher] >= 2:
            continue
        urls.add(item.url)
        headlines.add(title_key)
        per_publisher[publisher] += 1
        candidates.append(item)
        if len(candidates) >= limit + 4:
            break

    with ThreadPoolExecutor(max_workers=4) as pool:
        inspection = [pool.submit(read_article, item, providers.get(item.provider_id)) for item in candidates]
        article_rows = list(zip(candidates, (future.result() for future in inspection)))

    emitted = set()
    assembled = []
    for item, (url, parts, published, status) in article_rows:
        publication_day = published or item.published
        if not publication_day or not first <= publication_day <= last:
            continue
        if url in emitted:
            continue
        emitted.add(url)
        excerpt = article_excerpt(parts, needles) if status == "readable" else ""
        if status == "readable" and not excerpt:
            status = "no_relevant_excerpt"
        primary = item.provider_id in providers and providers[item.provider_id].primary
        kind = ("Official public page" if primary else "Public page") if excerpt else "News headline"
        day_source = "article_metadata" if published else "search_feed" if item.provider_id == "google_news" else "publisher_feed"
        assembled.append({"title": item.title, "publisher": item.publisher, "url": url, "excerpt": excerpt,
                          "kind": kind, "published": publication_day, "content_status": status,
                          "feed_published": item.published, "feed_updated": item.updated, "publication_basis": day_source,
                          "original_url": url if item.provider_id != "google_news" else None, "provider": item.provider_id})
    assembled.sort(key=lambda item: item["content_status"] == "readable", reverse=True)
    sources = [{"id": index, **item} for index, item in enumerate(assembled[:limit], 1)]
    for entry in coverage:
        entry["included"] = sum(source["provider"] == entry["provider"] for source in sources)
        entry["readable"] = sum(source["provider"] == entry["provider"] and source["content_status"] == "readable" for source in sources)
    return {"query": query, "start": first, "end": last, "sources": sources, "coverage": coverage,
            "unavailable": [item["publisher"] for item in coverage if item["status"] == "unavailable"],
            "coverage_note": PROVIDER_WINDOW, "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


@router.get("/providers")
def public_providers():
    return {"providers": [{"id": provider.id, "publisher": provider.publisher, "feed": provider.feed,
                           "mode": "publisher_feed"} for provider in PROVIDERS] + [
        {"id": "google_news", "publisher": "Google News", "feed": GOOGLE_FEED, "mode": "headline_index"}],
        "coverage_note": PROVIDER_WINDOW}


@router.get("/search")
def read_public_news(query: str = Query(min_length=2, max_length=150), start: date | None = None, end: date | None = None,
                     limit: int = Query(default=8, ge=1, le=20), include_google: bool = True):
    try:
        return search_news(query, start, end, limit=limit, include_google=include_google)
    except (ValueError, OverflowError) as error:
        raise HTTPException(422, str(error)) from error
