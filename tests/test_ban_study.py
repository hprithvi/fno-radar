"""Offline tests for the ban study's event extraction and statistics, on synthetic data with known answers."""
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research import ban_study as bs  # noqa: E402


def synthetic(drift: float, n_days=400, n_syms=60, seed=1):
    """Random abnormal returns; every 10th day, a few stocks enter a 2-day ban. `drift` is added to AR on
    the first two ban days (days 0 and 1), so CAR(0,+5) should average 2 * drift."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=n_days).strftime("%Y-%m-%d").tolist()
    syms = [f"S{i:02d}" for i in range(n_syms)]
    ar = rng.normal(0, 0.02, (n_days, n_syms))
    banned = np.zeros((n_days, n_syms), bool)
    for t in range(20, n_days - 20, 10):
        for j in rng.choice(n_syms, 3, replace=False):
            banned[t:t + 2, j] = True
            ar[t:t + 2, j] += drift
    rows = [{"date": d, "symbol": s, "ar": ar[i, j], "aoc": ar[i, j] / 2, "u": 0.5 + 0.5 * banned[i, j],
             "banned": banned[i, j]} for i, d in enumerate(dates) for j, s in enumerate(syms)]
    return bs.Wide(pd.DataFrame(rows))


class Events(unittest.TestCase):
    def test_extraction(self):
        dates = ["d0", "d1", "d2", "d3", "d4", "d5"]
        banned = pd.DataFrame({"A": [False, True, True, False, True, False], "B": [True, True, False, False, False, False]})
        present = pd.DataFrame({"A": [True] * 6, "B": [True] * 6})
        evs = bs.ban_events(dates, banned, present)
        a = [e for e in evs if e["symbol"] == "A"]
        self.assertEqual([(e["entry"], e["exit"], e["length"]) for e in a], [(1, 3, 2), (4, 5, 1)])
        self.assertEqual([e for e in evs if e["symbol"] == "B"], [])   # banned from the first day: no clean entry


class Stats(unittest.TestCase):
    def test_detects_planted_drift(self):
        W = synthetic(drift=0.02)
        fam = bs.window_family(W, bs.ban_events(W.dates, W.banned, W.present), "entry", bs.ENTRY_WINDOWS)
        post = next(r for r in fam if r["window"] == "post5")
        self.assertAlmostEqual(post["stats"]["mean"], 0.04, delta=0.012)
        self.assertEqual(post["verdict"], "greater than 0")
        pre = next(r for r in fam if r["window"] == "pre5")
        self.assertEqual(pre["verdict"], "not distinguishable from 0")

    def test_no_false_positive(self):
        W = synthetic(drift=0.0, seed=3)
        fam = bs.window_family(W, bs.ban_events(W.dates, W.banned, W.present), "entry", bs.ENTRY_WINDOWS)
        self.assertTrue(all(r["verdict"] == "not distinguishable from 0" for r in fam), [(r["window"], r["verdict"]) for r in fam])

    def test_cluster_se_larger_when_clustered(self):
        x = np.r_[np.full(10, 0.05), np.full(10, -0.01), np.zeros(10)]
        iid = bs.summarize(x, np.arange(30))
        clustered = bs.summarize(x, np.repeat([0, 1, 2], 10))
        self.assertGreater(clustered["se"], iid["se"])

    def test_holm(self):
        res = [{"stats": {"p": 0.01, "mean": 1, "ci": [0.1, 2]}}, {"stats": {"p": 0.04, "mean": 1, "ci": [0.1, 2]}}]
        bs.holm(res)
        self.assertAlmostEqual(res[0]["stats"]["p_holm"], 0.02)
        self.assertAlmostEqual(res[1]["stats"]["p_holm"], 0.04)
        self.assertEqual(res[0]["verdict"], "greater than 0")


if __name__ == "__main__":
    unittest.main()
