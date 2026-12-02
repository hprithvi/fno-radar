"""Relevance score (0-100) and horizon-to-materialise estimation."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta

from dateutil import parser as dparser

from . import config

EFFECTIVE_RX = re.compile(
    r"(?:w\.?\s?e\.?\s?f\.?|with effect from|effective (?:from|date)?|from|starting|commence[sd]? on|by)\s+"
    r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}[/-]\d{1,2}[/-]\d{4}|[A-Za-z]{3,9}\s+\d{4})",
    re.IGNORECASE,
)


def _effective_date(text: str, published: date) -> date | None:
    """First explicitly stated future date in the text (e.g. 'with effect from 30 Sep 2026')."""
    for m in EFFECTIVE_RX.finditer(text):
        try:
            d = dparser.parse(m.group(1), dayfirst=True, default=datetime.combine(published.replace(day=1), datetime.min.time())).date()
        except (ValueError, OverflowError, TypeError):
            continue
        if d >= published:
            return d
    return None


def horizon(item: dict, today: date) -> dict:
    lags = config.load("lags")
    published = date.fromisoformat(item["date"]) if item.get("date") else today
    text = f"{item['title']} {item.get('summary', '')}"
    stated = _effective_date(text, published)
    lag_src = item.get("lag_as") or item["source"]
    if stated:
        expected, basis = stated, "stated date in document"
    elif item.get("lag_days") is not None:
        expected, basis = published + timedelta(days=item["lag_days"]), "manual estimate in the entry"
    else:
        lag = lags.get("overrides", {}).get(lag_src, {}).get(item["stage"])
        basis = f"typical lag for {lag_src.upper()} {item['stage']}"
        if lag is None:
            lag = lags["defaults"].get(item["stage"], 30)
            basis = f"typical lag for {item['stage']} stage"
        expected = published + timedelta(days=lag)
    days = (expected - today).days
    label = next(lbl for upper, lbl in lags["buckets"] if max(days, 0) <= upper)
    return {"days": days, "expected_date": expected.isoformat(), "bucket": label,
            "overdue": days < 0, "basis": basis}


def score(item: dict, src_cfg: dict, today: date) -> dict:
    sc = config.load("scoring")
    w = sc["weights"]
    sectors = config.sectors()

    stage_c = sc["stage_weights"].get(item["stage"], 0.3)
    source_c = float(src_cfg.get("authority", 0.5))
    sector_w = max((sectors[s]["weight"] for s in item["sectors"] if s in sectors), default=0.0)
    exposure_c = sector_w * (sc["named_ticker_bonus"] if item["tickers"] else sc["sector_only_factor"])
    if "impact_override" in item:
        impact_c = item["impact_override"]
    else:
        impact_c = max(sc["impact_floor"], min(1.0, sum(v for _, v in item["impact_terms"]) + item.get("impact_boost", 0)))
    age = (today - date.fromisoformat(item["date"])).days if item.get("date") else 30
    recency_c = math.pow(0.5, max(age, 0) / sc["recency_half_life_days"])

    comps = {"stage": stage_c, "source": source_c, "exposure": exposure_c, "impact": impact_c, "recency": recency_c}
    total = round(100 * sum(w[k] * comps[k] for k in w), 1)
    contrib = sorted(((k, w[k] * v) for k, v in comps.items()), key=lambda kv: -kv[1])
    terms = ", ".join(t for t, _ in item["impact_terms"][:4])
    rationale = (f"{item['stage'].capitalize()} stage from {src_cfg.get('name', item['source'])}; "
                 f"strongest drivers: {contrib[0][0]} and {contrib[1][0]}"
                 + (f"; impact terms: {terms}" if terms else "")
                 + (f"; names {', '.join(item['tickers'][:6])}" if item["tickers"] else "; sector-level (no ticker named)"))
    return {"score": total, "components": {k: round(v, 3) for k, v in comps.items()},
            "age_days": age, "rationale": rationale}
