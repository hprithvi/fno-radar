"""Generic RSS 2.0 / Atom fetcher (SEBI, RBI, PIB)."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

from .base import get, keep, log, make_item, parse_date, session

ATOM = "{http://www.w3.org/2005/Atom}"


def _text(el, tag):
    found = el.find(tag)
    return found.text.strip() if found is not None and found.text else ""


def parse_feed(source_id: str, xml_bytes: bytes, cfg: dict) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    out = []
    entries = root.findall(".//item") or root.findall(f".//{ATOM}entry")
    for e in entries:
        title = _text(e, "title") or _text(e, f"{ATOM}title")
        link = _text(e, "link")
        if not link:
            link_el = e.find(f"{ATOM}link")
            link = link_el.get("href", "") if link_el is not None else ""
        desc = _text(e, "description") or _text(e, f"{ATOM}summary")
        desc = BeautifulSoup(desc, "html.parser").get_text(" ") if desc else ""
        when = _text(e, "pubDate") or _text(e, f"{ATOM}updated") or _text(e, "{http://purl.org/dc/elements/1.1/}date")
        if not title or not keep(f"{title} {desc}", cfg.get("include"), cfg.get("exclude")):
            continue
        out.append(make_item(source_id, title, link, parse_date(when), desc))
    return out


def fetch(source_id: str, cfg: dict) -> list[dict]:
    sess = session()
    items = []
    for url in cfg.get("feeds", []):
        resp = get(sess, url)
        parsed = parse_feed(source_id, resp.content, cfg)
        log.info("%s: %d items from %s", source_id, len(parsed), url)
        items.extend(parsed)
    return items
