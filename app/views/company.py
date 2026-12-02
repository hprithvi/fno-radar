import pandas as pd
import streamlit as st

from app import charts, data, ui
from oi.options import atm_window
from pipeline import config

ui.css()
qp = st.query_params
ticker = qp.get("ticker", "").upper()
from_id = qp.get("from")
src = data.item(from_id) if from_id else None
trail = [("Home", ui.href(""))]
if src:
    trail.append((src["title"][:60] + ("…" if len(src["title"]) > 60 else ""), ui.href("event", id=src["id"])))
trail.append((ticker or "Company", None))
ui.crumbs(trail)

p, status = data.payload(), data.status()
comp = p.get("companies", {}).get(ticker)
if not ticker or (not comp and ticker not in data.oi()):
    st.error(f"Unknown company: {ticker or '(none)'}")
    st.stop()

secs = data.sector_names()
name = comp["name"] if comp else ticker
st.header(f"{name}", anchor=False)
oi = data.oi().get(ticker)
exchange = (oi or {}).get("exchange") or config.exchange_of(ticker)
st.markdown(f'<div class="muted">{ui.esc(ticker)} · {ui.esc(exchange)} · '
            f'{ui.esc(secs.get(comp["sector"], comp["sector"]) if comp else "")}</div>', unsafe_allow_html=True)
st.write("")

# ---------- open interest ----------
st.subheader("Open interest", anchor=False)
if exchange.lower() not in config.oi_exchanges():
    st.markdown(f'<div class="muted">Market data for {ui.esc(exchange)} commodities is not covered: {ui.esc(exchange)} '
                'blocks automated downloads. Events for this commodity are still tracked below.</div>',
                unsafe_allow_html=True)
elif not oi or not oi.get("latest"):
    ui.availability(status, {f"Open interest ({exchange})"})
    st.info(f"No open-interest data for {ticker} in the latest run.")
else:
    lt = oi["latest"]
    if oi.get("synthetic"):
        st.caption("Sample mode: synthetic open interest.")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Futures price", ui.num(lt.get("price")),
              f'{lt["price_chg_pct"]:+.2f}%' if lt.get("price_chg_pct") is not None else None)
    c2.metric("Futures OI", ui.big(lt.get("fut_oi")),
              f'{lt["oi_chg_pct"]:+.2f}%' if lt.get("oi_chg_pct") is not None else None)
    c3.metric("Put-call ratio (OI)", ui.num(lt.get("pcr")))
    c4.metric("Call / put wall", f'{ui.num(lt.get("call_wall"), 0)} / {ui.num(lt.get("put_wall"), 0)}',
              help="Strikes with the highest call and put open interest in the nearest expiry.")
    bu = lt.get("buildup", {})
    st.markdown(f'**{ui.esc(bu.get("label", "—"))}** <span class="muted">— {ui.esc(bu.get("meaning", ""))} '
                f'As of {ui.nice_date(lt.get("date"))}; near expiry {ui.nice_date(lt.get("near_expiry"))}.</span>',
                unsafe_allow_html=True)
    ser = data.mwpl().get("series", {}).get(ticker)
    if ser and ser[-1][1] is not None:
        u = ser[-1][1]
        trend = " → ".join(f"{x * 100:.0f}%" for _, x in ser[-5:] if x is not None)
        st.markdown(f'<div class="muted">MWPL used: {ui.ubar(u)} · last 5 sessions {trend} · '
                    f'ban above 95%, exit below 80%</div>', unsafe_allow_html=True)
    hist = pd.DataFrame(oi.get("history", []))
    if len(hist) > 1:
        hist["date"] = pd.to_datetime(hist["date"])
        g1, g2 = st.columns(2)
        g1.altair_chart(charts.series(hist.dropna(subset=["price"]), "price", "Futures price", ",.2f"), width="stretch")
        g2.altair_chart(charts.series(hist.dropna(subset=["fut_oi"]), "fut_oi", "Futures open interest", "~s"), width="stretch")

# ---------- options ----------
st.subheader("Options", anchor=False)
day, chains = data.options_for(ticker)
if exchange != "NSE":
    st.markdown('<div class="muted">Option prices and implied volatility cover NSE symbols only.</div>',
                unsafe_allow_html=True)
elif not chains:
    ui.availability(status, {"Option prices", "Implied volatility"})
    st.info(f"No option chain for {ticker} in the latest run.")
else:
    labels = {k: f'{"Current" if k == "current" else "Next"} month · {ui.short_date(v["expiry"])}' for k, v in chains.items()}
    want = qp.get("expiry", "current")
    sel = st.segmented_control("Expiry", list(labels), default=want if want in labels else next(iter(labels)),
                               format_func=labels.get, label_visibility="collapsed", key="expiry_sel")
    sel = sel or next(iter(labels))   # ?expiry=next deep-links the toggle; switching it doesn't add a history entry
    ch = chains[sel]
    f = ch["frame"]
    st.markdown(f'<div class="muted">End of day {ui.nice_date(day)} · expiry {ui.nice_date(ch["expiry"])} · '
                f'underlying {ui.num(ch["underlying"])}</div>', unsafe_allow_html=True)

    st.markdown("**Volatility smile**")
    sm = f.dropna(subset=["iv"]).assign(iv_pct=lambda d: d["iv"] * 100,
                                        side=lambda d: d["type"].map({"C": "Call", "P": "Put"}))
    if sm.empty:
        ui.availability(status, {"Implied volatility"})
        st.info("Implied volatility could not be computed for this expiry.")
    else:
        st.altair_chart(charts.smile(sm[["strike", "side", "iv_pct", "price", "price_basis"]], ch["underlying"]),
                        width="stretch")
        st.caption("Filled points use traded closing prices; hollow points use NSE's settlement price "
                   "(the contract did not trade that day), which is a model value and often smoother.")

    st.markdown("**Prices around the money**")
    strikes = []
    for k, g in f.groupby("strike"):
        s = {"strike": k}
        for _, r in g.iterrows():
            s[r["type"]] = r.to_dict()
        strikes.append(s)
    window, atm = atm_window(sorted(strikes, key=lambda s: s["strike"]), ch["underlying"])

    def cell(leg, key, fmt):
        if not leg or pd.isna(leg.get(key)):
            return "—"
        v = leg[key]
        txt = ui.big(v) if fmt == "big" else f"{v * 100:.1f}%" if fmt == "pct" else ui.num(v)
        return txt + ("*" if key == "price" and leg.get("price_basis") == "settlement" else "")

    body = "".join(
        f'<tr class="{"atm" if s["strike"] == atm else ""}">'
        f'<td class="num">{cell(s.get("C"), "price", "num")}</td><td class="num">{cell(s.get("C"), "iv", "pct")}</td>'
        f'<td class="num">{cell(s.get("C"), "oi", "big")}</td>'
        f'<td class="mid"><b>{ui.num(s["strike"], 0 if s["strike"] == int(s["strike"]) else 2)}</b></td>'
        f'<td class="num">{cell(s.get("P"), "price", "num")}</td><td class="num">{cell(s.get("P"), "iv", "pct")}</td>'
        f'<td class="num">{cell(s.get("P"), "oi", "big")}</td></tr>' for s in window)
    st.markdown('<table class="rt"><thead><tr><th class="num">Call price</th><th class="num">Call IV</th>'
                '<th class="num">Call OI</th><th class="mid">Strike</th><th class="num">Put price</th>'
                f'<th class="num">Put IV</th><th class="num">Put OI</th></tr></thead><tbody>{body}</tbody></table>',
                unsafe_allow_html=True)
    st.caption("Highlighted row: strike nearest the underlying. Prices are closing prices; * marks NSE's settlement "
               "price where the contract did not trade. IV is computed with Black-76 on the same-expiry future.")

# ---------- events ----------
st.subheader("Events", anchor=False)
evs = data.events_for(ticker)
if not evs:
    st.markdown('<div class="muted">No current events name this company.</div>', unsafe_allow_html=True)
else:
    body = "".join(f'<tr><td class="num score">{e["score"]:.0f}</td>'
                   f'<td>{ui.link(ui.href("event", id=e["id"]), e["title"])}</td>'
                   f'<td class="nw">{ui.nice_date(e.get("date"))}</td></tr>' for e in evs)
    st.markdown('<table class="rt"><thead><tr><th class="num">Score</th><th>Event</th><th>Date</th></tr></thead>'
                f'<tbody>{body}</tbody></table>', unsafe_allow_html=True)

# ---------- news ----------
st.subheader("News", anchor=False)
nw = data.news().get(ticker)
if not nw:
    ui.availability(status, {"News"})
    st.markdown('<div class="muted">News is collected daily for companies linked to events scoring 75 or more.</div>',
                unsafe_allow_html=True)
else:
    arts = nw.get("articles", [])
    if nw.get("summary"):
        lines = []
        for sline in nw["summary"]:
            ref = sline.get("ref")
            a = arts[ref - 1] if ref and ref <= len(arts) else None
            lines.append(f'<li>{ui.esc(sline["text"])} {ui.ext(a["url"], f"[{ref}]") if a else ""}</li>')
        st.markdown(f'<ul>{"".join(lines)}</ul>', unsafe_allow_html=True)
    if arts:
        body = "".join(f'<li>{ui.ext(a.get("url"), a.get("title") or a.get("url"))} '
                       f'<span class="muted">· {ui.esc(a.get("publisher"))} · {ui.esc((a.get("published") or "")[:10])}</span></li>'
                       for a in arts)
        st.markdown(f'<ol>{body}</ol>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="muted">No coverage found in whitelisted publications.</div>', unsafe_allow_html=True)
    st.caption(f'Collected {nw.get("collected_at", nw.get("fetched_at", ""))}')
