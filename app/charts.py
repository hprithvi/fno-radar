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
