"""Rule-based classification: pipeline stage, sectors, tickers, impact terms. Fully offline."""
from __future__ import annotations

import re
from functools import lru_cache

from . import config


@lru_cache(maxsize=None)
def _stage_rules():
    return [(stage, re.compile(rx)) for stage, rx in config.load("scoring")["stage_patterns"]]


@lru_cache(maxsize=None)
def _sector_rules():
    rules = {}
    for sid, s in config.sectors().items():
        rules[sid] = [re.compile(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])") for k in s["keywords"]]
    return rules


@lru_cache(maxsize=None)
def _alias_rules():
    """(ticker, sector, compiled regex). Short all-caps aliases match case-sensitively to avoid false hits."""
    out = []
    for sid, s in config.sectors().items():
        for ticker, names in s["tickers"].items():
            for alias in {a.strip() for a in names.split("|") if len(a.strip()) >= 3}:
                flags = 0 if (alias.isupper() and len(alias) <= 5) else re.IGNORECASE
                out.append((ticker, sid, re.compile(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", flags)))
    return out


@lru_cache(maxsize=None)
def _ticker_sector():
    return {t: sid for sid, s in config.sectors().items() for t in s["tickers"]}


@lru_cache(maxsize=None)
def _impact_rules():
    return [(term, w, re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"))
            for term, w in config.load("scoring")["impact_terms"].items()]


def stage(text: str, hint: str | None = None) -> str:
    if hint:
        return hint
    low = text.lower()
    for name, rx in _stage_rules():
        if rx.search(low):
            return name
    return "news"


def tickers(text: str, given: list[str] | None = None) -> list[str]:
    found = {t for t in (given or []) if t in _ticker_sector()}
    for ticker, _sid, rx in _alias_rules():
        if rx.search(text):
            found.add(ticker)
    return sorted(found)


def sectors(text: str, src_cfg: dict, found_tickers: list[str], hint: list[str] | None = None) -> tuple[list[str], bool]:
    """Returns (sector ids, keyword_matched)."""
    low = text.lower()
    tagged = set(src_cfg.get("default_sectors") or []) | set(hint or [])
    matched = False
    for sid, rules in _sector_rules().items():
        if any(r.search(low) for r in rules):
            tagged.add(sid)
            matched = True
    ts = _ticker_sector()
    for t in found_tickers:
        tagged.add(ts[t])
        matched = True
    if not tagged and src_cfg.get("fallback_sectors"):
        tagged |= set(src_cfg["fallback_sectors"])
    return sorted(tagged), matched


def impact_terms(text: str) -> list[tuple[str, float]]:
    low = text.lower()
    return [(term, w) for term, w, rx in _impact_rules() if rx.search(low)]


def classify(raw: dict, src_cfg: dict) -> dict | None:
    text = f"{raw['title']} {raw.get('summary', '')}"
    tks = tickers(text, raw.get("tickers"))
    secs, matched = sectors(text, src_cfg, tks, raw.get("sectors_hint"))
    if src_cfg.get("require_keyword") and not matched:
        return None
    return {
        **raw,
        "stage": stage(text, raw.get("stage_hint")),
        "tickers": tks,
        "sectors": secs,
        "impact_terms": impact_terms(text),
    }
