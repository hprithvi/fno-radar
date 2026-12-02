"""Find candidate articles for an issue from Google News RSS and publisher RSS feeds (whitelisted domains only)."""
from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus, urlparse

from bs4 import BeautifulSoup

from fetchers.base import get, parse_date, session
from pipeline import config
from pipeline.direction import companies

from .text import tokens

log = logging.getLogger("fno-radar")
_FEED_CACHE: dict = {"at": 0.0, "items": []}


def domain_of(url: str) -> str:
    host = urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def whitelisted(domain: str) -> str | None:
    wl = config.load("news")["whitelist"]
    for d, name in wl.items():
        if domain == d or domain.endswith("." + d):
            return name
    return None


def issue_terms(item: dict) -> dict:
    """Search vocabulary for an issue: key phrases, company names, and title keywords."""
    comp = companies()
    names = [comp[t]["name"] for t in item.get("tickers", []) if t in comp][:3]
    title = re.sub(r"^illustrative:\s*", "", item["title"], flags=re.I)
    phrases = [p for p in item.get("impact_terms", []) if " " in p][:3]
    words = []
    for w in tokens(title):
        if w not in words:
            words.append(w)
    return {"names": names, "phrases": phrases, "words": words[:8],
            "all": set(tokens(f"{title} {item.get('summary', '')}")) | set(tokens(" ".join(names + phrases)))}


def google_query(terms: dict) -> str:
    quoted = [f'"{x}"' for x in (terms["names"] + terms["phrases"])[:2]]
    loose = [w for w in terms["words"] if not any(w in q.lower() for q in quoted)][: max(2, 5 - len(quoted))]
    days = config.load("news")["lookback_days"]
    return " ".join(quoted + loose) + f" when:{days}d"


def _parse_rss(xml_bytes: bytes, google: bool) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    out = []
    for e in root.findall(".//item"):
        title = (e.findtext("title") or "").strip()
        link = (e.findtext("link") or "").strip()
        desc = BeautifulSoup(e.findtext("description") or "", "html.parser").get_text(" ").strip()
        src_el = e.find("source")
        if google and src_el is not None:
            domain = domain_of(src_el.get("url", ""))
            suffix = f" - {src_el.text}" if src_el.text else ""
            if suffix and title.endswith(suffix):
                title = title[: -len(suffix)]
            if desc.startswith(title):  # Google repeats the title in the description
                desc = ""
        else:
            domain = domain_of(link)
        name = whitelisted(domain)
        if not name or not title:
            continue
        out.append({"title": title, "url": link, "domain": domain, "publisher": name,
                    "published": parse_date(e.findtext("pubDate")), "description": desc[:500],
                    "via": "google" if google else "feed"})
    return out


def search_google(query: str) -> list[dict]:
    url = config.load("news")["google_news"].format(query=quote_plus(query))
    return _parse_rss(get(session(), url).content, google=True)


def publisher_feeds() -> list[dict]:
    if time.time() - _FEED_CACHE["at"] < 1800:
        return _FEED_CACHE["items"]
    sess, items = session(), []
    for url in config.load("news")["publisher_feeds"]:
        try:
            items.extend(_parse_rss(get(sess, url).content, google=False))
        except Exception as exc:
            log.warning("news feed failed %s: %s", url, exc)
    _FEED_CACHE.update(at=time.time(), items=items)
    return items


def resolve_google_links(articles: list[dict]) -> None:
    """Replace news.google.com redirect links with publisher URLs when googlenewsdecoder is available."""
    targets = [a for a in articles if "news.google.com" in a["url"]]
    if not targets:
        return
    try:
        from googlenewsdecoder import gnewsdecoder
    except ImportError:
        return
    try:
        results = gnewsdecoder([a["url"] for a in targets], timeout=10)
        for a, r in zip(targets, results):
            if r.get("success"):
                a["url"] = r["decoded_url"]
    except Exception as exc:
        log.warning("google link decoding failed: %s", exc)
