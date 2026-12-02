"""Directionality: overall, per impacted sector, and per impacted F&O company. Rule based (config/direction.yaml)."""
from __future__ import annotations

import re
from functools import lru_cache

from . import config


@lru_cache(maxsize=None)
def _rules():
    cfg = config.load("direction")
    rules = [{**r, "_rx": [re.compile(p) for p in r["patterns"]]} for r in cfg["rules"]]
    return rules, cfg["fallback"]


@lru_cache(maxsize=None)
def companies() -> dict:
    """TICKER -> {name, sector}. The primary name is the first alias in sectors.yaml."""
    return {t: {"name": names.split("|")[0].strip(), "sector": sid}
            for sid, s in config.sectors().items() for t, names in s["tickers"].items()}


def match_rule(text: str) -> dict | None:
    low = text.lower()
    rules, _ = _rules()
    return next((r for r in rules if any(rx.search(low) for rx in r["_rx"])), None)


def assess(item: dict) -> dict:
    """Returns {overall, sectors[], companies[]} for a classified item."""
    rule = match_rule(f"{item['title']} {item.get('summary', '')}")
    _, fallback = _rules()
    base = rule or fallback
    overall = {"direction": base["direction"], "reason": base["reason"],
               "confidence": base.get("confidence", "low"), "rule": rule["id"] if rule else None}
    sec_over = (rule or {}).get("sectors", {}) or {}
    tick_over = (rule or {}).get("tickers", {}) or {}
    sectors_cfg = config.sectors()
    comp = companies()

    sector_rows = []
    for sid in item["sectors"]:
        o = sec_over.get(sid, {})
        sector_rows.append({"id": sid, "name": sectors_cfg[sid]["name"],
                            "direction": o.get("direction", overall["direction"]),
                            "reason": o.get("reason", overall["reason"])})

    named = [t for t in item["tickers"] if t in comp]
    named_sectors = {comp[t]["sector"] for t in named}
    company_rows = []
    for t in named:
        company_rows.append(_company(t, "named in the document", comp, sec_over, tick_over, overall))
    for sid in item["sectors"]:                      # sectors with no named company: whole sector exposed
        if sid in named_sectors:
            continue
        for t in sectors_cfg[sid]["tickers"]:
            if t not in named:
                company_rows.append(_company(t, "sector-wide exposure", comp, sec_over, tick_over, overall))
    for t, o in tick_over.items():                    # rule singles out a company that wasn't tagged
        if t in comp and all(c["ticker"] != t for c in company_rows):
            company_rows.append(_company(t, "rule-identified exposure", comp, sec_over, tick_over, overall))
    return {"overall": overall, "sectors": sector_rows, "companies": company_rows}


def _company(t, basis, comp, sec_over, tick_over, overall) -> dict:
    sid = comp[t]["sector"]
    o = tick_over.get(t) or sec_over.get(sid) or {}
    return {"ticker": t, "name": comp[t]["name"], "sector": sid, "basis": basis,
            "direction": o.get("direction", overall["direction"]),
            "reason": o.get("reason") if t in tick_over else None}
