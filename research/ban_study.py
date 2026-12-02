"""F&O ban event study (one-time analysis). Reads the NSE archives cached by research/fetch.py and writes
data/research/ban_study.json, which the app's "Ban study" page renders.

  python -m research.fetch          # once (resumable)
  python -m research.ban_study

Definitions
  r_it      cash close-to-close return, close / prevclose - 1 (NSE adjusts prevclose for corporate actions)
  m_t       equal-weighted mean return of all F&O stocks that day (returns clipped at +-20% for the mean)
  AR_it     r_it - m_t                                      (market-adjusted abnormal return)
  OC_it     open-to-close return on day t, abnormal version OC_it - mean_t(OC)
  Ban entry day T: first trade date on NSE's ban list after at least one day off it. The list for T is
  published after the close of T-1, so day 0 (T) is the first return an outsider could react to.
  CAR(a,b)  sum of AR over event days a..b. Tradeable(k): abnormal open(T) -> close(T+k).
  D         CAR(0,+5) - CAR(-5,-1): the "post minus pre" difference the question asks about.
Inference: standard errors clustered by event date (bans cluster on the same days), Wilcoxon signed-rank,
a cluster bootstrap 95% CI, Holm correction within each family of windows.
"""
from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fetchers.nse import parse_ban_list  # noqa: E402
from oi import mwpl  # noqa: E402

CACHE = ROOT / "research" / "cache"
PANEL = ROOT / "research" / "cache" / "panel.parquet"
OUT = ROOT / "data" / "research" / "ban_study.json"
REGIME_START = "2025-10-01"          # SEBI's new MWPL formula; FutEq-OI ban test followed in Dec 2025
COST_ROUND_TRIP = 0.0020             # brokerage + STT + exchange charges + slippage, futures, one round trip
RNG = np.random.default_rng(7)

ENTRY_WINDOWS = [("pre5", -5, -1, "5 days before the ban"), ("pre3", -3, -1, "3 days before the ban"),
                 ("day0", 0, 0, "first ban day (incl. overnight gap)"), ("post1", 0, 1, "first 2 ban days"),
                 ("post5", 0, 5, "first 6 days from the ban"), ("post10", 0, 10, "first 11 days from the ban")]
EXIT_WINDOWS = [("pre5", -5, -1, "last 5 ban days before exit"), ("day0", 0, 0, "first day after exit"),
                ("post5", 0, 5, "6 days from exit"), ("post10", 0, 10, "11 days from exit")]


# ---------------------------------------------------------------- panel

def _day_files(kind: str) -> dict[str, Path]:
    return {p.stem: p for p in (CACHE / kind).glob("*.csv")}


def build_panel() -> pd.DataFrame:
    cm, mw, sb = _day_files("cm"), _day_files("mwpl"), _day_files("secban")
    days = sorted(set(cm) & set(mw))
    frames = []
    for d in days:
        try:
            util = pd.DataFrame(mwpl.parse(mw[d].read_text(encoding="utf-8")))
        except Exception:
            continue
        if util.empty:
            continue
        px = pd.read_csv(cm[d])
        px["symbol"] = px["symbol"].astype(str).str.strip().str.upper()
        df = util[["symbol", "u", "no_fresh"]].merge(px, on="symbol", how="left")
        banned = set(parse_ban_list(sb[d].read_text(encoding="utf-8"))) if d in sb else set()
        df["banned"] = df["symbol"].isin(banned)
        df["date"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        frames.append(df)
    panel = pd.concat(frames, ignore_index=True)
    for c in ("open", "close", "prevclose"):
        panel[c] = pd.to_numeric(panel[c], errors="coerce")
    panel["ret"] = panel["close"] / panel["prevclose"] - 1
    panel.loc[(panel["prevclose"] <= 0) | (panel["ret"].abs() > 0.5), "ret"] = np.nan     # data glitches
    panel["oc"] = panel["close"] / panel["open"] - 1
    panel.loc[(panel["open"] <= 0) | (panel["oc"].abs() > 0.5), "oc"] = np.nan
    g = panel.groupby("date")
    panel["ar"] = panel["ret"] - g["ret"].transform(lambda s: s.clip(-0.2, 0.2).mean())
    panel["aoc"] = panel["oc"] - g["oc"].transform(lambda s: s.clip(-0.2, 0.2).mean())
    PANEL.parent.mkdir(parents=True, exist_ok=True)
    panel.to_parquet(PANEL, index=False)
    return panel


class Wide:
    """Date x symbol matrices for fast window sums."""

    def __init__(self, panel: pd.DataFrame):
        self.dates = sorted(panel["date"].unique())
        self.idx = {d: i for i, d in enumerate(self.dates)}
        self.symbols = sorted(panel["symbol"].unique())
        piv = lambda c: (panel.pivot_table(index="date", columns="symbol", values=c, aggfunc="first", dropna=False)
                         .reindex(index=self.dates, columns=self.symbols))
        self.ar, self.aoc, self.u = piv("ar"), piv("aoc"), piv("u")
        self.banned = piv("banned").fillna(False).astype(bool)
        self.present = piv("u").notna()

    def car(self, sym: str, t0: int, a: int, b: int) -> float | None:
        lo, hi = t0 + a, t0 + b
        if lo < 0 or hi >= len(self.dates):
            return None
        v = self.ar[sym].iloc[lo:hi + 1].to_numpy()
        return None if np.isnan(v).any() else float(v.sum())

    def tradeable(self, sym: str, t0: int, k: int) -> float | None:
        """Abnormal open(t0) -> close(t0+k)."""
        if t0 + k >= len(self.dates):
            return None
        first = self.aoc[sym].iloc[t0]
        rest = self.ar[sym].iloc[t0 + 1:t0 + k + 1].to_numpy() if k > 0 else np.array([])
        if np.isnan(first) or np.isnan(rest).any():
            return None
        return float(first + rest.sum())


# ---------------------------------------------------------------- events

def ban_events(dates: list[str], banned: pd.DataFrame, present: pd.DataFrame) -> list[dict]:
    """Ban spells: entry = first banned day after a non-banned trading day the stock was in F&O;
    exit = first non-banned day after the spell (None if still banned at the end of the data)."""
    out = []
    for sym in banned.columns:
        b, p = banned[sym].to_numpy(), present[sym].to_numpy()
        t = 1
        while t < len(dates):
            if b[t] and not b[t - 1] and p[t - 1]:
                x = t
                while x < len(dates) and b[x]:
                    x += 1
                out.append({"symbol": sym, "entry": t, "exit": x if x < len(dates) else None, "length": x - t})
                t = x
            t += 1
    return out


# ---------------------------------------------------------------- statistics

def summarize(x, clusters) -> dict:
    x = np.asarray(x, float)
    cl = np.asarray(clusters)
    n = len(x)
    if n < 5:
        return {"n": int(n)}
    mean = float(x.mean())
    groups = pd.Series(x - mean).groupby(cl).sum().to_numpy()
    G = len(groups)
    se = math.sqrt(G / (G - 1) * float((groups ** 2).sum())) / n if G > 1 else float("nan")
    t = mean / se if se and se > 0 else float("nan")
    p_t = float(2 * sps.t.sf(abs(t), df=G - 1)) if G > 1 and not math.isnan(t) else float("nan")
    p_w = float(sps.wilcoxon(x, zero_method="wilcox").pvalue) if np.any(x != 0) else 1.0
    # cluster bootstrap of the mean
    ids = pd.Series(np.arange(n)).groupby(cl).apply(list).to_list()
    sums = np.array([x[i].sum() for i in ids])
    cnts = np.array([len(i) for i in ids])
    draws = RNG.integers(0, G, size=(4000, G))
    boot = sums[draws].sum(1) / cnts[draws].sum(1)
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return {"n": int(n), "clusters": int(G), "mean": mean, "median": float(np.median(x)), "sd": float(x.std(ddof=1)),
            "se": se, "t": t, "p": p_t, "p_wilcoxon": p_w, "ci": [float(lo), float(hi)],
            "share_positive": float((x > 0).mean())}


def holm(results: list[dict]) -> None:
    """Holm-adjust the cluster-t p-values in place and attach a verdict."""
    ps = [(r["stats"].get("p", float("nan")), i) for i, r in enumerate(results)]
    valid = sorted((p, i) for p, i in ps if not math.isnan(p))
    m, running = len(valid), 0.0
    for k, (p, i) in enumerate(valid):
        running = max(running, min(1.0, (m - k) * p))
        results[i]["stats"]["p_holm"] = running
    for r in results:
        s = r["stats"]
        sig = s.get("p_holm", 1) < 0.05 and s.get("ci") and (s["ci"][0] > 0 or s["ci"][1] < 0)
        r["verdict"] = ("greater than 0" if s["mean"] > 0 else "less than 0") if sig else "not distinguishable from 0"


def window_family(W: Wide, evs: list[dict], key: str, windows, tradeable_k=(1, 5)) -> list[dict]:
    res = []
    vals = {}
    for name, a, b, label in windows:
        xs, cl = [], []
        for e in evs:
            v = W.car(e["symbol"], e[key], a, b)
            if v is not None:
                xs.append(v)
                cl.append(W.dates[e[key]])
                vals.setdefault(name, {})[(e["symbol"], e[key])] = v
        res.append({"window": name, "label": label, "days": [a, b], "stats": summarize(xs, cl)})
    for k in tradeable_k:
        xs, cl = [], []
        for e in evs:
            v = W.tradeable(e["symbol"], e[key], k)
            if v is not None:
                xs.append(v)
                cl.append(W.dates[e[key]])
        res.append({"window": f"trade{k}", "label": f"tradeable: open of day 0 to close of day +{k}",
                    "days": [0, k], "stats": summarize(xs, cl)})
    if "pre5" in vals and "post5" in vals:
        common = vals["pre5"].keys() & vals["post5"].keys()
        d = [vals["post5"][c] - vals["pre5"][c] for c in common]
        res.append({"window": "D", "label": "D = CAR(0,+5) − CAR(−5,−1)", "days": None,
                    "stats": summarize(d, [W.dates[c[1]] for c in common]), "values": [round(v, 5) for v in d]})
    res = [r for r in res if r["stats"].get("n", 0) >= 5]
    holm(res)
    return res


def car_path(W: Wide, evs: list[dict], key: str, lo=-10, hi=10) -> list[dict]:
    paths, cl = [], []
    for e in evs:
        t0 = e[key]
        if t0 is None or t0 + lo < 0 or t0 + hi >= len(W.dates):
            continue
        v = W.ar[e["symbol"]].iloc[t0 + lo:t0 + hi + 1].to_numpy()
        if np.isnan(v).any():
            continue
        paths.append(np.cumsum(v))
        cl.append(W.dates[t0])
    if not paths:
        return []
    P = np.array(paths)
    out = []
    for j, day in enumerate(range(lo, hi + 1)):
        s = summarize(P[:, j], cl)
        out.append({"day": day, "mean": s["mean"], "lo": s["mean"] - 1.96 * s["se"], "hi": s["mean"] + 1.96 * s["se"]})
    return out


def ols_cluster(y, X, clusters) -> dict:
    y, X = np.asarray(y, float), np.asarray(X, float)
    XtX_inv = np.linalg.inv(X.T @ X)
    beta = XtX_inv @ X.T @ y
    e = y - X @ beta
    meat = np.zeros((X.shape[1], X.shape[1]))
    for g in pd.unique(np.asarray(clusters)):
        m = np.asarray(clusters) == g
        s = X[m].T @ e[m]
        meat += np.outer(s, s)
    G, n, k = len(pd.unique(np.asarray(clusters))), len(y), X.shape[1]
    V = XtX_inv @ meat @ XtX_inv * (G / (G - 1)) * ((n - 1) / (n - k))
    se = np.sqrt(np.diag(V))
    t = beta / se
    p = 2 * sps.t.sf(np.abs(t), df=G - 1)
    return {"beta": beta.tolist(), "se": se.tolist(), "t": t.tolist(), "p": p.tolist(), "n": int(n),
            "r2": float(1 - (e ** 2).sum() / ((y - y.mean()) ** 2).sum())}


def logit(y, X, iters=50) -> dict:
    y, X = np.asarray(y, float), np.asarray(X, float)
    b = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(X @ b)))
        W = p * (1 - p)
        H = X.T @ (X * W[:, None])
        step = np.linalg.solve(H + 1e-9 * np.eye(len(b)), X.T @ (y - p))
        b += step
        if np.abs(step).max() < 1e-8:
            break
    se = np.sqrt(np.diag(np.linalg.inv(H)))
    p = 1 / (1 + np.exp(-(X @ b)))
    order = np.argsort(p)
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    pos = y == 1
    auc = (ranks[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * (~pos).sum())
    return {"beta": b.tolist(), "se": se.tolist(), "z": (b / se).tolist(), "auc": float(auc), "n": int(len(y)),
            "base_rate": float(y.mean())}


# ---------------------------------------------------------------- ex-ante proxy

def crossings(W: Wide, level: float) -> list[dict]:
    """Stock-days where utilisation crosses `level` from below at the close of t, the stock not banned on t."""
    out = []
    U, B = W.u.to_numpy(), W.banned.to_numpy()
    syms = list(W.u.columns)
    for t in range(1, len(W.dates) - 1):
        hit = (U[t] >= level) & (U[t - 1] < level) & ~B[t]
        for j in np.flatnonzero(hit):
            out.append({"symbol": syms[j], "t": t, "u": float(U[t, j]), "du1": float(U[t, j] - U[t - 1, j]),
                        "ban_next": bool(B[t + 1, j]), "ban_5": bool(B[t + 1:t + 6, j].any())})
    return out


def exante(W: Wide) -> dict:
    out = {}
    for level in (0.80, 0.90):
        cx = crossings(W, level)
        fam = []
        for k in (1, 3, 5, 10):
            xs, cl = [], []
            for c in cx:
                v = W.car(c["symbol"], c["t"], 1, k)
                if v is not None:
                    xs.append(v)
                    cl.append(W.dates[c["t"]])
            fam.append({"window": f"fwd{k}", "label": f"close of crossing day to close of day +{k}",
                        "stats": summarize(xs, cl)})
        holm(fam)
        # conditional on the pre-crossing move (price up + OI up ~ long buildup; down + OI up ~ short buildup)
        cond = {}
        for side, test in (("up", lambda v: v > 0), ("down", lambda v: v <= 0)):
            xs, cl = [], []
            for c in cx:
                pre, fwd = W.car(c["symbol"], c["t"], -4, 0), W.car(c["symbol"], c["t"], 1, 5)
                if pre is not None and fwd is not None and test(pre):
                    xs.append(fwd)
                    cl.append(W.dates[c["t"]])
            cond[side] = summarize(xs, cl)
        out[f"{int(level * 100)}"] = {
            "n": len(cx), "p_ban_next": float(np.mean([c["ban_next"] for c in cx])) if cx else None,
            "p_ban_5": float(np.mean([c["ban_5"] for c in cx])) if cx else None,
            "forward": fam, "by_pre_move": cond}
    return out


def fate_table(W: Wide) -> dict:
    """P(ban within 5 sessions) and forward AR by utilisation band and 1-day change, over all stock-days."""
    U, B, A = W.u.to_numpy(), W.banned.to_numpy(), W.ar.to_numpy()
    rows = []
    T = len(W.dates)
    for t in range(1, T - 6):
        u, du = U[t], U[t] - U[t - 1]
        ok = ~np.isnan(u) & ~np.isnan(du) & (u >= 0.5) & (u < 0.95) & ~B[t]
        for j in np.flatnonzero(ok):
            fwd = A[t + 1:t + 6, j]
            pre = A[t - 4:t + 1, j] if t >= 4 else np.array([np.nan])
            rows.append((W.dates[t], u[j], du[j], bool(B[t + 1:t + 6, j].any()),
                         np.nan if np.isnan(fwd).any() else fwd.sum(),
                         np.nan if np.isnan(pre).any() else pre.sum()))
    df = pd.DataFrame(rows, columns=["date", "u", "du", "ban5", "fwd5", "pre5"])
    bands = [0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95]
    df["band"] = pd.cut(df["u"], bands, right=False, labels=[f"{int(a * 100)}–{int(b * 100)}%" for a, b in zip(bands, bands[1:])])
    table = []
    for (band, rising), g in df.groupby(["band", df["du"] > 0], observed=True):
        s = summarize(g["fwd5"].dropna(), g.loc[g["fwd5"].notna(), "date"]) if g["fwd5"].notna().sum() >= 5 else {}
        table.append({"band": str(band), "rising": bool(rising), "n": int(len(g)), "p_ban5": float(g["ban5"].mean()),
                      "fwd5_mean": s.get("mean"), "fwd5_t": s.get("t"), "fwd5_p": s.get("p")})
    d = df.dropna(subset=["pre5"])
    X = np.column_stack([np.ones(len(d)), d["u"], d["du"] * 10, d["pre5"] * 10])
    lg = logit(d["ban5"].astype(float), X)
    lg["names"] = ["intercept", "u (utilisation, 0–1)", "Δu over 1 day (per 10 pp)", "AR over last 5 days (per 10%)"]
    return {"table": table, "logit": lg}


def backtest(W: Wide, level=0.80, hold=5, min_train=40) -> dict:
    """Walk-forward: at each crossing of `level` (stock not banned next day, so futures can still be opened),
    trade in the direction that the *previous* years' crossings with the same pre-move sign favoured."""
    trades = []
    for c in crossings(W, level):
        t = c["t"]
        if c["ban_next"]:
            continue
        pre = W.car(c["symbol"], t, -4, 0)
        ret = W.tradeable(c["symbol"], t + 1, hold - 1) if t + 1 < len(W.dates) else None
        if pre is None or ret is None:
            continue
        trades.append({"date": W.dates[t], "year": int(W.dates[t][:4]), "side": "up" if pre > 0 else "down", "ret": ret})
    df = pd.DataFrame(trades)
    if df.empty:
        return {}
    out, years = [], sorted(df["year"].unique())
    for y in years:
        train, test = df[df["year"] < y], df[df["year"] == y]
        if len(train) < min_train:
            continue
        sign = {s: (1 if train[train["side"] == s]["ret"].mean() > 0 else -1) for s in ("up", "down")}
        net = test.apply(lambda r: sign[r["side"]] * r["ret"] - COST_ROUND_TRIP, axis=1)
        out.append({"year": int(y), "n": int(len(test)), "rule_up": sign["up"], "rule_down": sign["down"],
                    "mean_net": float(net.mean()), "hit_rate": float((net > 0).mean()), "sum_net": float(net.sum()),
                    "_net": net.tolist(), "_dates": test["date"].tolist()})
    all_net = [x for r in out for x in r.pop("_net")]
    all_dates = [x for r in out for x in r.pop("_dates")]
    return {"level": level, "hold_days": hold, "cost_round_trip": COST_ROUND_TRIP, "years": out,
            "overall": summarize(all_net, all_dates) if all_net else {}}


# ---------------------------------------------------------------- main

def subset(evs, W, start=None, end=None, key="entry"):
    return [e for e in evs if e[key] is not None and (start is None or W.dates[e[key]] >= start)
            and (end is None or W.dates[e[key]] < end)]


def hist(values, lo=-0.20, hi=0.20, step=0.01) -> list[dict]:
    edges = np.arange(lo, hi + step / 2, step)
    v = np.clip(np.asarray(values), lo + 1e-9, hi - 1e-9)
    counts, _ = np.histogram(v, bins=edges)
    return [{"from": float(a), "to": float(b), "count": int(c)} for a, b, c in zip(edges, edges[1:], counts)]


def run() -> dict:
    panel = pd.read_parquet(PANEL) if PANEL.exists() and "--rebuild" not in sys.argv else build_panel()
    W = Wide(panel)
    evs = ban_events(W.dates, W.banned, W.present)
    exits = [e for e in evs if e["exit"] is not None]
    result = {
        "generated_at": date.today().isoformat(), "period": [W.dates[0], W.dates[-1]], "trading_days": len(W.dates),
        "regime_start": REGIME_START, "n_events": len(evs), "n_symbols": len({e["symbol"] for e in evs}),
        "ban_length": {"median": float(np.median([e["length"] for e in evs])),
                       "mean": float(np.mean([e["length"] for e in evs])),
                       "share_one_day": float(np.mean([e["length"] == 1 for e in evs]))},
        "entry": {}, "exit": {}, "paths": {},
    }
    for name, start, end in (("all", None, None), ("pre_regime", None, REGIME_START), ("new_regime", REGIME_START, None)):
        es = subset(evs, W, start, end)
        result["entry"][name] = window_family(W, es, "entry", ENTRY_WINDOWS)
        xs = subset(exits, W, start, end, key="exit")
        result["exit"][name] = window_family(W, xs, "exit", EXIT_WINDOWS, tradeable_k=(5,))
    d = next(r for r in result["entry"]["all"] if r["window"] == "D")
    result["d_hist"] = hist(d.pop("values"))
    for fam in result["entry"].values():
        for r in fam:
            r.pop("values", None)
    for fam in result["exit"].values():
        for r in fam:
            r.pop("values", None)
    result["paths"]["entry"] = car_path(W, evs, "entry")
    result["paths"]["exit"] = car_path(W, exits, "exit")
    # reversal vs continuation: CAR(0,+5) on CAR(-5,-1)
    pairs = [(W.car(e["symbol"], e["entry"], -5, -1), W.car(e["symbol"], e["entry"], 0, 5), W.dates[e["entry"]])
             for e in evs]
    pairs = [p for p in pairs if p[0] is not None and p[1] is not None]
    pre, post, cl = zip(*pairs)
    result["reversal"] = ols_cluster(post, np.column_stack([np.ones(len(pre)), pre]), cl)
    result["reversal"]["by_pre_sign"] = {
        "pre_up": summarize([b for a, b, _ in pairs if a > 0], [c for a, _, c in pairs if a > 0]),
        "pre_down": summarize([b for a, b, _ in pairs if a <= 0], [c for a, _, c in pairs if a <= 0])}
    result["exante"] = exante(W)
    result["fate"] = fate_table(W)
    result["backtest"] = backtest(W)
    return result


def _clean_nan(o):
    """JSON-safe: numpy scalars to Python, NaN/inf to null."""
    if isinstance(o, np.generic):
        o = o.item()
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    if isinstance(o, dict):
        return {k: _clean_nan(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean_nan(v) for v in o]
    return o


if __name__ == "__main__":
    res = _clean_nan(run())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1), encoding="utf-8")
    e = {r["window"]: r for r in res["entry"]["all"]}
    print(f"{res['n_events']} ban entries, {res['period'][0]} to {res['period'][1]}")
    for k in ("pre5", "day0", "post5", "trade5", "D"):
        if k in e:
            s = e[k]["stats"]
            print(f"  {k:7s} mean {s['mean'] * 100:+.2f}%  t {s['t']:+.2f}  p_holm {s.get('p_holm', float('nan')):.4f}  -> {e[k]['verdict']}")
