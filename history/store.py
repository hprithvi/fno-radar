"""Daily history as Parquet: <data dir>/history/<dataset>/<YYYY-MM-DD>.parquet, one file per day per dataset.

Datasets: events, oi, options, news, status, mwpl. Read a range with load("oi", "2026-11-01", "2026-12-31").
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipeline import config

DATASETS = ("events", "oi", "options", "news", "status", "mwpl")


def _dir(dataset: str) -> Path:
    if dataset not in DATASETS:
        raise ValueError(f"unknown dataset {dataset!r}")
    return config.data_dir() / "history" / dataset


def write(dataset: str, day: str, records: list[dict]) -> Path | None:
    """Replace the day's file for this dataset. Nothing is written for an empty day."""
    if not records:
        return None
    d = _dir(dataset)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{day}.parquet"
    pd.DataFrame.from_records(records).to_parquet(path, index=False)
    return path


def has(dataset: str, day: str) -> bool:
    return (_dir(dataset) / f"{day}.parquet").exists()


def dates(dataset: str) -> list[str]:
    d = _dir(dataset)
    return sorted(p.stem for p in d.glob("*.parquet")) if d.exists() else []


def load(dataset: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
    days = [x for x in dates(dataset) if (start is None or x >= start) and (end is None or x <= end)]
    frames = [pd.read_parquet(_dir(dataset) / f"{x}.parquet") for x in days]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def latest(dataset: str) -> tuple[str | None, pd.DataFrame]:
    days = dates(dataset)
    if not days:
        return None, pd.DataFrame()
    return days[-1], pd.read_parquet(_dir(dataset) / f"{days[-1]}.parquet")
