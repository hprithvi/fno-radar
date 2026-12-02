"""Turn exchange bhavcopy rows into per-symbol OI metrics. Column names are matched loosely so both
NSE's UDiFF format (TckrSymb, OpnIntrst...) and older formats (SYMBOL, OPEN_INT...) work."""
from __future__ import annotations

import re
from collections import defaultdict

ALIASES = {
    "symbol": ["tckrsymb", "symbol"],
    "instrument": ["fininstrmtp", "instrument", "instrumentname", "instrumenttype"],
    "expiry": ["xprydt", "expirydt", "expirydate", "expiry"],
    "strike": ["strkpric", "strikepr", "strikeprice", "strike"],
    "opt": ["optntp", "optiontyp", "optiontype", "opttype"],
    "close": ["clspric", "close", "closeprice", "closingprice"],
    "settle": ["sttlmpric", "settlepr", "settlementprice"],
    "prev_close": ["prvsclsgpric", "previousclose", "prevclose", "previousclosingprice"],
    "underlying": ["undrlygpric", "underlyingvalue", "underlyingprice"],
    "oi": ["opnintrst", "openint", "openinterest", "openinterestlots", "oi"],
    "oi_chg": ["chnginopnintrst", "chginoi", "changeinoi", "changeinopeninterest", "changeinoilots"],
    "volume": ["ttltradgvol", "contracts", "volume", "tradedcontracts", "volumeinlots", "volumelots"],
}
FUT = {"STF", "IDF", "FUTSTK", "FUTIDX", "FUTCOM", "FUTENR", "FUTBLN"}
OPT = {"STO", "IDO", "OPTSTK", "OPTIDX", "OPTFUT", "OPTCOM", "OPTBLN"}


def _norm(k: str) -> str:
    return re.sub(r"[^a-z]", "", k.lower())


def mapper(keys) -> dict:
    normed = {_norm(k): k for k in keys}
    return {field: next((normed[a] for a in alts if a in normed), None) for field, alts in ALIASES.items()}


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _expiry_key(v: str) -> str:
    from dateutil import parser
    try:
        return parser.parse(str(v), dayfirst=not re.match(r"\d{4}-", str(v))).strftime("%Y-%m-%d")
    except (ValueError, OverflowError):
        return str(v)


def aggregate(rows: list[dict], only: set[str] | None = None) -> dict:
    if not rows:
        return {}
    m = mapper(rows[0].keys())
    if not m["symbol"] or not m["oi"] or not m["instrument"]:
        raise ValueError(f"Unrecognised bhavcopy columns: {list(rows[0].keys())[:12]}")
    g = lambda r, f: r.get(m[f]) if m[f] else None
    per = defaultdict(lambda: {"fut": [], "opt": []})
    for r in rows:
        sym = str(g(r, "symbol") or "").strip().upper()
        if not sym or (only and sym not in only):
            continue
        inst = str(g(r, "instrument") or "").strip().upper()
        kind = "fut" if inst in FUT else "opt" if inst in OPT else None
        if kind:
            per[sym][kind].append(r)

    out = {}
    for sym, d in per.items():
        futs = sorted(d["fut"], key=lambda r: _expiry_key(g(r, "expiry")))
        near = futs[0] if futs else None
        fut_oi = sum(_num(g(r, "oi")) or 0 for r in futs)
        fut_chg = sum(_num(g(r, "oi_chg")) or 0 for r in futs)
        calls = [r for r in d["opt"] if str(g(r, "opt") or "").upper().startswith("C")]
        puts = [r for r in d["opt"] if str(g(r, "opt") or "").upper().startswith("P")]
        call_oi = sum(_num(g(r, "oi")) or 0 for r in calls)
        put_oi = sum(_num(g(r, "oi")) or 0 for r in puts)
        near_exp = min((_expiry_key(g(r, "expiry")) for r in d["opt"]), default=None)

        def wall(rs):
            rs = [r for r in rs if _expiry_key(g(r, "expiry")) == near_exp]
            best = max(rs, key=lambda r: _num(g(r, "oi")) or 0, default=None)
            return _num(g(best, "strike")) if best is not None and (_num(g(best, "oi")) or 0) > 0 else None

        price = None
        if near is not None:
            price = _num(g(near, "close")) or _num(g(near, "settle"))
        underlying = next((_num(g(r, "underlying")) for r in futs + d["opt"] if _num(g(r, "underlying"))), None)
        out[sym] = {
            "fut_oi": fut_oi, "fut_oi_chg": fut_chg,
            "fut_price": price, "fut_prev_close": _num(g(near, "prev_close")) if near is not None else None,
            "near_expiry": _expiry_key(g(near, "expiry")) if near is not None else None,
            "underlying": underlying,
            "call_oi": call_oi, "put_oi": put_oi,
            "pcr": round(put_oi / call_oi, 3) if call_oi else None,
            "call_wall": wall(calls), "put_wall": wall(puts),
            "fut_volume": sum(_num(g(r, "volume")) or 0 for r in futs),
        }
    return out


def buildup(price_chg: float | None, oi_chg: float | None) -> dict:
    if price_chg is None or oi_chg is None or (price_chg == 0 and oi_chg == 0):
        return {"label": "No clear signal", "meaning": "Price or open interest was unchanged or unavailable."}
    if price_chg > 0 and oi_chg > 0:
        return {"label": "Long buildup", "meaning": "Price and OI both rose: fresh long positions are being added."}
    if price_chg < 0 and oi_chg > 0:
        return {"label": "Short buildup", "meaning": "Price fell while OI rose: fresh short positions are being added."}
    if price_chg > 0 and oi_chg < 0:
        return {"label": "Short covering", "meaning": "Price rose while OI fell: shorts are closing positions."}
    return {"label": "Long unwinding", "meaning": "Price and OI both fell: longs are exiting."}
