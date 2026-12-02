"""Shared HTTP and parsing helpers for fetchers."""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime

import requests
from dateutil import parser as dparser
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger("fno-radar")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT = 25


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-IN,en;q=0.9",
    })
    retry = Retry(total=3, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    return s


def get(sess: requests.Session, url: str, **kw) -> requests.Response:
    resp = sess.get(url, timeout=TIMEOUT, **kw)
    resp.raise_for_status()
    return resp


DATE_RX = re.compile(
    r"(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}"
    r"|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}"
    r"|\d{4}-\d{2}-\d{2})"
)


def parse_date(value) -> str | None:
    """Return ISO date (YYYY-MM-DD) or None. Indian sites use day-first formats."""
    if not value:
        return None
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    try:
        return parsedate_to_datetime(text).strftime("%Y-%m-%d")  # RFC 822 (RSS)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        dayfirst = not re.match(r"\d{4}-\d{2}-\d{2}", text)
        return dparser.parse(text, dayfirst=dayfirst, fuzzy=True).strftime("%Y-%m-%d")
    except (ValueError, OverflowError):
        return None


def find_date(text: str) -> str | None:
    m = DATE_RX.search(text or "")
    return parse_date(m.group(1)) if m else None


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def item_id(source: str, title: str, url: str) -> str:
    return hashlib.sha1(f"{source}|{title}|{url}".encode()).hexdigest()[:12]


def make_item(source: str, title: str, url: str, date_iso: str | None,
              summary: str = "", **extra) -> dict:
    title = clean(title)
    return {
        "id": item_id(source, title, url),
        "source": source,
        "title": title,
        "url": url,
        "date": date_iso,
        "summary": clean(summary)[:600],
        **extra,
    }


def keep(text: str, include=None, exclude=None) -> bool:
    low = (text or "").lower()
    if exclude and any(x.lower() in low for x in exclude):
        return False
    if include and not any(x.lower() in low for x in include):
        return False
    return True
