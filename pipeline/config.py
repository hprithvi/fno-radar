"""Loads YAML configs once."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=None)
def load(name: str) -> dict:
    with (ROOT / "config" / f"{name}.yaml").open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def sectors() -> dict:
    return load("sectors")["sectors"]


def universe() -> set[str]:
    return {t for s in sectors().values() for t in s["tickers"]}


def exchange_of(ticker: str) -> str:
    for s in sectors().values():
        if ticker in s["tickers"]:
            return s.get("exchange", "NSE")
    return "NSE"


def nse_universe() -> set[str]:
    return {t for s in sectors().values() if s.get("exchange", "NSE") == "NSE" for t in s["tickers"]}
