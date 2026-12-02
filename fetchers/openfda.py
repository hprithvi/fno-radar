"""USFDA drug enforcement reports (recalls) for Indian firms via the free openFDA API.

Warning letters and import alerts are not in openFDA; add those via manual/manual_items.csv.
"""
from __future__ import annotations

from datetime import date, timedelta

from .base import get, log, make_item, parse_date, session


def fetch(source_id: str, cfg: dict) -> list[dict]:
    end = date.today()
    start = end - timedelta(days=cfg.get("lookback_days", 120))
    search = f'country:"India"+AND+report_date:[{start:%Y%m%d}+TO+{end:%Y%m%d}]'
    url = f"{cfg['url']}?search={search}&limit=100&sort=report_date:desc"
    data = get(session(), url).json()
    items = []
    for r in data.get("results", []):
        firm = r.get("recalling_firm", "Unknown firm")
        reason = (r.get("reason_for_recall") or "").strip()
        klass = r.get("classification", "")
        title = f"USFDA {klass} recall: {firm} - {reason[:140]}"
        summary = f"{r.get('product_description', '')[:300]} Status: {r.get('status', '')}."
        link = f"https://www.accessdata.fda.gov/scripts/ires/index.cfm?Event={r.get('event_id', '')}"
        rd = r.get("report_date", "")
        iso = f"{rd[:4]}-{rd[4:6]}-{rd[6:8]}" if len(rd) == 8 else parse_date(rd)
        items.append(make_item(source_id, title, link, iso, summary, stage_hint="enforcement",
                               impact_boost=0.2 if klass == "Class I" else 0.0))
    log.info("openfda: %d Indian recall records", len(items))
    return items
