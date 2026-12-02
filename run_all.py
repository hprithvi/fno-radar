#!/usr/bin/env python3
"""F&O Regulatory Radar: fetch -> classify -> score -> data for the Streamlit app.

Usage:
  python run_all.py --daily           # the full daily job: events, OI, option chains + IV, news, history, status
  python run_all.py                   # events only (writes data/items.json)
  python run_all.py --sample --daily  # bundled sample data, no network; writes to sample_data/, never data/
  python run_all.py --only sebi rbi   # fetch a subset of event sources
  python run_all.py --oi              # events + open-interest history only
Then view it:  streamlit run app/streamlit_app.py   (FNO_DATA_DIR=sample_data for the sample)
"""
from __future__ import annotations

import argparse
import importlib
import json
import logging
import sys
import os
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from pipeline import build, config  # noqa: E402

FETCHERS = {"rss": "fetchers.rss", "html_list": "fetchers.html_list", "nse": "fetchers.nse",
            "openfda": "fetchers.openfda", "manual": "fetchers.manual"}


def setup_logging():
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(ROOT / "logs" / "run.log", encoding="utf-8"),
                                  logging.StreamHandler()])
    return logging.getLogger("fno-radar")


def fetch_live(sources: dict, only: list[str] | None, log) -> tuple[list[dict], list[dict]]:
    raw_all, status = [], []
    (ROOT / "raw").mkdir(exist_ok=True)       # git-ignored, so absent on a fresh checkout (e.g. GitHub Actions)
    for sid, cfg in sources.items():
        if not cfg.get("enabled", True) or (only and sid not in only):
            continue
        cfg = {**cfg, "_universe": sorted(config.nse_universe()), "_root": str(ROOT), "_data": str(config.data_dir())}
        t0 = time.time()
        try:
            module = importlib.import_module(FETCHERS[cfg["type"]])
            items = module.fetch(sid, cfg)
            try:   # the raw copy is for debugging only; never fail a source over it
                (ROOT / "raw" / f"{sid}.json").write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
            except OSError as exc:
                log.warning("%s: could not save raw copy: %s", sid, exc)
            raw_all.extend(items)
            status.append({"id": sid, "name": cfg["name"], "ok": True, "count": len(items),
                           "seconds": round(time.time() - t0, 1), "error": None})
        except Exception as exc:  # one broken source never stops the run
            log.error("%s failed: %s", sid, exc)
            status.append({"id": sid, "name": cfg["name"], "ok": False, "count": 0,
                           "seconds": round(time.time() - t0, 1), "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
    return raw_all, status


def fetch_sample(sources: dict) -> tuple[list[dict], list[dict]]:
    raw = json.loads((ROOT / "fixtures" / "sample_raw.json").read_text(encoding="utf-8"))
    for it in raw:
        it["sample"] = True
    status = [{"id": sid, "name": cfg["name"], "ok": True,
               "count": sum(1 for r in raw if r["source"] == sid), "seconds": 0,
               "error": None} for sid, cfg in sources.items()]
    return raw, status


def keep_previous_events(payload: dict, log) -> dict:
    """Every source failed (network down, or the run itself is broken): keep the last good events rather than
    publishing an empty dashboard. The failing sources still show up as unavailable on the home page."""
    prev_path = config.data_dir() / "items.json"
    try:
        prev = json.loads(prev_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return payload
    if not prev.get("items"):
        return payload
    log.error("All sources failed; keeping the %d events from %s", len(prev["items"]), prev.get("as_of"))
    return {**prev, "sources_status": payload["sources_status"], "generated_at": payload["generated_at"],
            "events_from": prev.get("events_from") or prev.get("as_of")}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true", help="use bundled sample data, no network")
    ap.add_argument("--only", nargs="*", help="source ids to fetch (default: all enabled)")
    ap.add_argument("--as-of", help="evaluate scores as of this date (YYYY-MM-DD)")
    ap.add_argument("--note", help="banner text shown at the top of the dashboard")
    ap.add_argument("--oi", action="store_true", help="also download end-of-day open interest (NSE + MCX) history")
    ap.add_argument("--daily", action="store_true", help="full daily job: OI, option chains + IV, news, history, status")
    args = ap.parse_args()
    if args.sample:   # sample output never overwrites real data
        os.environ["FNO_DATA_DIR"] = str(ROOT / "sample_data")

    log = setup_logging()
    sources = config.load("sources")["sources"]
    today = date.fromisoformat(args.as_of) if args.as_of else date.today()

    raw, status = fetch_sample(sources) if args.sample else fetch_live(sources, args.only, log)
    scored, unassigned, hidden = build.process(raw, sources, today)
    payload = build.assemble(scored, unassigned, status, "sample" if args.sample else "live", today, hidden)
    if args.note:
        payload["note"] = args.note
    if not args.sample and not any(x["ok"] for x in status):
        payload = keep_previous_events(payload, log)
    data_path = build.write(payload)

    if args.daily:
        from pipeline import daily
        daily.run(payload, today, args.sample)
    elif args.oi and not args.sample:
        from oi import store
        for ex in config.oi_exchanges():
            snaps, errs = store.ensure_history(ex, today)
            log.info("OI %s: %d snapshots stored%s", ex.upper(), len(snaps), f" | errors: {errs}" if errs else "")

    ok = sum(s["ok"] for s in status)
    log.info("Sources OK: %d/%d | items scored: %d | unassigned: %d | hidden by rule: %d",
             ok, len(status), len(scored), len(unassigned), len(hidden))
    log.info("Wrote %s", data_path)


if __name__ == "__main__":
    main()
