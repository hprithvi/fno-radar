"""Per-strike option prices and implied volatility from the NSE F&O bhavcopy (end of day).

Price used per contract: the closing price when the contract traded that day, else NSE's settlement price
(an untraded contract's close is just yesterday's close carried forward). IV is computed here with
Black-76 on the same-expiry futures price (falling back to spot * e^(rT) when no future is listed), with
calendar-day time to expiry, so it can differ slightly from NSE's own figures. Pricing off the future keeps
call and put IVs consistent (it carries dividends and funding that spot-based Black-Scholes ignores).
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date

from . import parse

OPT = parse.OPT


# ---------- Black-76 ----------

def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(F: float, K: float, T: float, r: float, sigma: float, kind: str) -> float:
    """Black-76 price of a European option on forward F. kind: 'C' or 'P'."""
    df = math.exp(-r * T)
    if T <= 0 or sigma <= 0:
        return df * (max(0.0, F - K) if kind == "C" else max(0.0, K - F))
    d1 = (math.log(F / K) + 0.5 * sigma * sigma * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    if kind == "C":
        return df * (F * _ncdf(d1) - K * _ncdf(d2))
    return df * (K * _ncdf(-d2) - F * _ncdf(-d1))


def implied_vol(price: float | None, F: float | None, K: float, T: float, r: float, kind: str,
                lo: float = 1e-4, hi: float = 5.0) -> float | None:
    """Annualised IV by bisection, or None when the price has no solution (e.g. below intrinsic value)."""
    if not price or not F or price <= 0 or F <= 0 or K <= 0 or T <= 0:
        return None
    p_lo, p_hi = bs_price(F, K, T, r, lo, kind), bs_price(F, K, T, r, hi, kind)
    if price < p_lo - 1e-9 or price > p_hi:
        return None
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if bs_price(F, K, T, r, mid, kind) < price:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-6:
            break
    return 0.5 * (lo + hi)


# ---------- expiries and chains ----------

def monthly_expiries(expiries, day: date) -> list[str]:
    """Last listed expiry of each calendar month, from `day` onwards: [current, next]. Weekly index expiries
    within a month are skipped, so 'current month' always means the monthly contract."""
    per_month: dict[str, str] = {}
    for e in {str(x) for x in expiries}:
        if e < day.isoformat():
            continue
        per_month[e[:7]] = max(per_month.get(e[:7], e), e)
    return sorted(per_month.values())[:2]


def _side(r: dict, g) -> dict:
    vol = parse._num(g(r, "volume")) or 0
    close, settle = parse._num(g(r, "close")), parse._num(g(r, "settle"))
    if vol > 0 and close:
        price, basis = close, "close"
    elif settle:
        price, basis = settle, "settlement"
    else:
        price, basis = close, "close"
    return {"price": price, "price_basis": basis, "oi": parse._num(g(r, "oi")),
            "oi_chg": parse._num(g(r, "oi_chg")), "volume": vol}


def chains(rows: list[dict], day: date, r: float, symbols: set[str] | None = None, band: float = 0.25) -> dict:
    """{symbol: {"current"|"next": {expiry, underlying, strikes: [{strike, C: {...}, P: {...}}]}}}.
    Only strikes within +-band of the underlying are kept."""
    if not rows:
        return {}
    m = parse.mapper(rows[0].keys())
    g = lambda row, f: row.get(m[f]) if m[f] else None
    by_sym, futs = defaultdict(list), {}
    for row in rows:
        inst = str(g(row, "instrument") or "").strip().upper()
        sym = str(g(row, "symbol") or "").strip().upper()
        if symbols is not None and sym not in symbols:
            continue
        if inst in OPT:
            by_sym[sym].append(row)
        elif inst in parse.FUT:
            vol = parse._num(g(row, "volume")) or 0
            px = (parse._num(g(row, "close")) if vol > 0 else None) or parse._num(g(row, "settle")) or parse._num(g(row, "close"))
            if px:
                futs[(sym, parse._expiry_key(g(row, "expiry")))] = px

    out = {}
    for sym, opts in by_sym.items():
        exps = monthly_expiries((parse._expiry_key(g(x, "expiry")) for x in opts), day)
        sym_out = {}
        for kind_name, exp in zip(("current", "next"), exps):
            legs = [x for x in opts if parse._expiry_key(g(x, "expiry")) == exp]
            S = next((parse._num(g(x, "underlying")) for x in legs if parse._num(g(x, "underlying"))), None)
            T = max((date.fromisoformat(exp) - day).days, 0) / 365.0
            F = futs.get((sym, exp)) or (S * math.exp(r * T) if S else None)
            strikes: dict[float, dict] = {}
            for x in legs:
                K = parse._num(g(x, "strike"))
                side = str(g(x, "opt") or "").strip().upper()[:1]
                if K is None or side not in ("C", "P"):
                    continue
                if S and abs(K - S) > band * S:
                    continue
                leg = _side(x, g)
                leg["iv"] = implied_vol(leg["price"], F, K, T, r, side)
                strikes.setdefault(K, {"strike": K})[side] = leg
            sym_out[kind_name] = {"expiry": exp, "underlying": S, "forward": F,
                                  "strikes": [strikes[k] for k in sorted(strikes)]}
        if sym_out:
            out[sym] = sym_out
    return out


def atm_window(strikes: list[dict], underlying: float | None, below: int = 5, above: int = 5) -> tuple[list[dict], float | None]:
    """`below` strikes at or under the underlying and `above` strikes over it, plus the strike nearest to it (ATM)."""
    if not strikes or not underlying:
        return [], None
    lower = [s for s in strikes if s["strike"] <= underlying][-below:]
    upper = [s for s in strikes if s["strike"] > underlying][:above]
    atm = min(strikes, key=lambda s: abs(s["strike"] - underlying))["strike"]
    return lower + upper, atm


def flatten(day: date, chains_by_sym: dict) -> list[dict]:
    """Rows for the options history table."""
    out = []
    for sym, kinds in chains_by_sym.items():
        for kind_name, ch in kinds.items():
            for s in ch["strikes"]:
                for side in ("C", "P"):
                    leg = s.get(side)
                    if leg:
                        out.append({"date": day.isoformat(), "symbol": sym, "expiry": ch["expiry"],
                                    "expiry_kind": kind_name, "strike": s["strike"], "type": side,
                                    "underlying": ch["underlying"], **leg})
    return out
