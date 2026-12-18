"""Shared, opt-in Millbrook RSS editions. Only the live clock fetches; replay never does."""

from datetime import timezone
from email.utils import parsedate_to_datetime
from html import unescape
from http.client import HTTPSConnection, HTTPException
import json
import re
from xml.etree import ElementTree

from . import atlas, missions
from .engine import Refused


PAPERS = {"reasonstobecheerful.world": "Reasons to be Cheerful",
          "www.goodnewsnetwork.org": "Good News Network"}
HOURS = 6
MAX_BYTES = 512 * 1024
STEPS = {"read_news", "skip_news"}
TOPICS = {
    "trail": ("Travel", "travel|transport|road|bus|train|bike|walk|car|driver|access|path"),
    "market": ("Trade", "food|farm|work|job|fund|market|trade|money|college|business"),
    "shelter": ("Housing", "home|hous|heat|solar|shelter|build|warm|energy"),
    "festival": ("Community", "joy|music|friend|dance|film|art|neighbor|communit|cheer|rave"),
    "stock": ("Knowledge", "learn|read|teacher|book|discover|research|school|science|history"),
}


def classify(title):
    return next((k for k, (_, words) in TOPICS.items() if re.search(r"\b(" + words + ")", title.lower())), None)


def article(host, title, url, date):
    if (host not in PAPERS or not isinstance(title, str) or not 1 <= len(title) <= 160
            or not title.isprintable() or any(x in title for x in ("<", ">", "://"))
            or not isinstance(url, str) or not re.fullmatch(r"https://" + re.escape(host) + r"/[a-zA-Z0-9-]{1,240}/?", url)
            or type(date) is not int or date <= 0 or not (method := classify(title))):
        raise ValueError("Invalid or unrelated headline")
    return {"host": host, "source": PAPERS[host], "title": title, "url": url,
            "published": date, "topic": TOPICS[method][0], "method": method}


def parse(host, data):
    if len(data) > MAX_BYTES or b"\0" in data or re.search(r"<!DOCTYPE|<!ENTITY", data.decode("utf-8"), re.I):
        raise ValueError("Unsupported RSS")
    items = []
    for node in ElementTree.fromstring(data).findall("channel/item")[:30]:
        try:
            title = " ".join(unescape(node.findtext("title", "")).split())
            date = parsedate_to_datetime(node.findtext("pubDate", ""))
            if not date.tzinfo:
                continue
            item = article(host, title, node.findtext("link"), int(date.astimezone(timezone.utc).timestamp()))
        except (ValueError, OverflowError, TypeError, AttributeError):
            continue
        if item["url"] not in {i["url"] for i in items}:
            items.append(item)
    return items[:8]


def fetch(previous):
    """No redirects, arbitrary hosts, cookies, queries or per-reader requests."""
    items = []
    for host in PAPERS:
        client = HTTPSConnection(host, timeout=5)
        fresh = []
        try:
            client.request("GET", "/feed/", headers={"User-Agent": "MillbrookNewsstand/1.0 (+https://atlas.mikegulik.com/)"})
            response = client.getresponse()
            if response.status == 200:
                fresh = parse(host, response.read(MAX_BYTES + 1))
        except (OSError, HTTPException, ValueError, LookupError, ElementTree.ParseError):
            pass
        finally:
            client.close()
        items.extend(fresh or [item for item in previous if item["host"] == host])
    return sorted(items, key=lambda item: -item["published"])


def deliver(a, action, turn):
    items = action.get("items")
    now = action.get("fetched")
    if (not a.get("missions") or set(action) != {"type", "items", "fetched"} or type(now) is not int
            or now <= a.get("newsstand", {}).get("fetched", 0) or not isinstance(items, list)
            or not 1 <= len(items) <= 16):
        raise Refused("Invalid edition")
    try:
        for item in items:
            if item != article(item["host"], item["title"], item["url"], item["published"]):
                raise ValueError
        if len(set(i["url"] for i in items)) != len(items):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise Refused("Invalid news metadata") from None
    a["newsstand"] = {"items": items, "fetched": now, "turn": turn}
    atlas.tick(a, turn, "juniper")
    return {"action": action, "text": f"Newsstand · {len(items)} headlines", "sources": [], "architect": True}


def choices(a, agent):
    p = a["people"][agent]
    m = p.get("mission")
    chapter = a.get("life", {}).get("number", 0)
    if (not m or m.get("readChapter") == chapter or p["region"] != "home" or p["offer"] or p["petition"]
            or m.get("trip") or m.get("trial") or not a.get("policy", {}).get("enabled", True)):
        return []
    edition = a.get("newsstand", {})
    favorites = m.get("favorites", [])
    seen = {r["url"] for r in m.get("readings", [])}
    options = [(idx, i) for idx, i in enumerate(edition.get("items", [])) if i["url"] not in seen]
    # Rank the shared local catalog by this reader's interests and favorite publications.
    options.sort(key=lambda row: (row[1]["method"] not in m["interests"], row[1]["source"] not in favorites,
                                  row[1]["method"] != m["interests"][0]))
    if not options:
        return []
    # Rules readers keep a favorite, and only add one for a primary interest.
    choices = []
    for idx, item in options[:5]:
        prefer = item["source"] in favorites or (not favorites and item["method"] == m["interests"][0])
        for favorite in (prefer, not prefer):
            choices.append({"type": "read_news", "edition": edition["turn"], "index": idx, "favorite": favorite})
    return choices + [{"type": "skip_news"}]


def describe(a, action):
    if action["type"] == "skip_news":
        return "Skip reading this chapter"
    i = a["newsstand"]["items"][action["index"]]
    # The model sees only trusted source names, tags and bounded effects, never feed prose.
    return (f"Story {action['index'] + 1} · {i['source']} · {i['topic']} · consider {missions.METHODS[i['method']][0]} "
            f"for fieldwork; {'favorite' if action['favorite'] else 'do not favorite'} this source")


def resolve(roster, a, agent, action, turn):
    if not any(json.dumps(action, sort_keys=True) == json.dumps(c, sort_keys=True) for c in choices(a, agent)):
        raise Refused("Story unavailable")
    m = a["people"][agent]["mission"]
    m["readChapter"] = a.get("life", {}).get("number", 0)
    result = {"action": action, "sources": [], "region": "home"}
    if action["type"] == "skip_news":
        text = "Skipped the Newsstand this chapter."
    else:
        item = a["newsstand"]["items"][action["index"]]
        favorites = m.setdefault("favorites", [])
        if action["favorite"] and item["source"] not in favorites:
            favorites.append(item["source"])
        elif not action["favorite"] and item["source"] in favorites:
            favorites.remove(item["source"])
        readings = m.setdefault("readings", [])
        readings.append({**item, "turn": turn})
        del readings[:-16]
        result["article"] = item
        text = f"Read “{item['title']}” · {item['source']}. Idea: {missions.METHODS[item['method']][0]}."
    atlas.record(a, turn, agent, roster[agent]["name"], text, "home")
    atlas.tick(a, turn, agent)
    return {**result, "text": text}
