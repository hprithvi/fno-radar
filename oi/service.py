"""get_oi(symbol): latest end-of-day OI metrics + history for the company panel."""
from __future__ import annotations

import hashlib
import math
import random
from datetime import date, timedelta

from pipeline import config
from pipeline.direction import companies

from . import parse, store

UNITS = {"nse": "shares (index: units) as reported in the NSE bhavcopy", "mcx": "lots as reported by MCX"}


def _point(day: str, m: dict) -> dict:
    price = m.get("fut_price") or m.get("underlying")
    return {"date": day, "fut_oi": m.get("fut_oi"), "price": price, "pcr": m.get("pcr"),
            "call_oi": m.get("call_oi"), "put_oi": m.get("put_oi")}


def summarise(symbol: str, snaps: list[dict], exchange: str) -> dict:
    series = [(s["date"], s["symbols"][symbol]) for s in snaps if symbol in s.get("symbols", {})]
    if not series:
        return {"latest": None, "history": []}
    day, latest = series[-1]
    prev = series[-2][1] if len(series) > 1 else None
    price = latest.get("fut_price") or latest.get("underlying")
    prev_price = (prev.get("fut_price") or prev.get("underlying")) if prev else latest.get("fut_prev_close")
    price_chg = (price - prev_price) if price is not None and prev_price else None
    oi_chg = (latest["fut_oi"] - prev["fut_oi"]) if prev else latest.get("fut_oi_chg")
    pct = lambda chg, base: round(100 * chg / base, 2) if chg is not None and base else None
    history = [_point(d, m) for d, m in series][-config.load("oi")["history_days"]:]
    return {
        "latest": {**latest, "date": day, "price": price,
                   "price_chg": price_chg, "price_chg_pct": pct(price_chg, prev_price),
                   "oi_chg": oi_chg, "oi_chg_pct": pct(oi_chg, (latest["fut_oi"] - oi_chg) if oi_chg is not None else None),
                   "buildup": parse.buildup(price_chg, oi_chg)},
        "history": history,
    }


def get_oi(symbol: str, sample: bool = False, today: date | None = None) -> dict:
    symbol = symbol.upper()
    comp = companies().get(symbol)
    exchange = config.exchange_of(symbol).lower()
    base = {"symbol": symbol, "name": comp["name"] if comp else symbol, "sector": comp["sector"] if comp else None,
            "exchange": exchange.upper(), "units": UNITS[exchange]}
    if sample:
        snaps, errors = _synthetic(symbol, today or date.today()), []
        base["synthetic"] = True
    else:
        snaps, errors = store.ensure_history(exchange, today)
    return {**base, **summarise(symbol, snaps, exchange), "errors": errors, "days_available": len(snaps)}


def _synthetic(symbol: str, today: date) -> list[dict]:
    """Deterministic fake series for demo mode only. Clearly flagged as synthetic in the UI."""
    rnd = random.Random(int(hashlib.md5(symbol.encode()).hexdigest()[:8], 16))
    price, oi = rnd.uniform(200, 4000), rnd.uniform(5e6, 8e7)
    snaps, day = [], today
    while len(snaps) < 21:
        if day.weekday() < 5:
            snaps.append(day)
        day -= timedelta(days=1)
    out = []
    for i, d in enumerate(reversed(snaps)):
        price *= 1 + rnd.gauss(0.0005, 0.015)
        oi *= 1 + rnd.gauss(0.0, 0.03) + 0.01 * math.sin(i / 3)
        call, put = oi * rnd.uniform(1.2, 2.0), oi * rnd.uniform(0.9, 1.6)
        step = 10 ** max(0, int(math.log10(price)) - 1)
        out.append({"date": d.isoformat(), "symbols": {symbol: {
            "fut_oi": round(oi), "fut_oi_chg": None, "fut_price": round(price, 2), "fut_prev_close": None,
            "near_expiry": None, "underlying": round(price * 0.998, 2), "call_oi": round(call), "put_oi": round(put),
            "pcr": round(put / call, 3), "call_wall": round(price * 1.06 / step) * step,
            "put_wall": round(price * 0.94 / step) * step, "fut_volume": None}}})
    return out
