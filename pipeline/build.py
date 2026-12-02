"""Normalise, classify, score, rank; write data/items.json and the self-contained web/dashboard.html."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from . import classify, config, direction, score

DATA_TOKEN = "/*__RADAR_DATA__*/null"


def dedupe(raw_items: list[dict]) -> list[dict]:
    """Drops repeats of the same document. Many regulator links are generic landing pages,
    so the URL alone is not a safe key; combine it with the title."""
    seen, out = set(), []
    for it in raw_items:
        url = (it.get("url") or "").rstrip("/").lower()
        keys = {(url, it["title"].lower()[:120]), (it["source"], it["title"].lower()[:120])}
        if keys & seen:
            continue
        seen |= keys
        out.append(it)
    return out


def suppressed(raw: dict, src_cfg: dict) -> bool:
    """True when a source's `suppress` rules say this item is routine noise (e.g. NSE stock F&O inclusions)."""
    rule = src_cfg.get("suppress")
    if not rule:
        return False
    text = f"{raw['title']} {raw.get('summary', '')}".lower()
    if any(re.search(p, text) for p in rule.get("keep_if", [])):
        return False
    return any(re.search(p, text) for p in rule.get("patterns", []))


def process(raw_items: list[dict], sources_cfg: dict, today: date) -> tuple[list[dict], list[dict], list[dict]]:
    """Returns (scored, unassigned, hidden). Hidden items matched a source's suppress rules."""
    max_age = config.load("scoring")["max_age_days"]
    scored, unassigned, hidden = [], [], []
    for raw in dedupe(raw_items):
        src_cfg = sources_cfg.get(raw["source"], {})
        if suppressed(raw, src_cfg):
            hidden.append({"source": raw["source"], "title": raw["title"], "date": raw.get("date"),
                           "reason": src_cfg["suppress"].get("reason", "Suppressed by source rule")})
            continue
        item = classify.classify(raw, src_cfg)
        if item is None:
            continue
        if item.get("date") and (today - date.fromisoformat(item["date"])).days > max_age:
            continue
        item.update(score.score(item, src_cfg, today))
        item["horizon"] = score.horizon(item, today)
        item["impact"] = direction.assess(item)
        item["source_name"] = raw.get("source_label") or src_cfg.get("name", raw["source"])
        item["impact_terms"] = [t for t, _ in item["impact_terms"]]
        for k in ("stage_hint", "sectors_hint", "impact_boost", "impact_override", "source_label", "lag_as", "lag_days"):
            item.pop(k, None)
        (scored if item["sectors"] else unassigned).append(item)
    scored.sort(key=lambda i: -i["score"])
    return scored, unassigned, hidden


def assemble(scored, unassigned, status, mode: str, today: date, hidden=None) -> dict:
    top_n = config.load("scoring")["top_n_per_sector"]
    lags = config.load("lags")
    sectors = []
    for sid, s in config.sectors().items():
        members = [i for i in scored if sid in i["sectors"]]
        sectors.append({
            "id": sid, "name": s["name"], "weight": s["weight"],
            "tickers": list(s["tickers"].keys()),
            "item_ids": [i["id"] for i in members],
            "top_ids": [i["id"] for i in members[:top_n]],
        })
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "as_of": today.isoformat(),
        "mode": mode,
        "buckets": [lbl for _, lbl in lags["buckets"]],
        "weights": config.load("scoring")["weights"],
        "sources_status": status,
        "companies": direction.companies(),
        "sectors": sectors,
        "items": scored,
        "unassigned": unassigned,
        "hidden": hidden or [],
        "universe_diff": _universe_diff(),
    }


def _universe_diff() -> dict | None:
    p = config.ROOT / "data" / "universe_diff.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def write(payload: dict) -> tuple[str, str]:
    root = config.ROOT
    data_path = root / "data" / "items.json"
    data_path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    template = (root / "web" / "template.html").read_text(encoding="utf-8")
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html_path = root / "web" / "dashboard.html"
    html_path.write_text(template.replace(DATA_TOKEN, blob), encoding="utf-8")
    return str(data_path), str(html_path)
