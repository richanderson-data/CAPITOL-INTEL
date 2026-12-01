"""Direct answers for local calculations and statements on live issuer pages."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from .argus_web import Source, Text, clean_text, get_public


CURRENT_CLOCK = re.compile(
    r"(?:what(?: is|'s|s)(?: the)? (?:day|date|time)(?: is it)?|what (?:day(?: of the week)?|date|time) is (?:it|today)|"
    r"what(?: is|'s|s) today'?s (?:day|date|time)|"
    r"(?:today'?s?|current|todays) (?:day|date|time)|(?:day|date|time) today)"
    r"(?: (?:today|now|right now))?(?: in (?P<zone>[a-z0-9_+ /-]+))?",
    re.IGNORECASE,
)
RELATIVE_DAY = re.compile(r"what (?:day|date) (?:is|was|will be) (?:it )?(tomorrow|yesterday)", re.IGNORECASE)
BASIS_POINTS = re.compile(
    r"(?:convert|how many (?:basis points|bps) (?:is|are))\s+([-+]?\d+(?:\.\d+)?)\s*"
    r"(?:percentage points?|percent|%)(?:\s+(?:to|in)\s+(?:basis points|bps))?",
    re.I,
)
CEO_QUERY = (
    r"(?:who (?:is|s)|who's) (?:the )?(?:current )?(?:c\.?e\.?o\.?|chief executive(?: officer)?) (?:of|at|for) (.+?)",
    r"who runs (.+?)",
    r"(?:(?:who (?:is|s)|who's|name) )?(.+?)(?:'s)? (?:current )?(?:c\.?e\.?o\.?|chief executive(?: officer)?)",
    r"(?:c\.?e\.?o\.?|chief executive(?: officer)?) (?:of|at|for) (.+?)",
)
CEO_WORDS = re.compile(r"\b(?:c\.?e\.?o\.?|chief executive(?: officer)?|who runs)\b", re.I)
HISTORICAL = re.compile(r"\b(?:who was|former|previous|next|interim|co-ceo|19\d\d|20\d\d)\b", re.I)
PERSON_NAME = r"(?P<name>(?:Dr\. )?[A-Z][a-z]+(?:[’'-][A-Z][a-z]+)?(?: (?:[A-Z][a-z]+(?:[’'-][A-Z][a-z]+)?|[A-Z]\.)){1,3})"
ISSUERS = (
    ("NVIDIA", {"nvidia", "nvidia corporation", "nvidia corp", "nvda"},
     "https://investor.nvidia.com/governance/management-team/default.aspx",
     rf"Management Team Founders {PERSON_NAME}\s*,?\s*Founder, President and CEO"),
    ("Apple", {"apple", "apple inc", "aapl"},
     "https://www.apple.com/leadership/",
     rf"Executive Profiles {PERSON_NAME} CEO\b"),
    ("AMD", {"amd", "advanced micro devices"},
     "https://www.amd.com/en/corporate/leadership.html",
     rf"Executive Leadership Team {PERSON_NAME} Chair and Chief Executive Officer"),
    ("Microsoft", {"microsoft", "microsoft corporation", "msft"},
     "https://news.microsoft.com/Leadership/",
     rf"{PERSON_NAME} Chairman and Chief Executive Officer"),
)


def clean_question(text: str) -> str:
    return " ".join(text.replace("’", "'").split()).strip(" ?!.:")


def browser_zone(name: str | None):
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def named_zone(name: str):
    alias = {"chicago": "America/Chicago", "new york": "America/New_York", "london": "Europe/London", "tokyo": "Asia/Tokyo"}
    value = alias.get(name.casefold(), name.replace(" ", "_"))
    exact = browser_zone(value)
    if exact:
        return exact
    candidates = sorted(zone for zone in available_timezones() if zone.split("/")[-1].casefold() == value.casefold())
    return browser_zone(candidates[0]) if len(candidates) == 1 else None


def local_answer(text: str, time_zone: str | None, now: datetime | None = None) -> dict | None:
    text = clean_question(text)
    clock = CURRENT_CLOCK.fullmatch(text)
    relative = RELATIVE_DAY.fullmatch(text)
    if clock or relative:
        name = clock.group("zone") if clock else None
        zone = named_zone(name) if name else browser_zone(time_zone)
        if name and zone is None:
            return {"status": "no_match", "summary": f"Which city or time zone do you mean by {name}? Try a city or a time zone such as America/Chicago.", "origin": "Local clock"}
        resolved = now if now is not None else datetime.now(timezone.utc)
        resolved = resolved.astimezone(zone)
        zone_label = getattr(resolved.tzinfo, "key", None) or resolved.tzname() or "Local time"
        if relative:
            delta = 1 if relative[1].casefold() == "tomorrow" else -1
            when = (resolved + timedelta(days=delta)).date()
            answer = f"{relative[1].capitalize()} {'is' if delta == 1 else 'was'} {when:%A, %B} {when.day}, {when.year}."
        elif re.search(r"\btime\b", text, re.I):
            answer = f"It is {resolved:%I:%M %p %Z}".replace("It is 0", "It is ") + "."
        else:
            answer = f"Today is {resolved:%A, %B} {resolved.day}, {resolved.year}."
        return {"status": "answered", "summary": answer, "origin": f"Local clock · {zone_label}"}

    conversion = BASIS_POINTS.fullmatch(text)
    if conversion:
        points = Decimal(conversion[1]) * 100
        if text.lower().startswith("convert") and not re.search(r"\b(?:basis points|bps)\b", text, re.I):
            return None
        formatted = format(points.normalize(), "f")
        return {"status": "answered", "summary": f"{conversion[1]} percentage points equals {formatted} basis points.", "origin": "Local calculation"}
    return None


def ceo_subject(text: str) -> str | None:
    text = clean_question(text)
    if not CEO_WORDS.search(text) or HISTORICAL.search(text):
        return None
    for pattern in CEO_QUERY:
        match = re.fullmatch(pattern, text, re.I)
        if not match:
            continue
        subject = re.sub(r"^(?:the )|\b(?:right now|today|currently)$", "", match[1], flags=re.I).strip(" '.")
        if subject and len(subject) <= 70 and not re.search(r"\b(?:and|or|before|after|when|why)\b", subject, re.I):
            subject = subject.removeprefix("$")
            if not re.match(r"who runs", text, re.I) or any(company_key(subject) in names for _, names, _, _ in ISSUERS):
                return subject
    return None


def company_key(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def issuer_ceo(subject: str) -> tuple[str, Source] | None:
    key = company_key(subject)
    for company, names, url, pattern in ISSUERS:
        if key not in names:
            continue
        parser = Text()
        parser.feed(get_public(url).decode("utf-8", errors="replace"))
        plain = clean_text(" ".join(parser.parts), 100_000)
        match = re.search(pattern, plain)
        if match:
            name = match["name"].strip()
            return f"{name} is the CEO of {company}.", Source(
                f"{company} executive leadership", company, url, match.group(0), "Company leadership"
            )
    return None


def wikidata(params: dict) -> dict:
    return json.loads(get_public("https://www.wikidata.org/w/api.php", {**params, "format": "json"}))


def leadership_hint(subject: str) -> str:
    """Use the registry to improve search terms. The role still needs evidence from a readable source."""
    key = company_key(subject).replace(" ", "")
    matches = wikidata({"action": "wbsearchentities", "search": subject, "language": "en", "limit": 5}).get("search", [])
    issuer = next((item for item in matches if company_key(item.get("label", "")).replace(" ", "") == key
                   and re.search(r"\b(?:company|enterprise|bank|corporation|business|organization)\b", item.get("description", ""), re.I)), None)
    if issuer is None:
        return ""
    data = wikidata({"action": "wbgetclaims", "entity": issuer["id"], "property": "P169"})
    candidates = []
    today = datetime.now(timezone.utc).date().isoformat()
    for claim in data.get("claims", {}).get("P169", []):
        qualifiers = claim.get("qualifiers", {})
        start = next((q.get("datavalue", {}).get("value", {}).get("time", "")[1:11]
                      for q in qualifiers.get("P580", []) if q.get("snaktype") == "value"), "")
        person = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
        if person and claim.get("rank") != "deprecated" and not qualifiers.get("P582") and start <= today:
            candidates.append(person)
    if len(set(candidates)) != 1:
        return ""
    person = candidates[0]
    labels = wikidata({"action": "wbgetentities", "ids": person, "props": "labels", "languages": "en"})
    return labels.get("entities", {}).get(person, {}).get("labels", {}).get("en", {}).get("value", "")
