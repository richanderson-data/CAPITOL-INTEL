from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import public_news as news


def test_feed_formats_dates_and_original_publisher_domains():
    publisher = news.Provider("paper", "Example News", "https://feeds.example.org/economy", ("example.org",))
    rss = b'''<rss version="2.0"><channel>
      <item><title>Bank lending report</title><link>https://www.example.org/news/one?utm_source=rss&amp;id=10</link>
        <description><![CDATA[<p>The latest announcement.</p>]]></description><pubDate>Fri, 07 Nov 2025 09:00:00 +0000</pubDate></item>
      <item><title>Wrong origin</title><link>https://example.org.attacker.com/story</link></item>
    </channel></rss>'''
    atom = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Meeting</title>
        <link rel="self" href="https://www.example.org/feed"/><link href="https://www.example.org/news/two"/>
        <published>2025-11-03T15:00:00Z</published></entry>
        <entry><title>Updated only</title><link href="https://www.example.org/news/three"/>
        <updated>2025-11-04T15:00:00Z</updated></entry></feed>'''
    first, = news.parse_feed(rss, publisher)
    assert first.url == "https://www.example.org/news/one?id=10"
    assert first.description == "The latest announcement."
    assert first.published == "2025-11-07"
    second, undated = news.parse_feed(atom, publisher)
    assert second.url.endswith("/news/two") and second.published == "2025-11-03"
    assert undated.published is None and undated.updated == "2025-11-04"


def isolate_cache(monkeypatch):
    for name in ("FEED_CACHE", "ARTICLE_CACHE", "ROBOTS_CACHE"):
        monkeypatch.setattr(news, name, news.TTLCache(20))


def test_public_article_excerpt_and_unresolved_google_lead(monkeypatch):
    isolate_cache(monkeypatch)
    provider = news.Provider("paper", "Example News", "https://feeds.example.org/economy", ("example.org",))
    monkeypatch.setattr(news, "PROVIDERS", (provider,))
    official = news.FeedItem(provider.id, "Bank lending report", provider.publisher, "https://www.example.org/stories/lending", "", "2025-11-07")
    outside = news.FeedItem(provider.id, "Bank lending prior release", provider.publisher, "https://www.example.org/stories/old", "", "2024-01-05")
    irrelevant = news.FeedItem(provider.id, "Sports update", provider.publisher, "https://www.example.org/stories/ball", "", "2025-11-10")
    google = news.FeedItem("google_news", "Update on bank lending", "Another paper", "https://news.google.com/rss/articles/Opaque", "Snippet claim.", "2025-11-08")
    monkeypatch.setattr(news, "fetch_feed", lambda publisher, params=None: ([official, outside, irrelevant], None) if publisher else ([google], None))
    requests = []

    def fetch_page(url):
        requests.append(url)
        if url.endswith("/robots.txt"):
            return url, "User-agent: *\nDisallow: /members/"
        return url, '''<meta property="article:published_time" content="2025-11-06T15:30:00Z" />
            <article><p>Bank lending rose in October according to the association's new survey.</p>
            <aside><p>Bank lending will never rise again according to related page navigation.</p></aside></article>'''

    monkeypatch.setattr(news.public_search, "fetch_page", fetch_page)
    response = news.search_news("bank lending", "2025-11-01", "2025-11-12")
    assert len(requests) == 2 and not any("google.com" in url for url in requests)
    article, lead = response["sources"]
    assert article["kind"] == "Public page" and article["content_status"] == "readable"
    assert article["original_url"] == official.url and article["published"] == "2025-11-06" and article["feed_published"] == "2025-11-07"
    assert "Bank lending rose" in article["excerpt"] and "never rise" not in article["excerpt"]
    assert lead["kind"] == "News headline" and lead["original_url"] is None and lead["excerpt"] == ""
    assert response["coverage"][0]["items_scanned"] == 3 and response["coverage"][0]["matched"] == 1
    assert response["coverage"][0]["readable"] == 1


def test_excluded_paths_and_paywall_stay_headline_only(monkeypatch):
    isolate_cache(monkeypatch)
    provider = news.Provider("paper", "Example News", "https://feeds.example.org/rss", ("example.org",))
    denied = news.FeedItem(provider.id, "Markets", provider.publisher, "https://www.example.org/private/one", "", "2025-11-07")
    protected = news.FeedItem(provider.id, "Markets", provider.publisher, "https://www.example.org/stories/two", "", "2025-11-07")
    requests = []

    def fetch_page(url):
        requests.append(url)
        if url.endswith("/robots.txt"):
            return url, "User-agent: *\nDisallow: /private/"
        return url, '<script type="application/ld+json">{"isAccessibleForFree": false}</script><article><p>Public teaser only.</p></article>'

    monkeypatch.setattr(news.public_search, "fetch_page", fetch_page)
    assert news.read_article(denied, provider)[3] == "access_restricted"
    assert news.read_article(protected, provider)[3] == "access_restricted"
    assert denied.url not in requests and requests.count("https://www.example.org/robots.txt") == 1


def test_feed_cache_errors_and_window_are_explicit(monkeypatch):
    isolate_cache(monkeypatch)
    provider = news.Provider("paper", "Example News", "https://feeds.example.org/rss", ("example.org",))
    unavailable = news.Provider("down", "Unavailable News", "https://feeds.down.org/rss", ("down.org",))
    monkeypatch.setattr(news, "PROVIDERS", (provider, unavailable))
    calls = []

    def fetch(url, _):
        calls.append(url)
        if url == unavailable.feed:
            return b'<html>Server is unavailable</html>'
        return b'''<rss><channel><item><title>Bank lending</title><link>https://example.org/markets</link>
            <pubDate>Fri, 07 Nov 2025 09:00:00 +0000</pubDate></item></channel></rss>'''

    monkeypatch.setattr(news.public_search, "search_response", fetch)
    for _ in range(2):
        response = news.search_news("bank lending", date(2021, 1, 1), date(2021, 2, 1), include_google=False)
        assert response["sources"] == []
        assert [entry["status"] for entry in response["coverage"]] == ["outside_feed_window", "unavailable"]
        assert response["unavailable"] == ["Unavailable News"]
    assert len(calls) == 2


def test_atom_update_is_a_lookup_hint_and_never_used_as_publication(monkeypatch):
    isolate_cache(monkeypatch)
    provider = news.Provider("company", "Example Company", "https://feeds.example.org/rss", ("example.org",), True)
    one = news.FeedItem(provider.id, "Lending platform launch", provider.publisher, "https://example.org/press/one", "", None, "2025-11-08")
    two = news.FeedItem(provider.id, "Lending platform roadmap", provider.publisher, "https://example.org/press/two", "", None, "2025-11-09")
    monkeypatch.setattr(news, "PROVIDERS", (provider,))
    monkeypatch.setattr(news, "fetch_feed", lambda _provider: ([one, two], None))

    def fetch(url):
        if url.endswith("robots.txt"):
            return url, "User-agent: *"
        posted = '<time itemprop="datePublished" datetime="2025-11-02">November 2</time>' if url == one.url else ""
        return url, f"<article>{posted}<p>Example Company launched a lending platform for independent banks.</p></article>"

    monkeypatch.setattr(news.public_search, "fetch_page", fetch)
    response = news.search_news("lending platform corporation", "2025-11-01", "2025-11-15", include_google=False)
    story, = response["sources"]
    assert story["original_url"] == one.url
    assert story["published"] == "2025-11-02" and story["feed_updated"] == "2025-11-08" and story["feed_published"] is None
    assert story["kind"] == "Official public page" and story["publication_basis"] == "article_metadata"


def test_read_only_router_lists_sources_and_validates_date_range():
    app = FastAPI()
    app.include_router(news.router)
    with TestClient(app) as client:
        sources = client.get("/api/news/providers").json()
        assert "partial" in sources["coverage_note"]
        assert any(provider["mode"] == "headline_index" for provider in sources["providers"])
        assert client.get("/api/news/search?query=markets&start=2025-12-12&end=2025-11-03").status_code == 422
