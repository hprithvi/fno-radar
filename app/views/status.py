import streamlit as st

from app import data, ui

ui.css()
ui.crumbs([("Home", ui.href("")), ("Data status", None)])
st.header("Data status", anchor=False)
p, status = data.payload(), data.status()
gen = status.get("generated_at")
st.markdown(f'<div class="muted">Latest daily run: {ui.nice_date(gen)}{", " + gen[11:16] if gen else ""} · '
            f'NSE trading day {ui.nice_date(status.get("nse_trading_day"))} · runs weekdays at 19:30 IST</div>',
            unsafe_allow_html=True)
st.write("")
for issue in ui.health(status, p):
    st.markdown(f"- {ui.esc(issue)}")

rows = status.get("datasets", [])
OK = '<span class="dot ok"></span>Available'
BAD = '<span class="dot warn"></span>Unavailable'
body = "".join(
    f'<tr><td>{ui.esc(r["dataset"])}</td><td class="nw">{OK if r["ok"] else BAD}</td>'
    f'<td>{ui.esc(r.get("message") if r["ok"] else ui.clean_error(r.get("message")))}</td>'
    f'<td class="nw muted">{ui.esc(r.get("source", ""))}</td></tr>' for r in rows)
st.markdown('<table class="rt"><thead><tr><th>Dataset</th><th>Status</th><th>Detail</th><th>Checked by</th></tr></thead>'
            f'<tbody>{body}</tbody></table>', unsafe_allow_html=True)
st.caption("A source marked unavailable is retried in the next daily run. MCX commodity market data (gold, crude) "
           "is not collected: MCX blocks automated downloads. Events about those commodities are still tracked.")
