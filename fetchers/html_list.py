"""Generic 'list of document links' scraper for regulator pages without feeds (IRDAI, CERC, TRAI, DGTR).

Heuristic: inside the configured container, every link whose text is long enough is a document.
The date is taken from the link's table row / list item text. Tune selectors in sources.yaml.
"""
from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import clean, find_date, get, keep, log, make_item, session

SKIP_TEXT = {"home", "contact us", "sitemap", "read more", "download", "view", "click here"}


def parse_page(source_id: str, html: str, base_url: str, cfg: dict) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    containers = soup.select(cfg.get("container", "body")) or [soup]
    min_len = cfg.get("min_title_len", 20)
    seen, out = set(), []
    for box in containers:
        for a in box.find_all("a", href=True):
            row = a.find_parent(["tr", "li"]) or a.parent or a
            row_text = clean(row.get_text(" "))
            title = clean(a.get_text(" "))
            if len(title) < min_len:  # link text is often "Download"; fall back to the row
                title = row_text
            if len(title) < min_len or title.lower() in SKIP_TEXT:
                continue
            url = urljoin(base_url, a["href"])
            if url in seen or not keep(title, cfg.get("include"), cfg.get("exclude")):
                continue
            seen.add(url)
            out.append(make_item(source_id, title[:300], url, find_date(row_text), row_text))
    return out


def fetch(source_id: str, cfg: dict) -> list[dict]:
    sess = session()
    resp = get(sess, cfg["url"])
    items = parse_page(source_id, resp.text, cfg["url"], cfg)
    log.info("%s: %d items from %s", source_id, len(items), cfg["url"])
    return items[: cfg.get("max_items", 60)]
