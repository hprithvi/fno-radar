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

# filters live in the URL, so Back from an event restores them
c1, c2, c3 = st.columns([2, 3, 2])
min_score = c1.slider("Minimum score", 0, 100, int(qp.get("min", 75)), step=5)
sec_sel = c2.multiselect("Sector", sorted(secs, key=secs.get), default=[s for s in qp.get_all("sector") if s in secs],
                         format_func=secs.get, placeholder="All sectors")
dirs = ["positive", "negative", "mixed", "neutral"]
dir_sel = c3.multiselect("Direction", dirs, default=[d for d in qp.get_all("dir") if d in dirs],
                         format_func=str.title, placeholder="Any direction")
new_qp = {"min": str(min_score), "sector": sec_sel, "dir": dir_sel}
if {k: qp.get_all(k) if k != "min" else qp.get("min", "75") for k in new_qp} != new_qp:
    qp.from_dict({k: v for k, v in new_qp.items() if v})

rows = [i for i in items if i["score"] >= min_score
        and (not sec_sel or set(sec_sel) & set(i.get("sectors", [])))
        and (not dir_sel or i.get("impact", {}).get("overall", {}).get("direction", "neutral") in dir_sel)]
rows.sort(key=lambda i: -i["score"])

st.markdown(f'<div class="muted">{len(rows)} of {len(items)} events</div>', unsafe_allow_html=True)
if not rows:
    st.info("No events match these filters. Lower the minimum score to see more.")
else:
    body = []
    for i in rows:
        sectors = ", ".join(secs.get(s, s) for s in i.get("sectors", [])) or "—"
        body.append(
            f'<tr><td class="num score">{i["score"]:.0f}</td>'
            f'<td>{ui.link(ui.href("event", id=i["id"]), i["title"])}'
            f'<div class="muted">{ui.esc(i.get("source_name", ""))} · {ui.esc(sectors)}</div></td>'
            f'<td class="nw">{ui.nice_date(i.get("date"))}</td>'
            f'<td>{ui.direction(i.get("impact", {}).get("overall", {}).get("direction"))}</td></tr>')
    st.markdown('<table class="rt"><thead><tr><th class="num">Score</th><th>Event</th><th>Date</th>'
                f'<th>Direction</th></tr></thead><tbody>{"".join(body)}</tbody></table>', unsafe_allow_html=True)
