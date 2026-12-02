"""Live dependency tests: each one hits a real external source the daily job depends on.

Run:  pytest -m live tests/live
Each test is tagged with the dashboard dataset it protects; conftest.py writes the outcomes to
data/status/live_tests.json, and any failure is called out on the home page as "<dataset> data is not available".
"""
from __future__ import annotations

import importlib
from datetime import date, timedelta

import pytest

from fetchers.base import session
from news import extract, search
from oi import options, parse, sources
from pipeline import config

pytestmark = pytest.mark.live
FETCHERS = {"rss": "fetchers.rss", "html_list": "fetchers.html_list", "nse": "fetchers.nse", "openfda": "fetchers.openfda"}
LIVE_SOURCES = {sid: c for sid, c in config.load("sources")["sources"].items()
                if c.get("enabled", True) and c["type"] in FETCHERS}


def _weekdays_back(n: int = 6):
    d = date.today()
    while n:
        if d.weekday() < 5:
            yield d
            n -= 1
        d -= timedelta(days=1)


@pytest.fixture(scope="session")
def bhavcopy():
    """Latest published NSE F&O bhavcopy: (day, rows). Today's file may not be out yet, so look back a few days."""
    errors = []
    for day in _weekdays_back():
        try:
            rows = sources.nse_rows(day)
        except Exception as exc:
            errors.append(f"{day}: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        if rows:
            return day, rows
    pytest.fail("No NSE F&O bhavcopy downloadable in the last 6 weekdays. " + " | ".join(errors[:2]))


# ---------- regulatory sources ----------

@pytest.mark.parametrize("sid", sorted(LIVE_SOURCES))
def test_source(sid, request):
    cfg = LIVE_SOURCES[sid]
    request.node.user_properties.append(("dataset", f"Regulatory events: {cfg['name']}"))
    cfg = {**cfg, "_universe": sorted(config.nse_universe()), "_root": str(config.ROOT)}
    items = importlib.import_module(FETCHERS[cfg["type"]]).fetch(sid, cfg)
    assert isinstance(items, list)
    for it in items[:20]:
        assert it.get("title"), f"item without title: {it}"


# ---------- NSE bhavcopy: OI, option prices, IV ----------

@pytest.mark.dataset("Open interest (NSE)")
def test_nse_bhavcopy(bhavcopy):
    day, rows = bhavcopy
    kinds = {str(r.get("FinInstrmTp") or r.get("INSTRUMENT") or "").upper() for r in rows}
    assert kinds & parse.FUT, f"no futures rows in {day} bhavcopy"
    assert kinds & parse.OPT, f"no option rows in {day} bhavcopy"
    agg = parse.aggregate(rows, {"NIFTY", "RELIANCE"})
    for sym in ("NIFTY", "RELIANCE"):
        assert agg.get(sym, {}).get("fut_oi"), f"no futures OI for {sym} on {day}"


@pytest.mark.dataset("Option prices")
@pytest.mark.parametrize("symbol", ["NIFTY", "RELIANCE"])
def test_option_chain(bhavcopy, symbol):
    day, rows = bhavcopy
    ch = options.chains(rows, day, config.load("oi").get("risk_free_rate", 0.065), {symbol}).get(symbol, {})
    assert set(ch) == {"current", "next"}, f"{symbol}: expected current and next monthly expiry, got {sorted(ch)}"
    for kind, c in ch.items():
        window, atm = options.atm_window(c["strikes"], c["underlying"])
        assert atm is not None, f"{symbol} {kind}: no underlying price"
        assert len(window) >= 10, f"{symbol} {kind} ({c['expiry']}): only {len(window)} strikes around ATM"
        priced = [s for s in window if s.get("C", {}).get("price") and s.get("P", {}).get("price")]
        assert len(priced) >= 8, f"{symbol} {kind}: only {len(priced)} of {len(window)} strikes have call and put prices"


@pytest.mark.dataset("Implied volatility")
@pytest.mark.parametrize("symbol", ["NIFTY", "RELIANCE"])
def test_iv(bhavcopy, symbol):
    day, rows = bhavcopy
    ch = options.chains(rows, day, config.load("oi").get("risk_free_rate", 0.065), {symbol})[symbol]
    for kind, c in ch.items():
        window, atm = options.atm_window(c["strikes"], c["underlying"])
        row = next(s for s in window if s["strike"] == atm)
        for side in ("C", "P"):
            iv = row.get(side, {}).get("iv")
            assert iv is not None and 0.01 < iv < 2.0, f"{symbol} {kind} ATM {side} IV = {iv}"


@pytest.mark.dataset("Open interest (MCX)")
@pytest.mark.skipif("mcx" not in config.oi_exchanges(), reason="MCX market data is off (config/oi.yaml)")
def test_mcx():
    errors = []
    for day in _weekdays_back(4):
        try:
            rows = sources.mcx_rows(day)
        except Exception as exc:
            errors.append(f"{day}: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        if rows:
            return
    pytest.fail("No MCX bhavcopy in the last 4 weekdays. " + " | ".join(errors[:2]))


@pytest.mark.dataset("MWPL utilisation")
def test_mwpl():
    from oi import mwpl
    errors = []
    for day in _weekdays_back():
        try:
            rows = mwpl.fetch_day(day)
        except Exception as exc:
            errors.append(f"{day}: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        if rows:
            assert len(rows) > 100, f"only {len(rows)} stocks in the MWPL file for {day}"
            assert sum(r["u"] is not None for r in rows) > 100
            return
    pytest.fail("No NSE MWPL (combineoi) file in the last 6 weekdays. " + " | ".join(errors[:2]))


# ---------- news ----------

@pytest.mark.dataset("News")
def test_google_news():
    arts = search.search_google('"Reliance Industries"')
    assert arts, "Google News returned no whitelisted articles for Reliance Industries"


@pytest.mark.dataset("News (article text)")
def test_article_text():
    sess = session()
    feeds = config.load("news")["publisher_feeds"]
    urls = []
    for url in feeds:
        try:
            urls += [a["url"] for a in search._parse_rss(sess.get(url, timeout=20).content, google=False)][:3]
        except Exception:
            continue
        if len(urls) >= 6:
            break
    assert urls, "No publisher RSS feed returned articles"
    assert any(len(extract.fetch_body(u)[0]) > 200 for u in urls), f"Could not extract article text from {len(urls)} articles"
