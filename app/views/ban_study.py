import pandas as pd
import streamlit as st

from app import charts, data, ui

ui.css()
ui.crumbs([("Home", ui.href("")), ("F&O ban study", None)])
st.header("Do F&O stocks move in one direction around a ban?", anchor=False)
R = data.ban_study()
if not R:
    st.info("The study has not been run yet: python -m research.fetch, then python -m research.ban_study.")
    st.stop()


def pc(x, d=2):
    return "—" if x is None else f"{x * 100:+.{d}f}%"


def tv(t):
    return "—" if t is None else f"{t:+.2f}"


def pv(p):
    return "—" if p is None else ("p < 0.001" if p < 0.001 else f"p = {p:.3f}")


def fam(section, regime="all"):
    return {r["window"]: r for r in R[section][regime]}


E, X = fam("entry"), fam("exit")
st.markdown(f'<div class="muted">One-time analysis of NSE data, {ui.nice_date(R["period"][0])} to '
            f'{ui.nice_date(R["period"][1])}: {R["n_events"]:,} ban entries in {R["n_symbols"]} stocks over '
            f'{R["trading_days"]:,} trading days. Median ban length {R["ban_length"]["median"]:.0f} session(s); '
            f'{R["ban_length"]["share_one_day"] * 100:.0f}% last one session.</div>', unsafe_allow_html=True)
st.write("")


def line(r, what):
    s = r["stats"]
    return (f"**{what}:** mean {pc(s['mean'])} (95% CI {pc(s['ci'][0])} to {pc(s['ci'][1])}, {pv(s.get('p_holm'))}, "
            f"n = {s['n']:,}) → **mean is {r['verdict']}**.")


with st.container(border=True):
    st.markdown("#### The answer")
    st.markdown("\n".join([
        "- " + line(E["pre5"], "Before the ban (days −5 to −1, abnormal return)"),
        "- " + line(E["day0"], "First ban day (close of the day before → close of day 0, includes the overnight reaction)"),
        "- " + line(E["post1"], "First two ban days (days 0 to +1)"),
        "- " + line(E["post5"], "First six days from the ban (days 0 to +5)"),
        "- " + line(E["D"], "Post minus pre, D = CAR(0,+5) − CAR(−5,−1)"),
        "- " + line(X["post5"], "After the ban is lifted (days 0 to +5 from exit)"),
    ]))
    X80 = {r["window"]: r for r in R["exante"].get("80", {}).get("forward", [])}
    bt = (R.get("backtest") or {}).get("overall") or {}
    parts = []
    if E["D"]["verdict"] != "not distinguishable from 0":
        parts.append(f"**Yes, the mean of D is {E['D']['verdict']}** ({pc(E['D']['stats']['mean'])}): stocks "
                     "outperform into a ban and underperform once it is announced.")
    if E["post1"]["verdict"] == "less than 0" and E["post5"]["verdict"] == "not distinguishable from 0":
        parts.append(f"The post-ban weakness is **concentrated in the first two sessions** ({pc(E['post1']['stats']['mean'])}); "
                     f"by day +5 the mean is no longer distinguishable from 0, although the median ({pc(E['post5']['stats']['median'])}) "
                     "stays negative, because a few large short squeezes pull the mean up.")
    if E["pre5"]["verdict"] == "greater than 0":
        parts.append(f"The pre-ban run-up ({pc(E['pre5']['stats']['mean'])} over 5 days) is real but only visible in "
                     "hindsight: on day −5 you don't know which stocks will be banned.")
    elif E["pre5"]["verdict"] == "not distinguishable from 0" and E["pre5"]["stats"]["mean"] > 0:
        parts.append("The pre-ban run-up is positive but does not survive the multiple-testing correction, and it is only "
                     "visible in hindsight anyway.")
    if X["day0"]["verdict"] == "greater than 0" and X["post5"]["verdict"] == "not distinguishable from 0":
        parts.append(f"Around ban **exit** the forum claim is half right: the stock gains {pc(X['day0']['stats']['mean'])} "
                     "on the first free day, but that is already in the close-to-close move; bought at that day's open, "
                     f"the next 6 days average {pc(X['trade5']['stats']['mean'])}, no edge.")
    if X80.get("fwd5", {}).get("verdict") == "less than 0":
        parts.append(f"**The tradeable signal is the ex-ante one**: when utilisation first crosses 80% at a close, the stock "
                     f"underperforms by {pc(X80['fwd5']['stats']['mean'])} over the next 5 sessions on average, ban or no ban"
                     + (f"; a walk-forward short rule nets {pc(bt.get('mean'))} per trade after costs ({pv(bt.get('p'))})." if bt.get("mean") else "."))
    ne = fam("entry", "new_regime")
    if ne.get("post5") and ne["post5"]["stats"].get("n", 0) < 100:
        parts.append(f"**Caveat:** under the new MWPL rules (from {ui.nice_date(R['regime_start'])}) there are only "
                     f"{ne['post5']['stats']['n']} ban entries, and none of the patterns show up in them so far. Treat the "
                     "edge as unproven for the current regime.")
    st.markdown("**Bottom line.** " + " ".join(parts or ["No window's mean is distinguishable from zero."]))
    st.caption("Abnormal return = stock return minus the equal-weighted return of all F&O stocks that day. "
               "p-values use standard errors clustered by date and are Holm-corrected across windows.")

# ---------------------------------------------------------------- the question
st.subheader("The question, posed precisely", anchor=False)
st.markdown(r"""
For each ban entry $i$ on day $T_i$ (the list is published after the close of $T_i-1$), let
$AR_{i,t} = r_{i,t} - \bar r_{t}$ and $CAR_i(a,b)=\sum_{t=a}^{b} AR_{i,T_i+t}$. The question as asked tests
$H_0:\ \mathbb{E}[D_i]=0$ with $D_i = CAR_i(0,5) - CAR_i(-5,-1)$, plus each window separately.

**Why that framing can't be traded.** The sample is chosen by the *outcome*: a stock is in it because its OI
went on to cross 95% of MWPL. OI and price build up together, so the pre-ban window is shaped by the selection
itself (look-ahead bias). On day −5 you can't know which stocks will be banned.

**A better proxy: condition only on what is known at the close.** Let $u_{i,t}$ be MWPL utilisation (FutEq OI ÷
MWPL) at the close of $t$. The tradeable questions are:

1. **Drift after a threshold crossing:** $\mathbb{E}[\,CAR_i(t+1,t+h)\mid u_{i,t}\ge c > u_{i,t-1}\,]$ for $c\in\{80\%,90\%\}$,
   over *all* crossings, including the stocks that never get banned.
2. **Ban hazard:** $P(\text{ban within } h \mid u_t, \Delta u_t, CAR(t-4,t))$. A high hazard means futures will soon be
   frozen to new positions; existing holders can only unwind.
3. **Direction from positioning:** OI is rising by construction, so the sign of the pre-move separates long
   build-up (price up) from short build-up (price down). Test whether the forced unwind reverses that move:
   $CAR(0,5) = \alpha + \beta\,CAR(-5,-1)$, where $\beta<0$ means reversal.

Results for each are below.
""")

# ---------------------------------------------------------------- charts
c1, c2 = st.columns(2)
if R["paths"].get("entry"):
    c1.altair_chart(charts.car_path(pd.DataFrame(R["paths"]["entry"]), "Around ban entry"), width="stretch")
if R["paths"].get("exit"):
    c2.altair_chart(charts.car_path(pd.DataFrame(R["paths"]["exit"]), "Around ban exit"), width="stretch")
st.caption("Mean cumulative abnormal return from day −10, with a 95% confidence band (date-clustered).")
if R.get("d_hist"):
    st.altair_chart(charts.histogram(pd.DataFrame(R["d_hist"]), "Distribution of D = CAR(0,+5) − CAR(−5,−1)"),
                    width="stretch")


def table(rows, regime_label=None):
    body = "".join(
        f'<tr><td>{ui.esc(r["label"])}</td><td class="num">{r["stats"]["n"]:,}</td>'
        f'<td class="num">{pc(r["stats"]["mean"])}</td><td class="num">{pc(r["stats"]["median"])}</td>'
        f'<td class="num nw">{pc((r["stats"].get("ci") or [None])[0])} to {pc((r["stats"].get("ci") or [None, None])[1])}</td>'
        f'<td class="num">{tv(r["stats"].get("t"))}</td><td class="num nw">{pv(r["stats"].get("p_holm"))}</td>'
        f'<td class="num nw">{pv(r["stats"].get("p_wilcoxon"))}</td><td>{ui.esc(r["verdict"])}</td></tr>'
        for r in rows if r["stats"].get("mean") is not None)
    return ('<table class="rt"><thead><tr><th>Window</th><th class="num">n</th><th class="num">Mean</th>'
            '<th class="num">Median</th><th class="num">95% CI</th><th class="num">t (clustered)</th>'
            '<th class="num">p (Holm)</th><th class="num">p (Wilcoxon)</th><th>Mean is</th></tr></thead>'
            f'<tbody>{body}</tbody></table>')


st.subheader("All windows", anchor=False)
tabs = st.tabs(["All years", f"Before {ui.nice_date(R['regime_start'])}", f"From {ui.nice_date(R['regime_start'])} (new MWPL rules)"])
for tab, reg in zip(tabs, ("all", "pre_regime", "new_regime")):
    with tab:
        st.markdown("**Ban entry**")
        st.markdown(table(R["entry"][reg]), unsafe_allow_html=True)
        st.markdown("**Ban exit**")
        st.markdown(table(R["exit"][reg]), unsafe_allow_html=True)
st.caption("SEBI's new MWPL formula applies from 1 Oct 2025, and the delta-based (FutEq) OI ban test from about "
           "Dec 2025. The new-regime sample is small, so its intervals are wide.")

# ---------------------------------------------------------------- ex-ante
st.subheader("The better proxy: crossing a utilisation threshold", anchor=False)
for lvl, x in R["exante"].items():
    st.markdown(f"**Crossing {lvl}% of MWPL** — {x['n']:,} crossings; banned the next session "
                f"{(x['p_ban_next'] or 0) * 100:.0f}% of the time, within 5 sessions {(x['p_ban_5'] or 0) * 100:.0f}%.")
    st.markdown(table(x["forward"]), unsafe_allow_html=True)
    bp = x["by_pre_move"]
    if bp.get("up", {}).get("mean") is not None and bp.get("down", {}).get("mean") is not None:
        st.markdown(f'<div class="muted">Next 5 days by the 5-day move into the crossing: after a rise (≈ long build-up) '
                    f'{pc(bp["up"]["mean"])} ({pv(bp["up"]["p"])}, n = {bp["up"]["n"]:,}); after a fall (≈ short '
                    f'build-up) {pc(bp["down"]["mean"])} ({pv(bp["down"]["p"])}, n = {bp["down"]["n"]:,}).</div>',
                    unsafe_allow_html=True)
    st.write("")

st.markdown("**Ban hazard and forward return by utilisation**")
ft = R["fate"]["table"]
body = "".join(f'<tr><td>{ui.esc(r["band"])}</td><td>{"rising" if r["rising"] else "flat or falling"}</td>'
               f'<td class="num">{r["n"]:,}</td><td class="num">{r["p_ban5"] * 100:.1f}%</td>'
               f'<td class="num">{pc(r["fwd5_mean"])}</td><td class="num">{pv(r["fwd5_p"])}</td></tr>' for r in ft)
st.markdown('<table class="rt"><thead><tr><th>MWPL used</th><th>1-day change</th><th class="num">Stock-days</th>'
            '<th class="num">Banned within 5 sessions</th><th class="num">Next 5 days, mean AR</th><th class="num">p</th>'
            f'</tr></thead><tbody>{body}</tbody></table>', unsafe_allow_html=True)
lg = R["fate"]["logit"]
coef = "; ".join(f"{n}: {b:+.2f} (z {z:+.1f})" for n, b, z in zip(lg["names"][1:], lg["beta"][1:], lg["z"][1:]))
st.caption(f"Logistic model of a ban within 5 sessions, on {lg['n']:,} stock-days with 50–95% utilisation "
           f"(base rate {lg['base_rate'] * 100:.1f}%). Coefficients: {coef}. AUC {lg['auc']:.2f}.")

st.markdown("**Reversal or continuation?**")
rv = R["reversal"]
st.markdown(f"Regressing CAR(0,+5) on CAR(−5,−1) across ban entries: slope β = {rv['beta'][1]:+.3f} "
            f"(t {rv['t'][1]:+.2f}, {pv(rv['p'][1])}, R² {rv['r2']:.3f}). "
            + ("A negative slope means the pre-ban move tends to **reverse**." if rv["beta"][1] < 0 else
               "A positive slope means the pre-ban move tends to **continue**.")
            + f" After a pre-ban rise the next 6 days average {pc(rv['by_pre_sign']['pre_up']['mean'])}; after a fall, "
            f"{pc(rv['by_pre_sign']['pre_down']['mean'])}.")

bt = R.get("backtest") or {}
if bt.get("years"):
    st.subheader("Does it pay after costs? A walk-forward test", anchor=False)
    st.markdown(f"At each crossing of {int(bt['level'] * 100)}% where the stock is *not* banned the next day (so futures "
                f"can still be opened), trade at the next open and hold {bt['hold_days']} sessions. The direction for "
                f"each year (follow or fade the pre-move) is chosen **only from earlier years**. Costs: "
                f"{bt['cost_round_trip'] * 100:.2f}% per round trip.")
    body = "".join(f'<tr><td>{r["year"]}</td><td class="num">{r["n"]}</td>'
                   f'<td>{"long" if r["rule_up"] > 0 else "short"} after a rise, {"long" if r["rule_down"] > 0 else "short"} after a fall</td>'
                   f'<td class="num">{pc(r["mean_net"])}</td><td class="num">{r["hit_rate"] * 100:.0f}%</td>'
                   f'<td class="num">{pc(r["sum_net"], 1)}</td></tr>' for r in bt["years"])
    st.markdown('<table class="rt"><thead><tr><th>Year</th><th class="num">Trades</th><th>Rule used</th>'
                '<th class="num">Mean net / trade</th><th class="num">Hit rate</th><th class="num">Sum of net returns</th>'
                f'</tr></thead><tbody>{body}</tbody></table>', unsafe_allow_html=True)
    o = bt["overall"]
    if o.get("mean") is not None:
        st.markdown(f"Overall: mean net {pc(o['mean'])} per trade (95% CI {pc(o['ci'][0])} to {pc(o['ci'][1])}, "
                    f"{pv(o['p'])}, n = {o['n']:,}).")
    st.caption("Returns are abnormal (relative to the F&O average), so they stand for a hedged position. Overlapping "
               "trades are not compounded; this measures the edge, not a portfolio.")

# ---------------------------------------------------------------- evidence
st.subheader("What traders and brokers claim", anchor=False)
st.markdown(
    "These are claims and anecdotes, not studies. None of the sources below publishes data; the table above is "
    "the test of each claim.\n\n"
    f"- **\"The price usually falls once a stock is banned\"**: {ui.ext('https://www.icicidirect.com/ilearn/stocks/articles/future-and-options-ban-impact-on-stock', 'ICICI Direct')}. "
    "Tested by the ban-entry rows (days 0 to +5).\n"
    f"- **\"The price fires up after the stock comes out of the ban\"**: {ui.ext('https://tradingqna.com/t/what-is-the-effect-of-f-o-ban-on-stock-price/30610', 'TradingQnA thread')}; "
    f"similarly {ui.ext('https://www.sharekhan.com/financial-blog/blogs/what-is-fo-ban', 'Sharekhan')} (\"usually rises again after it is taken off the ban list\"). "
    "Tested by the ban-exit rows.\n"
    f"- **\"A ban is not a signal of weakness\"**: {ui.ext('https://www.bajajfinservmarkets.in/discover/impact-of-fo-and-o-ban-on-share-price', 'Bajaj Markets')}, "
    f"{ui.ext('https://groww.in/blog/impact-of-fno-ban-on-share-price', 'Groww')}, "
    f"{ui.ext('https://www.wrightresearch.in/blog/fando-ban-what-it-is-and-how-it-affects-stock-prices/', 'Wright Research')}.\n"
    f"- **Ban-list backtests** exist on {ui.ext('https://trendlyne.com/fundamentals/back-tests/372889', 'Trendlyne')}, "
    "but the results are behind a paywall and couldn't be checked.\n"
    f"- **Closest academic evidence**: {ui.ext('https://www.stern.nyu.edu/sites/default/files/assets/documents/Aggarwal%20Bhatia%20Zaveri%20-%20Rules%20vs.%20Discretion%20in%20Market%20Surveillance--Evidence%20from%20India.pdf', 'Aggarwal, Bhatia & Zaveri')} "
    "study a different NSE surveillance measure (GSM) and find significant, prolonged negative abnormal returns "
    "after it. No peer-reviewed study of MWPL bans turned up.\n"
    f"- **Rule change**: SEBI's {ui.ext('https://www.businesstoday.in/markets/story/sebi-equity-fo-rules-futeq-method-mwpl-risk-management-478321-2025-05-29', 'May 2025 circular')} "
    "moved the ban test to delta-based (FutEq) OI and changed the MWPL formula, hence the regime split.",
    unsafe_allow_html=True)

st.subheader("Method and caveats", anchor=False)
st.markdown(
    "- **Data:** NSE archives. Daily ban lists, daily MWPL and OI per stock (combineoi), and the cash bhavcopy. "
    "Returns use NSE's previous close, which is adjusted for corporate actions.\n"
    "- **Abnormal return:** stock minus the equal-weighted mean of all F&O stocks that day. Bans cluster in "
    "high-OI, high-beta names, so this benchmark is closer than the Nifty.\n"
    "- **Inference:** standard errors clustered by event date, because many stocks enter bans on the same day. "
    "Also a Wilcoxon signed-rank test (median), a cluster bootstrap 95% interval, and Holm correction across the "
    "windows in each table. A mean is only called greater or less than 0 when the Holm p is below 0.05 *and* the "
    "bootstrap interval excludes 0.\n"
    "- **Tradeability:** during a ban no one may open new F&O positions, and retail traders can't carry a short "
    "cash position overnight. Shorting a banned stock is therefore only possible with a position opened *before* "
    "the ban. That's why the threshold-crossing proxy matters.\n"
    "- **Not investment advice.** Past patterns in an event study don't guarantee future returns. Costs, "
    "slippage in thin names, and changing rules can remove a small edge.")
st.caption(f"Generated {ui.nice_date(R['generated_at'])} by research/ban_study.py.")
