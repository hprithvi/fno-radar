"""Daily job after events are scored: open interest, option chains + IV, company news, history and status.

Everything the app shows is written here; the app never fetches anything itself.
  <data>/latest/oi.json        {symbol: OI summary + 20-day history}
  <data>/latest/news.json      {ticker: news result}
  <data>/history/<dataset>/<day>.parquet   (events, oi, options, news, status)
  <data>/status.json           per-dataset availability, shown on the home page
"""
from __future__ import annotations

import csv
import json
import logging
import time
from datetime import date, datetime
from pathlib import Path

from history import store as history
from news.service import get_news
from oi import mwpl, options, service, sources, store
from pipeline import config, direction

log = logging.getLogger("fno-radar")
INDICES = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"]
SAMPLE_BHAVCOPY = config.ROOT / "fixtures" / "sample_bhavcopy.csv"
LIVE_TESTS = config.ROOT / "data" / "status" / "live_tests.json"


def _rec(dataset: str, ok: bool, message: str | None = None) -> dict:
    return {"dataset": dataset, "ok": ok, "message": message, "source": "daily job"}


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _symbols(exchange: str) -> set[str]:
    out = {t for s in config.sectors().values() if s.get("exchange", "NSE").lower() == exchange for t in s["tickers"]}
    return out | (set(INDICES) if exchange == "nse" else set())


# ---------- open interest ----------

def run_oi(today: date, sample: bool) -> tuple[dict, list[dict], str | None]:
    """Returns ({symbol: summary}, status records, latest NSE trading day)."""
    summaries, status, nse_day, by_day = {}, [], None, {}
    for ex, label in (("nse", "Open interest (NSE)"), ("mcx", "Open interest (MCX)")):
        if ex not in config.oi_exchanges():
            continue
        syms = _symbols(ex)
        if sample:
            for sym in syms:
                summaries[sym] = {"exchange": ex.upper(), "synthetic": True,
                                  **service.summarise(sym, service._synthetic(sym, today), ex)}
            status.append(_rec(label, True, "Sample mode: synthetic open interest"))
            continue
        snaps, errors = store.ensure_history(ex, today)
        for sym in syms:
            s = service.summarise(sym, snaps, ex)
            if s["latest"]:
                summaries[sym] = {"exchange": ex.upper(), **s}
        for snap in snaps:
            by_day.setdefault(snap["date"], []).extend(
                {"date": snap["date"], "exchange": ex.upper(), "symbol": sym, **m} for sym, m in snap["symbols"].items())
        latest = snaps[-1]["date"] if snaps else None
        if ex == "nse":
            nse_day = latest
        stale = latest is None or (today - date.fromisoformat(latest)).days > 4
        if latest:
            msg = f"latest data {latest}" + (f"; errors: {'; '.join(errors[:2])}" if errors else "")
        else:
            msg = "; ".join(errors[:2]) or "no bhavcopy downloaded"
        if stale and ex == "mcx":
            log.warning("MCX: %s", msg)
            msg = ("MCX blocks automated downloads (HTTP 403). Save the day's bhavcopy CSV from mcxindia.com "
                   "as data/oi/mcx/inbox/YYYY-MM-DD.csv and commit it")
        status.append(_rec(label, not stale, msg))
    newest = max(by_day, default=None)
    for day, rows in by_day.items():   # backfill days not yet in Parquet; always refresh the newest
        if day == newest or not history.has("oi", day):
            history.write("oi", day, rows)
    return summaries, status, nse_day


# ---------- option chains ----------

def run_options(nse_day: str | None, sample: bool) -> tuple[list[dict], list[dict]]:
    cfg = config.load("oi")
    if sample:
        with SAMPLE_BHAVCOPY.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        nse_day = rows[0]["TradDt"]
    elif nse_day is None:
        msg = "no NSE bhavcopy available"
        return [], [_rec("Option prices", False, msg), _rec("Implied volatility", False, msg)]
    else:
        try:
            rows = sources.nse_rows(date.fromisoformat(nse_day))
        except Exception as exc:
            msg = f"bhavcopy {nse_day}: {type(exc).__name__}: {str(exc)[:150]}"
            return [], [_rec("Option prices", False, msg), _rec("Implied volatility", False, msg)]
    day = date.fromisoformat(nse_day)
    ch = options.chains(rows or [], day, cfg.get("risk_free_rate", 0.065), _symbols("nse"), cfg.get("strike_band", 0.25))
    flat = options.flatten(day, ch)
    history.write("options", nse_day, flat)

    both = sum(1 for k in ch.values() if set(k) == {"current", "next"})
    atm_legs = atm_iv = 0
    for kinds in ch.values():
        for c in kinds.values():
            window, atm = options.atm_window(c["strikes"], c["underlying"])
            for s in window:
                if s["strike"] == atm:
                    for side in ("C", "P"):
                        if side in s:
                            atm_legs += 1
                            atm_iv += s[side]["iv"] is not None
    status = [_rec("Option prices", both > 0, f"{nse_day}: {both} symbols with current and next monthly expiry"
                   if both else f"{nse_day}: no option chains found in the bhavcopy")]
    share = atm_iv / atm_legs if atm_legs else 0
    status.append(_rec("Implied volatility", share >= 0.5, f"{nse_day}: IV solved for {atm_iv} of {atm_legs} ATM options"))
    return flat, status


# ---------- MWPL utilisation and the approaching-ban watchlist ----------

SAMPLE_MWPL = config.ROOT / "fixtures" / "combineoi_new.csv"


def run_mwpl(today: date, sample: bool, oi_summ: dict) -> tuple[dict, list[dict]]:
    cfg = config.load("oi").get("ban_watch", {})
    want = cfg.get("history_days", 10)
    days: list[tuple[str, list[dict]]] = []
    errors = []
    if sample:
        rows = mwpl.parse(SAMPLE_MWPL.read_text(encoding="utf-8"))
        days = [(rows[0]["date"], rows)]
    else:
        d, tries = today, 0
        while len(days) < want and tries < want * 2 + 6:
            tries += 1
            if d.weekday() < 5:
                key = d.isoformat()
                if history.has("mwpl", key):
                    days.append((key, history.load("mwpl", key, key).to_dict("records")))
                else:
                    try:
                        rows = mwpl.fetch_day(d)
                    except Exception as exc:
                        errors.append(f"{key}: {type(exc).__name__}: {str(exc)[:120]}")
                        rows = None
                        if len(errors) >= 3:
                            break
                    if rows:
                        history.write("mwpl", key, rows)
                        days.append((key, rows))
            d = date.fromordinal(d.toordinal() - 1)
    days.sort()
    by_sym: dict[str, list[dict]] = {}
    for _, rows in days:
        for r in rows:
            by_sym.setdefault(r["symbol"], []).append(r)
    wl = mwpl.watchlist(by_sym, cfg)
    for rec in wl["banned"] + wl["watch"]:          # add price move and buildup from the OI step
        lt = (oi_summ.get(rec["symbol"]) or {}).get("latest") or {}
        rec["price_chg_pct"] = lt.get("price_chg_pct")
        rec["buildup"] = (lt.get("buildup") or {}).get("label")
    wl["series"] = {s: [[r["date"], r["u"]] for r in rows] for s, rows in by_sym.items()}
    latest = days[-1][0] if days else None
    ok = latest is not None and (sample or (today - date.fromisoformat(latest)).days <= 4)
    msg = (f"{latest}: {len(wl['banned'])} in ban, {len(wl['watch'])} approaching" if latest
           else "; ".join(errors[:2]) or "no MWPL file downloaded")
    return wl, [_rec("MWPL utilisation", ok, msg)]


# ---------- news ----------

def news_tickers(payload: dict) -> list[str]:
    floor = config.load("news").get("min_event_score", 75)
    seen = []
    for it in payload["items"]:
        if it["score"] >= floor:
            for c in it.get("impact", {}).get("companies", []):
                if c["ticker"] not in seen:
                    seen.append(c["ticker"])
    return seen


def run_news(payload: dict, today: date, sample: bool) -> tuple[dict, list[dict]]:
    tickers = news_tickers(payload)
    if sample:
        return {}, [_rec("News", True, "Sample mode: news not collected")]
    comp = direction.companies()
    out, failed = {}, []
    for t in tickers:
        name = comp.get(t, {}).get("name", t)
        item = {"id": f"co-{t}", "title": name, "summary": "", "tickers": [t], "impact_terms": []}
        try:
            res = get_news(item, today=today)
        except Exception as exc:
            res = {"articles": [], "summary": [], "errors": [f"{type(exc).__name__}: {str(exc)[:150]}"]}
        res["collected_at"] = time.strftime("%Y-%m-%d %H:%M")
        out[t] = res
        if res.get("errors") and not res.get("articles"):
            failed.append(t)
    ok = not tickers or len(failed) < len(tickers)
    first_err = next((out[t]["errors"][0] for t in failed if out[t].get("errors")), None)
    msg = f"{len(tickers) - len(failed)} of {len(tickers)} companies collected" + (f"; e.g. {first_err}" if first_err else "")
    return out, [_rec("News", ok, msg)]


# ---------- history rows for events and news ----------

def event_rows(payload: dict) -> list[dict]:
    rows = []
    for it in payload["items"] + payload.get("unassigned", []):
        rows.append({"date": payload["as_of"], "id": it["id"], "title": it["title"], "source": it["source"],
                     "source_name": it.get("source_name"), "url": it.get("url"), "published": it.get("date"),
                     "stage": it.get("stage"), "score": it["score"],
                     **{f"c_{k}": v for k, v in it.get("components", {}).items()},
                     "sectors": ";".join(it.get("sectors", [])), "tickers": ";".join(it.get("tickers", [])),
                     "direction": it.get("impact", {}).get("overall", {}).get("direction")})
    return rows


def news_rows(day: str, news: dict) -> list[dict]:
    return [{"date": day, "ticker": t, "title": a.get("title"), "url": a.get("url"), "publisher": a.get("publisher"),
             "published": a.get("published"), "summary_json": json.dumps(r.get("summary", []), ensure_ascii=False)}
            for t, r in news.items() for a in r.get("articles", [])]


# ---------- status ----------

def merge_status(pipeline: list[dict], live_path: Path = LIVE_TESTS, max_age_hours: float = 24) -> list[dict]:
    """The daily job's own result wins for a dataset; live-test results fill in datasets it doesn't cover."""
    out = {r["dataset"]: r for r in pipeline}
    if live_path.exists() and time.time() - live_path.stat().st_mtime < max_age_hours * 3600:
        off = {f"Open interest ({ex.upper()})" for ex in ("nse", "mcx") if ex not in config.oi_exchanges()}
        for r in json.loads(live_path.read_text(encoding="utf-8")).get("results", []):
            if r["dataset"] not in out and r["dataset"] not in off:
                out[r["dataset"]] = {"dataset": r["dataset"], "ok": r["ok"], "message": r.get("message"), "source": "live test"}
    return sorted(out.values(), key=lambda r: (r["ok"], r["dataset"]))


def run(payload: dict, today: date, sample: bool) -> list[dict]:
    data = config.data_dir()
    status = [_rec(f"Regulatory events: {s['name']}", s["ok"], s.get("error") or f"{s['count']} items")
              for s in payload["sources_status"]]

    oi_summ, st, nse_day = run_oi(today, sample)
    status += st
    _write_json(data / "latest" / "oi.json", oi_summ)

    _, st = run_options(nse_day, sample)
    status += st

    wl, st = run_mwpl(today, sample, oi_summ)
    status += st
    _write_json(data / "latest" / "mwpl.json", wl)

    news, st = run_news(payload, today, sample)
    status += st
    _write_json(data / "latest" / "news.json", news)

    day = payload["as_of"]
    history.write("events", day, event_rows(payload))
    history.write("news", day, news_rows(day, news))
    merged = merge_status(status) if not sample else sorted(status, key=lambda r: (r["ok"], r["dataset"]))
    history.write("status", day, [{"date": day, **r} for r in merged])
    _write_json(data / "status.json", {"generated_at": datetime.now().isoformat(timespec="seconds"),
                                       "as_of": day, "nse_trading_day": nse_day, "datasets": merged})
    bad = [r["dataset"] for r in merged if not r["ok"]]
    log.info("daily: %d datasets, %d unavailable%s", len(merged), len(bad), f": {', '.join(bad)}" if bad else "")
    return merged
