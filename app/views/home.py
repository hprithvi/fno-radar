import streamlit as st

from app import data, ui

ui.css()
p, status = data.payload(), data.status()
st.title("F&O Regulatory Radar")
gen = status.get("generated_at") or p.get("generated_at")
st.markdown(f'<div class="muted">Data as of {ui.nice_date(gen)}{" · " + gen[11:16] if gen else ""}'
            f' · refreshed every weekday evening</div>', unsafe_allow_html=True)
st.write("")
if p.get("events_from") and p.get("events_from") != p.get("as_of"):
    st.warning(f"Every event source failed in the latest run, so events are from {ui.nice_date(p['events_from'])}.",
               icon=":material/history:")
ui.stale_notice(status)
ui.availability(status)

items = data.all_items()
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
