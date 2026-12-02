"""NSE: F&O ban list (dashboard items) and universe drift (config maintenance, not dashboard items).

NSE blocks plain scripts, so we warm up a browser-like session on the homepage first.
If NSE still refuses (HTTP 401/403), add items manually via manual/manual_items.csv.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from datetime import date

from .base import get, log, make_item, session

INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "NIFTYFPI150"}


def _nse_session():
    sess = session()
    sess.headers.update({"Referer": "https://www.nseindia.com/"})
    try:
        get(sess, "https://www.nseindia.com/")
    except Exception as exc:  # warm-up is best effort
        log.warning("nse: homepage warm-up failed: %s", exc)
    return sess


def parse_ban_list(text: str) -> list[str]:
    symbols = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[0].isdigit() and parts[1] and parts[1].upper() != "NIL":
            symbols.append(parts[1].upper())
    return symbols


def parse_lots(text: str) -> set[str]:
    reader = csv.reader(io.StringIO(text))
    symbols = set()
    for row in reader:
        if len(row) < 2:
            continue
        sym = row[1].strip().upper()
        if sym and sym != "SYMBOL" and sym not in INDEX_SYMBOLS and not sym.startswith("DERIVATIVES"):
            symbols.add(sym)
    return symbols


def build_items(source_id: str, ban: list[str], today: str) -> list[dict]:
    """Dashboard items from the ban list. F&O inclusions/exclusions are deliberately not items."""
    return [make_item(
        source_id, f"{sym} in F&O ban period (open interest above 95% of market-wide position limit)",
        "https://www.nseindia.com/reports/fo-ban-list", today,
        "No fresh positions allowed until open interest falls below 80% of MWPL.",
        tickers=[sym], stage_hint="final",
    ) for sym in ban]


def universe_diff(live: set[str], universe: set[str], today: str) -> dict:
    """Config maintenance only: symbols live on NSE but missing from sectors.yaml, and the reverse."""
    return {"as_of": today, "missing_from_config": sorted(live - universe), "not_on_nse": sorted(universe - live)}


def fetch(source_id: str, cfg: dict) -> list[dict]:
    sess = _nse_session()
    universe = set(cfg.get("_universe", []))
    today = date.today().isoformat()
    ban = parse_ban_list(get(sess, cfg["ban_list_url"]).text)
    try:
        live = parse_lots(get(sess, cfg["lots_url"]).text)
        diff = universe_diff(live, universe, today)
        out = Path(cfg.get("_data", Path(cfg.get("_root", ".")) / "data")) / "universe_diff.json"
        out.write_text(json.dumps(diff, indent=1), encoding="utf-8")
        log.info("nse: %d symbols live; %d missing from config, %d not on NSE",
                 len(live), len(diff["missing_from_config"]), len(diff["not_on_nse"]))
    except Exception as exc:
        log.warning("nse: lot-size file unavailable: %s", exc)
    return build_items(source_id, ban, today)
