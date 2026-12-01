"""Public search results and bounded reads of publicly routable web pages."""

from dataclasses import dataclass
from html.parser import HTMLParser
from ipaddress import ip_address
import re
import socket
from time import monotonic
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx

HEADERS = {"User-Agent": "CapitolIntel/0.4 (local public-records research)", "Accept-Encoding": "identity"}
MAX_PAGE = 1_200_000
MAX_SEARCH = 300_000


@dataclass(frozen=True)
class SearchMatch:
    title: str
    url: str
    snippet: str


def clean(value: str, max_chars: int) -> str:
    return " ".join(value.split())[:max_chars]


def public_url(value: str) -> str:
    try:
        parts = urlsplit(value)
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                or parts.port not in {None, 443} or len(value) > 1600):
            return ""
        host = parts.hostname.rstrip(".").lower()
        if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host):
            return ""
        try:
            ip_address(host)
        except ValueError:
            return urlunsplit(("https", host, parts.path or "/", parts.query, ""))
    except ValueError:
        pass
    return ""


def bounded_read(response, limit):
    buffer = bytearray()
    deadline = monotonic() + 15
    for chunk in response.iter_bytes():
        if monotonic() > deadline:
            raise ValueError("The public source took too long to read")
        buffer.extend(chunk)
        if len(buffer) > limit:
            raise ValueError("Public response exceeded the read size")
    return bytes(buffer)


def search_response(url, params):
    with httpx.Client(timeout=httpx.Timeout(5, connect=3), trust_env=False, headers=HEADERS) as client:
        with client.stream("GET", url, params=params) as response:
            response.raise_for_status()
            return bounded_read(response, MAX_SEARCH)


class DuckResults(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.target = None
        self.anchor = ""
        self.text = []
        self.results = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        if tag == "a" and "result__a" in classes:
            href = urljoin("https://duckduckgo.com/", attributes.get("href") or "")
            redirect = parse_qs(urlsplit(href).query).get("uddg")
            self.anchor = public_url(redirect[0] if redirect else href)
            self.target, self.text = "title", []
        elif tag == "a" and "result__snippet" in classes:
            self.target, self.text = "snippet", []

    def handle_data(self, data):
        if self.target:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag != "a" or self.target is None:
            return
        content = clean("".join(self.text), 550)
        if self.target == "title" and self.anchor and content:
            self.results.append(SearchMatch(content, self.anchor, ""))
        elif self.target == "snippet" and self.results and self.results[-1].url == self.anchor:
            previous = self.results[-1]
            self.results[-1] = SearchMatch(previous.title, previous.url, content)
        self.target = None


def duckduckgo(query):
    parser = DuckResults()
    parser.feed(search_response("https://html.duckduckgo.com/html/", {"q": query}).decode(errors="replace"))
    return parser.results[:6]


def bing(query):
    feed = ElementTree.fromstring(search_response("https://www.bing.com/search", {"q": query, "format": "rss"}))
    matches = []
    for item in feed.findall("./channel/item")[:7]:
        url = public_url(item.findtext("link", ""))
        title = clean(item.findtext("title", ""), 200)
        if url and title:
            matches.append(SearchMatch(title, url, clean(item.findtext("description", ""), 550)))
    return matches


def resolved_public_ip(host):
    addresses = [ip_address(item[4][0]) for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    if not addresses or any(not address.is_global or address.is_multicast for address in addresses):
        raise ValueError("The source does not resolve exclusively to public addresses")
    return str(next((address for address in addresses if address.version == 4), addresses[0]))


def fetch_page(url: str) -> tuple[str, str]:
    """Resolve and pin a public IP for each hop, retaining HTTPS hostname verification."""
    limits = httpx.Limits(max_connections=1, max_keepalive_connections=0)
    with httpx.Client(timeout=httpx.Timeout(5, connect=3), follow_redirects=False, trust_env=False, headers=HEADERS, limits=limits) as client:
        for _ in range(3):
            url = public_url(url)
            if not url:
                raise ValueError("Unsupported source address")
            parts = urlsplit(url)
            address = resolved_public_ip(parts.hostname)
            destination = str(httpx.URL(url).copy_with(host=address))
            with client.stream("GET", destination, headers={"Host": parts.hostname},
                               extensions={"sni_hostname": parts.hostname}) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("Location", ""))
                    continue
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "").lower()
                if "text/html" not in content_type and "text/plain" not in content_type:
                    raise ValueError("Source is not readable HTML or plain text")
                return url, bounded_read(response, MAX_PAGE).decode(response.encoding or "utf-8", errors="replace")
    raise ValueError("Public source changed address too many times")
