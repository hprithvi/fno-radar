import streamlit as st

from app import data, ui

ui.css()
item_id = st.query_params.get("id", "")
it = data.item(item_id)
ui.crumbs([("Home", ui.href("")), ("Event", None)])
if not it:
    st.error("This event is not in the latest data. It may have aged out.")
    st.stop()

p, secs = data.payload(), data.sector_names()
im = it.get("impact", {}).get("overall", {})
st.header(it["title"], anchor=False)
st.markdown(f'<div class="muted">{ui.esc(it.get("source_name"))} · {ui.esc((it.get("stage") or "").title())} · '
            f'published {ui.nice_date(it.get("date"))} · {ui.ext(it.get("url"), "Official document")}</div>',
            unsafe_allow_html=True)
st.write("")
if it.get("summary"):
    st.write(it["summary"])

c1, c2, c3 = st.columns(3)
c1.metric("Score", f'{it["score"]:.0f}')
hz = it.get("horizon", {})
c2.metric("Expected to materialise", hz.get("bucket", "—"), help=hz.get("basis"))
c3.markdown(f'<div class="muted">Direction</div><div style="font-size:1.4rem">{ui.direction(im.get("direction"))}</div>'
            f'<div class="muted">Confidence: {ui.esc(im.get("confidence", "—"))}</div>', unsafe_allow_html=True)
if im.get("reason"):
    st.markdown(f"**Why:** {im['reason']}")

with st.expander("How the score is built"):
    w = p.get("weights", {})
    rows = "".join(f'<tr><td>{ui.esc(k.title())}</td><td class="num">{v:.2f}</td><td class="num">{w.get(k, 0):.2f}</td>'
                   f'<td class="num">{100 * v * w.get(k, 0):.1f}</td></tr>' for k, v in it.get("components", {}).items())
    st.markdown('<table class="rt"><thead><tr><th>Component</th><th class="num">Value (0–1)</th><th class="num">Weight</th>'
                f'<th class="num">Points</th></tr></thead><tbody>{rows}</tbody></table>', unsafe_allow_html=True)
    st.caption(it.get("rationale", ""))

st.subheader("Companies affected", anchor=False)
comps = it.get("impact", {}).get("companies", [])
if not comps:
    st.markdown('<div class="muted">No F&O companies are linked to this event.</div>', unsafe_allow_html=True)
else:
    body = "".join(
        f'<tr><td>{ui.link(ui.href("company", ticker=c["ticker"], **{"from": it["id"]}), c["ticker"])}</td>'
        f'<td>{ui.esc(c.get("name"))}</td><td>{ui.esc(secs.get(c.get("sector"), c.get("sector")))}</td>'
        f'<td>{ui.esc(c.get("basis"))}</td><td>{ui.direction(c.get("direction"))}</td></tr>' for c in comps)
    st.markdown('<table class="rt"><thead><tr><th>Ticker</th><th>Company</th><th>Sector</th><th>Why linked</th>'
                f'<th>Direction</th></tr></thead><tbody>{body}</tbody></table>', unsafe_allow_html=True)
