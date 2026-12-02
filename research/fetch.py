"""One-time download of NSE archives for the ban study (2017 -> today). Resumable: files already cached
(or known holidays) are skipped. Polite: a few requests at a time, with retries.

  python -m research.fetch [--start 2017-01-01] [--end YYYY-MM-DD]

Cache (git-ignored): research/cache/{secban,mwpl,cm}/YYYYMMDD.csv and research/cache/missing.json
  secban: the ban list for that trade date (published the evening before)
  mwpl:   NSE combined OI file (MWPL, OI, FutEq OI) at that day's close
  cm:     cash-market EQ series: symbol, open, close, prevclose (prevclose is corporate-action adjusted)
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fetchers.base import session  # noqa: E402

CACHE = ROOT / "research" / "cache"
MISSING = CACHE / "missing.json"
A = "https://nsearchives.nseindia.com"
_lock = threading.Lock()
_local = threading.local()


def _sess():
    if not hasattr(_local, "s"):
        _local.s = session()
        _local.s.headers.update({"Referer": "https://www.nseindia.com/"})
    return _local.s


def _get(url: str) -> bytes | None:
    for attempt in range(4):
        try:
            r = _sess().get(url, timeout=30)
        except requests.RequestException:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 404:
            return None
        if r.status_code == 200:
            return r.content
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"failed: {url}")


def _unzip_csv(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        return z.read(name).decode("utf-8", errors="replace")


def secban(d: date) -> str | None:
    b = _get(f"{A}/archives/fo/sec_ban/fo_secban_{d:%d%m%Y}.csv")
    return b.decode("utf-8", errors="replace") if b else None


def mwpl(d: date) -> str | None:
    b = _get(f"{A}/archives/nsccl/mwpl/combineoi_{d:%d%m%Y}.zip")
    return _unzip_csv(b) if b else None


def cm(d: date) -> str | None:
    """Cash bhavcopy reduced to EQ-series rows: symbol,open,close,prevclose."""
    if d >= date(2024, 7, 1):
        b = _get(f"{A}/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip")
        if b:
            rows = csv.DictReader(io.StringIO(_unzip_csv(b)))
            keep = [(r["TckrSymb"], r["OpnPric"], r["ClsPric"], r["PrvsClsgPric"]) for r in rows if r.get("SctySrs") == "EQ"]
            return _rows(keep)
    b = _get(f"{A}/content/historical/EQUITIES/{d:%Y}/{d.strftime('%b').upper()}/cm{d.strftime('%d%b%Y').upper()}bhav.csv.zip")
    if not b:
        return None
    rows = csv.DictReader(io.StringIO(_unzip_csv(b)))
    keep = [(r["SYMBOL"], r["OPEN"], r["CLOSE"], r["PREVCLOSE"]) for r in rows if r.get("SERIES", "").strip() == "EQ"]
    return _rows(keep)


def _rows(rows) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["symbol", "open", "close", "prevclose"])
    w.writerows(rows)
    return out.getvalue()


KINDS = {"secban": secban, "mwpl": mwpl, "cm": cm}


def run(start: date, end: date, workers: int = 4) -> None:
    for k in KINDS:
        (CACHE / k).mkdir(parents=True, exist_ok=True)
    missing = set(json.loads(MISSING.read_text())) if MISSING.exists() else set()
    jobs = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            for k in KINDS:
                key = f"{k}/{d:%Y%m%d}"
                if key not in missing and not (CACHE / f"{key}.csv").exists():
                    jobs.append((k, d, key))
        d += timedelta(days=1)
    print(f"{len(jobs)} files to fetch", flush=True)
    done = [0]

    def work(job):
        k, d, key = job
        try:
            text = KINDS[k](d)
        except Exception as exc:
            print(f"ERROR {key}: {exc}", flush=True)
            return
        with _lock:
            if text is None:
                missing.add(key)
            else:
                (CACHE / f"{key}.csv").write_text(text, encoding="utf-8")
            done[0] += 1
            if done[0] % 250 == 0:
                MISSING.write_text(json.dumps(sorted(missing)))
                print(f"{done[0]}/{len(jobs)} ({d})", flush=True)
        time.sleep(0.15)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, jobs))
    MISSING.write_text(json.dumps(sorted(missing)))
    print(f"done: {done[0]} fetched or marked missing", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2017-01-01")
    ap.add_argument("--end", default=date.today().isoformat())
    a = ap.parse_args()
    run(date.fromisoformat(a.start), date.fromisoformat(a.end))
