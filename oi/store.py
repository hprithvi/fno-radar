"""Daily snapshot store with on-demand backfill: data/oi/<exchange>/YYYY-MM-DD.json."""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, timedelta

from pipeline import config

from . import parse, sources

log = logging.getLogger("fno-radar")
_LOCKS = {"nse": threading.Lock(), "mcx": threading.Lock()}
FETCH = {"nse": sources.nse_rows, "mcx": sources.mcx_rows}


def _dir(exchange: str):
    d = config.ROOT / "data" / "oi" / exchange
    d.mkdir(parents=True, exist_ok=True)
    return d


def _no_file_days(exchange: str) -> set[str]:
    p = _dir(exchange) / "_no_file.json"
    return set(json.loads(p.read_text())) if p.exists() else set()


def _mark_no_file(exchange: str, day: date, today: date):
    if (today - day).days < 3:  # today's file may simply not be published yet
        return
    days = _no_file_days(exchange) | {day.isoformat()}
    (_dir(exchange) / "_no_file.json").write_text(json.dumps(sorted(days)))


def load(exchange: str, day: date) -> dict | None:
    p = _dir(exchange) / f"{day.isoformat()}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save(exchange: str, day: date, symbols: dict):
    (_dir(exchange) / f"{day.isoformat()}.json").write_text(
        json.dumps({"date": day.isoformat(), "symbols": symbols}, separators=(",", ":")), encoding="utf-8")


def prune(exchange: str, today: date):
    keep = config.load("oi")["keep_days"]
    for p in _dir(exchange).glob("20*.json"):
        if (today - date.fromisoformat(p.stem)).days > keep:
            p.unlink()


def ensure_history(exchange: str, today: date | None = None, n: int | None = None) -> tuple[list[dict], list[str]]:
    """Return up to n most recent snapshots (oldest first), downloading missing days. Also returns errors."""
    cfg = config.load("oi")
    today = today or date.today()
    n = n or cfg["history_days"] + 1          # +1 so the oldest shown day has a prior day for changes
    only = {t for s in config.sectors().values() if s.get("exchange", "NSE").lower() == exchange for t in s["tickers"]}
    if exchange == "nse":
        only |= {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}
    snaps, errors = [], []
    with _LOCKS[exchange]:
        skip = _no_file_days(exchange)
        for back in range(cfg["max_lookback_calendar_days"]):
            if len(snaps) >= n:
                break
            day = today - timedelta(days=back)
            if day.weekday() >= 5 or day.isoformat() in skip:
                continue
            snap = load(exchange, day)
            if snap is None:
                try:
                    rows = FETCH[exchange](day)
                except Exception as exc:
                    errors.append(f"{day}: {type(exc).__name__}: {str(exc)[:120]}")
                    if len(errors) >= 3:      # source is down; stop hammering it
                        break
                    continue
                if rows is None:
                    _mark_no_file(exchange, day, today)
                    continue
                symbols = parse.aggregate(rows, only)
                save(exchange, day, symbols)
                snap = {"date": day.isoformat(), "symbols": symbols}
                log.info("oi: stored %s %s (%d symbols)", exchange, day, len(symbols))
            snaps.append(snap)
        prune(exchange, today)
    return list(reversed(snaps)), errors
