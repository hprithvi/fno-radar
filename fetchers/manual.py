"""Manual items: paywalled or non-scrapable sources (NielsenIQ, ISG, CRIF, broker notes, FDA warning letters...).

CSV columns: date,title,url,source_name,sectors,tickers,stage,impact,summary[,lag_as,lag_days]
- lag_as: optional source id whose calibrated lags to use (e.g. cerc, dgtr, sebi, irdai)
- lag_days: optional explicit days-to-materialise estimate (shown as a manual estimate)
- sectors/tickers: semicolon separated (sector ids from config/sectors.yaml)
- stage: optional (final, draft, consultation, ...); impact: optional 0-1 override
"""
from __future__ import annotations

import csv
from pathlib import Path

from .base import make_item, parse_date


def fetch(source_id: str, cfg: dict) -> list[dict]:
    path = Path(cfg.get("_root", ".")) / cfg.get("path", "manual/manual_items.csv")
    if not path.exists():
        return []
    items = []
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if not (row.get("title") or "").strip() or row["title"].lstrip().startswith("#"):
                continue
            split = lambda v: [x.strip() for x in (v or "").split(";") if x.strip()]
            extra = {"sectors_hint": split(row.get("sectors")), "tickers": [t.upper() for t in split(row.get("tickers"))],
                     "source_label": row.get("source_name") or "Manual"}
            if row.get("stage"):
                extra["stage_hint"] = row["stage"].strip().lower()
            if (row.get("lag_as") or "").strip():
                extra["lag_as"] = row["lag_as"].strip().lower()
            if (row.get("lag_days") or "").strip():
                extra["lag_days"] = int(row["lag_days"])
            if row.get("impact"):
                extra["impact_override"] = float(row["impact"])
            items.append(make_item(source_id, row["title"], row.get("url", ""), parse_date(row.get("date")),
                                   row.get("summary", ""), **extra))
    return items
