"""Market-wide position limit (MWPL) utilisation per stock, from NSE's daily combined-OI file, and the
"approaching F&O ban" watchlist built from it.

A stock enters the F&O ban when OI exceeds 95% of MWPL at day end (no fresh positions next day), and leaves
when it falls below 80%. Since SEBI's 2025 changes the test uses delta-based Future Equivalent OI; files that
carry that column use it, older files use plain OI.
"""
from __future__ import annotations

import csv
import io
import zipfile
from datetime import date

from fetchers.base import get, session

URL = "https://nsearchives.nseindia.com/archives/nsccl/mwpl/combineoi_{d:%d%m%Y}.zip"
BAN, EXIT = 0.95, 0.80


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def parse(text: str) -> list[dict]:
    """Rows of the combineoi CSV (old or new column set) -> per-symbol utilisation."""
    reader = csv.reader(io.StringIO(text))
    header = [h.strip().lower() for h in next(reader, [])]
    idx = {h: i for i, h in enumerate(header)}
    need = ("date", "nse symbol", "mwpl", "open interest")
    if not all(k in idx for k in need):
        raise ValueError(f"unexpected combineoi columns: {header}")
    fe = idx.get("future equivalent open interest")
    lim = idx.get("limit for next day")
    out = []
    for r in reader:
        if len(r) < len(header) or not r[idx["nse symbol"]].strip():
            continue
        mw, oi = _num(r[idx["mwpl"]]), _num(r[idx["open interest"]])
        feq = _num(r[fe]) if fe is not None else None
        basis = feq if feq is not None else oi
        limit = r[lim].strip() if lim is not None else ""
        out.append({
            "date": _iso(r[idx["date"]]), "symbol": r[idx["nse symbol"]].strip().upper(),
            "mwpl": mw, "oi": oi, "futeq_oi": feq,
            "u": round(basis / mw, 5) if basis is not None and mw else None,
            "no_fresh": limit.lower().startswith("no fresh"),
        })
    return out


def _iso(s: str) -> str:
    from datetime import datetime
    s = s.strip()
    for fmt in ("%d-%b-%Y", "%d-%b-%y"):          # a few 2017-18 files use two-digit years
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"unrecognised date in combineoi: {s!r}")


def fetch_day(day: date) -> list[dict] | None:
    """None when NSE has no file for the day (holiday, or not published yet)."""
    sess = session()
    sess.headers.update({"Referer": "https://www.nseindia.com/"})
    try:
        resp = get(sess, URL.format(d=day))
    except Exception as exc:
        if getattr(getattr(exc, "response", None), "status_code", None) == 404:
            return None
        raise
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        return parse(z.read(name).decode("utf-8", errors="replace"))


def sessions_to(target: float, series: list[float]) -> float | None:
    """Sessions until `series` reaches `target` at its recent pace (slope of the last up to 5 points)."""
    pts = [x for x in series if x is not None][-5:]
    if len(pts) < 2:
        return None
    n = len(pts)
    xm, ym = (n - 1) / 2, sum(pts) / n
    slope = sum((i - xm) * (y - ym) for i, y in enumerate(pts)) / sum((i - xm) ** 2 for i in range(n))
    if pts[-1] >= target:
        return 0.0
    return (target - pts[-1]) / slope if slope > 0 else None


def watchlist(history: dict[str, list[dict]], cfg: dict) -> dict:
    """history: symbol -> rows sorted oldest first (each with date, u, no_fresh).
    Returns {"date", "banned": [...], "watch": [...]} for the newest date."""
    watch_level = cfg.get("watch_level", 0.80)
    alert_level = cfg.get("alert_level", 0.60)
    rising_days = cfg.get("rising_days", 3)
    horizon = cfg.get("project_sessions", 3)
    latest = max((rows[-1]["date"] for rows in history.values() if rows), default=None)
    banned, watch = [], []
    for sym, rows in history.items():
        if not rows or rows[-1]["date"] != latest or rows[-1]["u"] is None:
            continue
        us = [r["u"] for r in rows]
        u = us[-1]
        chg = lambda k: round(u - us[-1 - k], 4) if len(us) > k and us[-1 - k] is not None else None
        rec = {"symbol": sym, "u": u, "chg_1d": chg(1), "chg_5d": chg(5),
               "series": [[r["date"], r["u"]] for r in rows]}
        if rows[-1]["no_fresh"]:
            days = 0
            for r in reversed(rows):
                if not r["no_fresh"]:
                    break
                days += 1
            banned.append({**rec, "days_in_ban": days, "to_exit": round(u - EXIT, 4)})
            continue
        recent = [x for x in us[-(rising_days + 1):] if x is not None]
        rising = len(recent) == rising_days + 1 and all(b > a for a, b in zip(recent, recent[1:]))
        eta = sessions_to(BAN, us)
        if u >= watch_level or (u >= alert_level and rising and eta is not None and eta <= horizon):
            watch.append({**rec, "rising": rising, "sessions_to_ban": None if eta is None else round(eta, 1)})
    banned.sort(key=lambda r: -r["u"])
    watch.sort(key=lambda r: -r["u"])
    return {"date": latest, "banned": banned, "watch": watch}
