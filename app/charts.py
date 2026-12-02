"""Altair charts. Calls/puts use the validated categorical slots 1 (blue) and 2 (orange); one y-axis per chart."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

LIGHT = {"call": "#257de0", "put": "#f47230", "line": "#257de0", "rule": "#7C8C9C"}
DARK = {"call": "#338ced", "put": "#e76624", "line": "#338ced", "rule": "#9AA8B5"}


def _pal() -> dict:
    try:
        return DARK if st.context.theme.type == "dark" else LIGHT
    except Exception:
        return LIGHT


def _base(chart: alt.Chart) -> alt.Chart:
    return chart.configure_axis(grid=True, gridOpacity=0.35, domain=False, tickSize=0, labelPadding=6) \
                .configure_view(stroke=None)


def series(df: pd.DataFrame, y: str, title: str, fmt: str) -> alt.Chart:
    """Single-series line over dates (no legend: the title names it), with a hover rule + tooltip."""
    p = _pal()
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%-d %b", labelAngle=0, tickCount=5))
    yy = alt.Y(f"{y}:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(format=fmt, tickCount=4))
    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    line = alt.Chart(df).mark_line(strokeWidth=2, color=p["line"]).encode(x=x, y=yy)
    pts = alt.Chart(df).mark_circle(size=70, color=p["line"]).encode(
        x=x, y=yy, opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("date:T", title="Date", format="%-d %b %Y"), alt.Tooltip(f"{y}:Q", title=title, format=fmt)],
    ).add_params(hover)
    rule = alt.Chart(df).mark_rule(color=p["rule"], strokeWidth=1).encode(x=x).transform_filter(hover)
    return _base((line + rule + pts).properties(height=190, title=alt.Title(title, anchor="start", fontSize=13, fontWeight=600)))


def smile(df: pd.DataFrame, underlying: float | None) -> alt.Chart:
    """IV (%) against strike for calls and puts, with a rule at the underlying."""
    p = _pal()
    scale = alt.Scale(domain=["Call", "Put"], range=[p["call"], p["put"]])
    color = alt.Color("side:N", title=None, scale=scale,
                      legend=alt.Legend(orient="top", direction="horizontal", symbolType="stroke"))
    x = alt.X("strike:Q", title="Strike", scale=alt.Scale(zero=False), axis=alt.Axis(format=",.0f", tickCount=8))
    y = alt.Y("iv_pct:Q", title="Implied volatility (%)", scale=alt.Scale(zero=False), axis=alt.Axis(format=".1f", tickCount=5, tickMinStep=0.5))
    tip = [alt.Tooltip("side:N", title="Option"), alt.Tooltip("strike:Q", title="Strike", format=",.2f"),
           alt.Tooltip("iv_pct:Q", title="IV %", format=".1f"), alt.Tooltip("price:Q", title="Price", format=",.2f"),
           alt.Tooltip("price_basis:N", title="Price basis")]
    lines = alt.Chart(df).mark_line(strokeWidth=2).encode(x=x, y=y, color=color)
    pts = alt.Chart(df).mark_point(size=64, strokeWidth=2).encode(
        x=x, y=y, stroke=alt.Stroke("side:N", scale=scale, legend=None), tooltip=tip,
        fill=alt.condition(alt.datum.price_basis == "close", alt.Fill("side:N", scale=scale, legend=None),
                           alt.value("white")))
    layers = lines + pts
    if underlying:
        u = pd.DataFrame({"u": [underlying], "label": [f"Underlying {underlying:,.2f}"]})
        layers += alt.Chart(u).mark_rule(color=p["rule"], strokeDash=[4, 3]).encode(x="u:Q")
        layers += alt.Chart(u).mark_text(align="left", dx=5, dy=-6, baseline="top", color=p["rule"], fontSize=11) \
            .encode(x="u:Q", y=alt.value(0), text="label:N")
    return _base(layers.properties(height=320))


def car_path(df: pd.DataFrame, title: str) -> alt.Chart:
    """Mean cumulative abnormal return by event day with a 95% CI band; rules at day 0 and at zero."""
    p = _pal()
    d = df.assign(mean=df["mean"] * 100, lo=df["lo"] * 100, hi=df["hi"] * 100)
    x = alt.X("day:Q", title="Trading days from event (0 = first day after the announcement)",
              axis=alt.Axis(tickCount=11, format="d"))
    band = alt.Chart(d).mark_area(opacity=0.18, color=p["line"]).encode(x=x, y=alt.Y("lo:Q", title="Mean CAR (%)"), y2="hi:Q")
    line = alt.Chart(d).mark_line(strokeWidth=2, color=p["line"]).encode(x=x, y="mean:Q")
    hover = alt.selection_point(fields=["day"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    pts = alt.Chart(d).mark_circle(size=60, color=p["line"]).encode(
        x=x, y="mean:Q", opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("day:Q", title="Day"), alt.Tooltip("mean:Q", title="Mean CAR %", format="+.2f"),
                 alt.Tooltip("lo:Q", title="95% CI low", format="+.2f"), alt.Tooltip("hi:Q", title="95% CI high", format="+.2f")],
    ).add_params(hover)
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=p["rule"]).encode(y="y:Q")
    day0 = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=p["rule"], strokeDash=[4, 3]).encode(x="x:Q")
    return _base((band + zero + day0 + line + pts).properties(
        height=260, title=alt.Title(title, anchor="start", fontSize=13, fontWeight=600)))


def histogram(df: pd.DataFrame, title: str) -> alt.Chart:
    """Counts per 1-pp bin of D, with a rule at zero and one at the mean."""
    p = _pal()
    d = pd.DataFrame({"lo": df["from"] * 100, "hi": df["to"] * 100 - 0.08, "count": df["count"]})
    bars = alt.Chart(d).mark_rect(color=p["line"]).encode(
        x=alt.X("lo:Q", title="D (%); the end bars collect everything beyond ±20", scale=alt.Scale(domain=[-20, 20]),
                axis=alt.Axis(format="+d")), x2="hi:Q", y=alt.Y("count:Q", title="Ban entries"),
        tooltip=[alt.Tooltip("lo:Q", title="From %", format="+.0f"), alt.Tooltip("hi:Q", title="To %", format="+.0f"),
                 alt.Tooltip("count:Q", title="Entries")])
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=p["rule"], strokeWidth=1.5).encode(x="x:Q")
    return _base((bars + zero).properties(height=240, title=alt.Title(title, anchor="start", fontSize=13, fontWeight=600)))
