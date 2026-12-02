"""Download one trading day's bhavcopy from NSE or MCX. Return rows (list of dicts) or None if no file (holiday)."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date
from functools import lru_cache

import requests

from fetchers.base import get, session
from pipeline import config


@lru_cache(maxsize=2)  # the latest day is read twice (OI, then option chains); keep memory bounded
def nse_rows(day: date) -> list[dict] | None:
    url = config.load("oi")["nse"]["bhavcopy_url"].format(date=day.strftime("%Y%m%d"))
    sess = session()
    sess.headers.update({"Referer": "https://www.nseindia.com/"})
    try:
        resp = get(sess, url)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return None
        raise
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        text = zf.read(name).decode("utf-8", errors="replace")
    return list(csv.DictReader(io.StringIO(text)))


def mcx_rows(day: date) -> list[dict] | None:
    inbox = config.data_dir() / "oi" / "mcx" / "inbox" / f"{day.isoformat()}.csv"
    if inbox.exists():  # manual fallback: user-downloaded bhavcopy CSV
        with inbox.open(newline="", encoding="utf-8", errors="replace") as fh:
            return list(csv.DictReader(fh))
    cfg = config.load("oi")["mcx"]
    sess = session()
    sess.headers.update({"Referer": cfg["referer"], "Content-Type": "application/json; charset=UTF-8",
                         "X-Requested-With": "XMLHttpRequest", "Origin": "https://www.mcxindia.com"})
    try:
        sess.get(cfg["referer"], timeout=20)  # cookies
    except requests.RequestException:
        pass
    resp = sess.post(cfg["endpoint"], data=json.dumps({"Date": day.strftime("%Y%m%d"), "InstrumentName": "ALL"}), timeout=25)
    resp.raise_for_status()
    payload = resp.json()
    data = payload.get("d", payload)
    rows = data.get("Data") if isinstance(data, dict) else data
    return rows or None
