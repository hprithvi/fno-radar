"""Cached readers for the files the daily job writes. Caches key on file modification time, so a new
daily commit shows up without restarting the app."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from pipeline import config

DATA: Path = config.data_dir()


def _mtime(p: Path) -> float:
    return p.stat().st_mtime if p.exists() else 0.0


@st.cache_data(show_spinner=False)
def _json(path: str, mtime: float):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _load(rel: str, default):
    p = DATA / rel
    out = _json(str(p), _mtime(p))
    return default if out is None else out


def payload() -> dict:
    return _load("items.json", {})


def status() -> dict:
    return _load("status.json", {})


def oi() -> dict:
    return _load("latest/oi.json", {})


def news() -> dict:
    return _load("latest/news.json", {})


def mwpl() -> dict:
    return _load("latest/mwpl.json", {})


def ban_study() -> dict:
    return _load("research/ban_study.json", {})


def all_items() -> list[dict]:
    p = payload()
    return p.get("items", []) + p.get("unassigned", [])


def item(item_id: str) -> dict | None:
    return next((i for i in all_items() if i["id"] == item_id), None)


def events_for(ticker: str) -> list[dict]:
    hits = [i for i in all_items() if any(c["ticker"] == ticker for c in i.get("impact", {}).get("companies", []))]
    return sorted(hits, key=lambda i: -i["score"])


def sector_names() -> dict:
    return {s["id"]: s["name"] for s in payload().get("sectors", [])}


@st.cache_data(show_spinner=False)
def _parquet(path: str, mtime: float) -> pd.DataFrame:
    return pd.read_parquet(path)


def options_for(symbol: str) -> tuple[str | None, dict]:
    """(trading day, {"current"|"next": {"expiry", "underlying", "frame"}}) from the newest options file."""
    d = DATA / "history" / "options"
    files = sorted(d.glob("*.parquet")) if d.exists() else []
    if not files:
        return None, {}
    df = _parquet(str(files[-1]), _mtime(files[-1]))
    df = df[df["symbol"] == symbol]
    out = {}
    for kind in ("current", "next"):
        part = df[df["expiry_kind"] == kind]
        if not part.empty:
            out[kind] = {"expiry": part["expiry"].iloc[0], "underlying": part["underlying"].iloc[0], "frame": part}
    return files[-1].stem, out
