"""Generic 'list of document links' scraper for regulator pages without feeds (IRDAI, CERC, TRAI, DGTR).

Heuristic: inside the configured container, every link whose text is long enough is a document.
The date is taken from the link's table row / list item text. Tune selectors in sources.yaml.
Pages whose lists carry no dates (DGTR) can set `detail_date: true`: each undated item's own page is fetched
and its latest dd/mm/yyyy date (the newest document filed in the case) is used.
"""
from __future__ import annotations

import re
from datetime import date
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


DMY = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def latest_dmy(text: str, today: date | None = None) -> str | None:
    """Newest dd/mm/yyyy date in the text that isn't in the future."""
    today = today or date.today()
    best = None
    for d, m, y in DMY.findall(text or ""):
        try:
            dt = date(int(y), int(m), int(d))
        except ValueError:
            continue
        if dt <= today and (best is None or dt > best):
            best = dt
    return best.isoformat() if best else None


def fill_detail_dates(items: list[dict], sess, cfg: dict) -> None:
    for it in items:
        if it.get("date"):
            continue
        try:
            soup = BeautifulSoup(get(sess, it["url"]).text, "html.parser")
        except Exception as exc:  # one bad case page never fails the source
            log.warning("detail page failed %s: %s", it["url"], exc)
            continue
        parts = soup.select(cfg.get("detail_container", "main")) or [soup]
        it["date"] = latest_dmy(" ".join(p.get_text(" ") for p in parts))


def fetch(source_id: str, cfg: dict) -> list[dict]:
    sess = session()
    resp = get(sess, cfg["url"])
    items = parse_page(source_id, resp.text, cfg["url"], cfg)[: cfg.get("max_items", 60)]
    if cfg.get("detail_date"):
        fill_detail_dates(items, sess, cfg)
    log.info("%s: %d items from %s", source_id, len(items), cfg["url"])
    return items
