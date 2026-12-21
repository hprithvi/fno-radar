import streamlit as st

from app import data, ui
from pipeline.ban import is_fo_ban

ui.css()
p, status = data.payload(), data.status()
st.title("F&O Regulatory Radar")
st.markdown(f'<div class="status-line">{ui.status_line(status, p)}</div>', unsafe_allow_html=True)
st.write("")

# F&O ban events (NSE ban list, ban-period news, MWPL notices) get their own section below and never
# enter the scored list, whatever the filters.
_all = data.all_items()
items = [i for i in _all if not is_fo_ban(i)]
ban_items = [i for i in _all if is_fo_ban(i)]
secs = data.sector_names()
qp = st.query_params

# Filters live in the URL, so Back from an event restores them. A filter left empty means "any";
# "*" in the URL records that the user cleared a filter that has a non-empty default.
DEFAULT_DIRS = ["positive", "negative"]
dirs = ["positive", "negative", "mixed", "neutral"]
buckets = p.get("buckets") or sorted({i["horizon"]["bucket"] for i in items if i.get("horizon")})


def _url_list(key, allowed, default=()):
    vals = qp.get_all(key)
    if not vals:
        return list(default)
    return [] if vals == ["*"] else [v for v in vals if v in allowed]


c1, c2, c3, c4 = st.columns([2, 3, 3, 3])
min_score = c1.slider("Minimum score", 0, 100, int(qp.get("min", 75)), step=5)
hz_sel = c2.multiselect("Horizon", buckets, default=_url_list("hz", buckets), placeholder="Any horizon",
                        help="When the event is expected to take effect.")
sec_sel = c3.multiselect("Sector", sorted(secs, key=secs.get), default=_url_list("sector", secs),
                         format_func=secs.get, placeholder="All sectors")
dir_sel = c4.multiselect("Direction", dirs, default=_url_list("dir", dirs, DEFAULT_DIRS),
                         format_func=str.title, placeholder="Any direction")

new_qp = {"min": [str(min_score)], "hz": hz_sel, "sector": sec_sel,
          "dir": dir_sel if dir_sel else ["*"]}
new_qp = {k: v for k, v in new_qp.items() if v and not (k == "dir" and v == DEFAULT_DIRS) and not (k == "min" and v == ["75"])}
if {k: qp.get_all(k) for k in qp} != new_qp:
    qp.from_dict(new_qp)

rows = [i for i in items if i["score"] >= min_score
        and (not hz_sel or i.get("horizon", {}).get("bucket") in hz_sel)
        and (not sec_sel or set(sec_sel) & set(i.get("sectors", [])))
        and (not dir_sel or i.get("impact", {}).get("overall", {}).get("direction", "neutral") in dir_sel)]
rows.sort(key=lambda i: -i["score"])

st.markdown(f'<div class="muted">{len(rows)} of {len(items)} events</div>', unsafe_allow_html=True)
if not rows:
    st.info("No events match these filters. Lower the minimum score or widen the direction filter to see more.")
else:
    body = []
    for i in rows:
        sectors = ", ".join(secs.get(s, s) for s in i.get("sectors", [])) or "—"
        body.append(
            f'<tr><td class="num score">{i["score"]:.0f}</td>'
            f'<td>{ui.link(ui.href("event", id=i["id"]), i["title"])}'
            f'<div class="muted">{ui.esc(i.get("source_name", ""))} · {ui.esc(sectors)}</div></td>'
            f'<td class="nw">{ui.nice_date(i.get("date"))}</td>'
            f'<td class="nw">{ui.esc(i.get("horizon", {}).get("bucket", "—"))}</td>'
            f'<td>{ui.direction(i.get("impact", {}).get("overall", {}).get("direction"))}</td></tr>')
    st.markdown('<table class="rt"><thead><tr><th class="num">Score</th><th>Event</th><th>Date</th><th>Horizon</th>'
                f'<th>Direction</th></tr></thead><tbody>{"".join(body)}</tbody></table>', unsafe_allow_html=True)

# ---------- F&O ban (separate from the scored list; the filters above don't apply) ----------
wl = data.mwpl()
st.markdown('<h3 class="sec">F&O ban</h3>', unsafe_allow_html=True)
st.markdown('<div class="muted">Kept apart from the events above. The score, horizon, sector and direction '
            'filters don\'t apply here.</div>', unsafe_allow_html=True)
if not wl.get("date"):
    st.markdown('<div class="muted">MWPL data not available yet.</div>', unsafe_allow_html=True)
else:
    st.markdown(f'<div class="muted">Share of each stock\'s market-wide position limit (MWPL) in use at the close of '
                f'{ui.nice_date(wl["date"])}. Above 95% the stock enters the F&O ban (no fresh positions); it leaves '
                f'below 80%. Ticks on the bars mark 80% and 95%. '
                f'{ui.link(ui.href("ban-study"), "Do prices move around bans? See the study ›")}</div>',
                unsafe_allow_html=True)

    def _row(r, extra):
        return (f'<tr><td>{ui.link(ui.href("company", ticker=r["symbol"]), r["symbol"])}</td>'
                f'<td class="nw">{ui.ubar(r["u"])}</td>{extra}'
                f'<td class="num">{ui.pct(r.get("price_chg_pct"))}</td>'
                f'<td>{ui.esc(r.get("buildup") or "—")}</td></tr>')

    st.markdown("**Approaching ban**")
    watch = wl.get("watch", [])
    if not watch:
        st.markdown('<div class="muted">No stock is at 80% or more, or on pace to reach 95% within 3 sessions.</div>',
                    unsafe_allow_html=True)
    else:
        body = "".join(_row(r, f'<td class="num">{ui.pp(r.get("chg_1d"))}</td><td class="num">{ui.pp(r.get("chg_5d"))}</td>'
                               f'<td class="num">{"—" if r.get("sessions_to_ban") is None else r["sessions_to_ban"]}</td>')
                       for r in watch)
        st.markdown('<table class="rt"><thead><tr><th>Stock</th><th>MWPL used</th><th class="num">1 day</th>'
                    '<th class="num">5 days</th><th class="num">Sessions to 95%</th><th class="num">Price, 1 day</th>'
                    f'<th>OI buildup</th></tr></thead><tbody>{body}</tbody></table>', unsafe_allow_html=True)
        st.caption("Sessions to 95% projects the last five sessions' pace; blank when utilisation isn't rising.")

    st.markdown("**In ban next session**")
    banned = wl.get("banned", [])
    if not banned:
        st.markdown('<div class="muted">No stock is in the F&O ban.</div>', unsafe_allow_html=True)
    else:
        body = "".join(_row(r, f'<td class="num">{"new" if r["days_in_ban"] == 1 else r["days_in_ban"]}</td>'
                               f'<td class="num">{ui.pp(r.get("to_exit"))}</td>')
                       for r in banned)
        st.markdown('<table class="rt"><thead><tr><th>Stock</th><th>MWPL used</th><th class="num">Sessions in ban, incl. next</th>'
                    '<th class="num">Above 80% exit</th><th class="num">Price, 1 day</th><th>OI buildup</th></tr></thead>'
                    f'<tbody>{body}</tbody></table>', unsafe_allow_html=True)
        st.caption("From NSE's end-of-day MWPL file, so new entrants show a day before NSE's ban list for that date.")

st.markdown("**Ban notices and news**")
if not ban_items:
    st.markdown('<div class="muted">No ban-related notices or news in this run.</div>', unsafe_allow_html=True)
else:
    ban_items.sort(key=lambda i: (i.get("date") or "", i["score"]), reverse=True)
    body = []
    for i in ban_items:
        tick = ", ".join(i.get("tickers", [])) or "—"
        body.append(
            f'<tr><td class="nw">{ui.nice_date(i.get("date"))}</td>'
            f'<td>{ui.link(ui.href("event", id=i["id"]), i["title"])}'
            f'<div class="muted">{ui.esc(i.get("source_name", ""))}</div></td>'
            f'<td>{ui.esc(tick)}</td>'
            f'<td>{ui.direction(i.get("impact", {}).get("overall", {}).get("direction"))}</td></tr>')
    st.markdown('<table class="rt"><thead><tr><th>Date</th><th>Event</th><th>Stocks</th><th>Direction</th></tr></thead>'
                f'<tbody>{"".join(body)}</tbody></table>', unsafe_allow_html=True)
    st.caption("Newest first. NSE's ban list for the date, plus any regulator notice or news about bans or MWPL.")
